from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from . import auth, logistics
from .main import app


class LogisticsTests(TestCase):
    def setUp(self):
        self.db = Mock()

        @contextmanager
        def connection():
            yield self.db

        self.enterContext(patch.object(logistics, 'account_connection', connection))
        self.enterContext(patch.object(logistics, 'check_installed'))
        self.enterContext(patch.object(logistics, 'kosovo_columns', return_value=False))

    def test_workspace_authorization_does_not_grant_historical_access(self):
        user = {'user_id': 7, 'role': 'customer'}
        app.dependency_overrides[auth.get_current_user] = lambda: user
        self.addCleanup(app.dependency_overrides.pop, auth.get_current_user)
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            for role in ('customer', 'supervisor', 'payment_admin'):
                user['role'] = role
                self.assertEqual(client.get('/api/logistics/overview').status_code, 403)
                self.assertEqual(client.post('/api/logistics/orders/12/confirm').status_code, 403)
            user['role'] = 'logistics_manager'
            with patch.object(logistics, 'check_installed', side_effect=HTTPException(503)):
                self.assertEqual(client.get('/api/logistics/overview').status_code, 503)
            self.assertEqual(client.get('/api/products').status_code, 403)
            self.assertEqual(client.post('/api/logistics/orders/12/confirm',
                                         headers={'Origin': 'https://other.example'}).status_code, 403)

    def test_shipment_requires_confirmed_order_and_courier_coverage(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'status': 'confirmed', 'city': 'Pristina', 'country': 'Kosovo'}),
            Mock(fetchone=lambda: None),
        ]
        with self.assertRaises(HTTPException) as failure:
            logistics.register_shipment(12, logistics.ShipmentInput(courier_id=2,assigned_user_id=4), {'user_id': 7})
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.db.execute.call_args.args[1], (2, 'Kosovo', 'Pristina'))
        self.assertEqual(self.db.execute.call_count, 2)

    def test_incoming_order_search_and_status_use_customer_and_courier_fields(self):
        self.db.execute.return_value.fetchall.return_value = []
        result = logistics.incoming_orders(page=1,search='Velsa', status='assigned', sort='newest')
        self.assertEqual(result, [])
        query, params = self.db.execute.call_args.args
        self.assertIn('buyer.first_name', query)
        self.assertIn('preferred.name', query)
        self.assertIn("s.status IN ('registered','ready','accepted')", query)
        self.assertEqual(params, ('%Velsa%', 0))

    def test_changing_customer_selected_courier_requires_reason_and_records_email(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'status':'confirmed','city':'Pristina','country':'Kosovo','courier':'lumi','user_id':7}),
            Mock(fetchone=lambda: {'name':'Posta Mali'}),
            Mock(fetchone=lambda: {'user_id':4}),
        ]
        with self.assertRaises(HTTPException) as failure:
            logistics.register_shipment(12, logistics.ShipmentInput(courier_id=2,assigned_user_id=4), user={'user_id':9,'role':'super_admin'})
        self.assertEqual(failure.exception.status_code, 422)
        self.assertEqual(self.db.execute.call_count, 2)

        self.db.reset_mock()
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'status':'confirmed','city':'Pristina','country':'Kosovo','courier':'lumi','user_id':7}),
            Mock(fetchone=lambda: {'name':'Posta Mali'}),
            Mock(fetchone=lambda: {'user_id':4}),
            Mock(fetchone=lambda: {'tracking_code':'tracking-12'}),
            Mock(),
            Mock(),
            Mock(fetchone=lambda: {'email':'customer@example.test','notification_preferences':{}}),
        ]
        tasks = Mock()
        actor={'user_id':9,'role':'super_admin'}
        with patch.object(logistics,'order_actor'), patch.object(logistics,'publish_order_event'), \
             patch.object(logistics,'notify'), \
             patch.object(logistics,'email_allowed',return_value=True), \
             patch.object(logistics,'send_shipping_confirmation') as send:
            result=logistics.register_shipment(12,logistics.ShipmentInput(courier_id=2,assigned_user_id=4,
                change_reason='Preferred courier has no service availability.',notes='Call before delivery.'),tasks,user=actor)
        self.assertEqual(result,{'order_id':'12','tracking_reference':'tracking-12','courier':'Posta Mali',
                                 'assigned_user_id':'4','status':'registered'})
        history=self.db.execute.call_args_list[3].args[1][3].obj
        self.assertEqual(history[0]['courier_change_reason'],'Preferred courier has no service availability.')
        self.assertEqual(history[0]['notes'],'Call before delivery.')
        tasks.add_task.assert_called_once_with(send,'customer@example.test',12,'tracking-12')

    def test_cash_delivery_requires_collection_and_records_actor(self):
        for collection in (None, 'collected'):
            self.db.reset_mock()
            self.db.execute.side_effect = [
                Mock(fetchone=lambda: {'status': 'shipped', 'payment_method': 'cash'}),
                Mock(fetchone=lambda: {'status': 'out_for_delivery', 'collection_status': 'pending', 'history': []}),
                Mock(), Mock(), Mock(),
            ]
            payload = logistics.ShipmentUpdate(status='delivered', collection=collection, notes='Received')
            if collection is None:
                with self.assertRaises(HTTPException) as failure:
                    logistics.update_shipment(12, payload, {'user_id': 7})
                self.assertEqual(failure.exception.status_code, 409)
                self.assertEqual(self.db.execute.call_count, 2)
            else:
                result = logistics.update_shipment(12, payload, {'user_id': 7})
                self.assertEqual(result, {'status': 'delivered', 'collection_status': 'collected'})
                history = self.db.execute.call_args.args[1][2].obj
                self.assertEqual(history[0]['actor_id'], '7')
                self.assertEqual(history[0]['previous_status'], 'out_for_delivery')
                self.assertEqual(history[0]['collection'], 'collected')
