import unittest
from datetime import datetime,timezone
from uuid import uuid4
from pydantic import ValidationError
from .stream_events import Event
from .stream_api import allowed

class StreamTests(unittest.TestCase):
    def setUp(self):
        self.body=dict(event_id=uuid4(),timestamp=datetime.now(timezone.utc),event_version=1,
            source='retail-studio',entity_id='42',entity_type='order',correlation_id=uuid4(),
            event_type='payments.received',payload={'currency':'EUR','amount':'10.30'})

    def test_consumer_reconnects_only_after_consecutive_heartbeat_failures(self):
        from unittest.mock import patch
        from . import stream_worker as worker

        with patch.object(worker, 'producer'), patch.object(worker, 'AdminClient'), \
             patch.object(worker, 'Consumer') as factory, patch.object(worker, 'db'), \
             patch.object(worker, 'time') as clock, patch.object(worker, 'heartbeat',
                 side_effect=[False, True, False, False]) as heartbeat:
            clock.monotonic.side_effect = range(0, 200, 20)
            consumer = factory.return_value
            consumer.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, 'Consumer heartbeat unavailable'):
                worker.run('consumer')
            self.assertEqual(heartbeat.call_count, 4)
            consumer.close.assert_called_once()
            consumer.commit.assert_not_called()

    def test_cancel_publish_and_consumer_replay(self):
        from unittest.mock import MagicMock, patch
        from . import stream_worker as worker

        row = dict(id=uuid4(), seq=7, kind='orders.cancelled', occurred=self.body['timestamp'],
                   entity='order', entity_id='42', correlation=uuid4(),
                   payload=dict(status='cancelled', currency='EUR', amount='10.30',
                                items=[dict(product_id=1, quantity=1)]))
        db, broker, msg = MagicMock(), MagicMock(), MagicMock()
        statements = []
        facts = set()

        def execute(sql, params=None):
            statements.append(sql)
            result = MagicMock()
            if 'FROM outbox' in sql:
                result.fetchone.return_value = row
            elif 'INSERT INTO facts' in sql:
                self.assertIn('ON CONFLICT(id) DO NOTHING', sql)
                result.fetchone.return_value = None if params[0] in facts else (7,)
                facts.add(params[0])
            elif 'SELECT processed' in sql:
                result.fetchone.return_value = dict(processed=row['occurred'])
            return result

        db.execute.side_effect = execute
        broker.produce.side_effect = lambda topic, **kw: kw['on_delivery'](None, None)
        broker.flush.return_value = 0
        with patch.object(worker, 'prefix', return_value='test.'):
            self.assertTrue(worker.publish_one(db, broker))
            broker.produce.assert_called_once()
            wire = broker.produce.call_args
            self.assertEqual(wire.args, ('test.retail.orders',))
            self.assertIn("state='published'", statements[-1])
            msg.topic.return_value = wire.args[0]
            msg.key.return_value = wire.kwargs['key'].encode()
            msg.value.return_value = wire.kwargs['value'].encode()
            for _ in range(2):
                worker.process(db, msg, broker)
        self.assertEqual(facts, {row['id']})
        for marker in ('INSERT INTO minute_totals', 'pg_notify'):
            self.assertEqual(sum(marker in sql for sql in statements), 1)

    def test_key_and_wire(self):
        event=Event(**self.body)
        self.assertEqual((event.key,event.topic),('order:42','retail.payments'))
        self.assertEqual(event,Event.model_validate_json(event.model_dump_json(exclude_none=True)))

    def test_no_extra_data(self):
        for patch in ({'email':'private'},{'payload':{**self.body['payload'],'address':'private'}},
                      {'entity_id':'private'},{'entity_type':'notification'},{'event_version':2},
                      {'event_type':'orders.created'},{'timestamp':datetime.now()}):
            with self.assertRaises(ValidationError): Event(**{**self.body,**patch})

    def test_main_router_and_disabled_reader(self):
        import os
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from .main import app
        from .auth import get_current_user
        path='/api/stream/analytics'
        self.assertIn(path,app.openapi()['paths'])
        params={'start':'2026-01-01T00:00:00Z','end':'2026-01-01T01:00:00Z'}
        with patch.dict(os.environ,{'RETAIL_STREAM_READER_DSN':''}), patch.dict(
                app.dependency_overrides,{get_current_user:lambda:dict(role='super_admin',user_id=1)}):
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',51000)) as client:
                self.assertEqual(client.get(path,params=params).status_code,503)

    def test_websocket_rechecks_identity_before_delivery(self):
        import os
        from unittest.mock import patch
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from . import stream_api as api

        app = FastAPI()
        app.include_router(api.router)
        for role in ('customer','courier','payment_admin','logistics_manager','supervisor','super_admin'):
            user = dict(user_id=1, role=role)
            with self.subTest(role=role), patch.dict(os.environ, {'RETAIL_STREAM_READER_DSN':'unused'}), \
                    patch.object(api,'https_origin',return_value=None), \
                    patch.object(api.auth,'get_current_user',side_effect=[user,dict(user,user_id=2)]), \
                    patch.object(api,'listen') as listener, patch.object(api,'workers_online',return_value=True), \
                    patch.object(api,'receive',return_value=[{'id':7}]), \
                    TestClient(app,client=('127.0.0.1',50000)) as client:
                with client.websocket_connect('/api/stream/ws',headers={'origin':'http://testserver'}) as ws:
                    self.assertEqual(ws.receive_json()['type'],'sync')
                    self.assertEqual(ws.receive()['code'],1008)
                listener.return_value.close.assert_called_once()

    def test_scopes(self):
        def access(role,topic,uid=1,driver=1):
            return allowed(dict(role=role,user_id=uid),dict(topic='retail.'+topic,recipient=1,courier=1,driver=driver))
        self.assertTrue(access('customer','orders'))
        self.assertFalse(access('customer','orders',2))
        self.assertFalse(access('customer','notifications',2))
        self.assertTrue(access('courier','deliveries'))
        self.assertFalse(access('courier','deliveries',2))
        self.assertFalse(access('courier','deliveries',driver=2))
        self.assertFalse(access('courier','payments'))
        self.assertTrue(access('payment_admin','payments'))
        self.assertFalse(access('payment_admin','orders'))
        self.assertTrue(access('logistics_manager','deliveries'))
        self.assertFalse(access('supervisor','payments'))
        self.assertTrue(access('supervisor','inventory'))
        self.assertTrue(access('super_admin','payments'))
