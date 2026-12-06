"""Verify communication against real isolated PostgreSQL transactions via FastAPI."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import Request
from fastapi.testclient import TestClient

from backend import auth, communication
from backend.main import app
from tools.verify_persistent_security import main


def verify(connect):
    root = Path(__file__).resolve().parents[1]
    with connect() as db:
        db.execute("""
            CREATE ROLE retail_account_writer NOLOGIN;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY, first_name text, last_name text,
                role text, is_active boolean);
            CREATE TABLE public.customer_orders(order_id bigint PRIMARY KEY, user_id bigint REFERENCES users,
                status text);
            INSERT INTO users VALUES (1,'Test','Admin','super_admin',true),
                (2,'Test','Logistics','logistics_manager',true),(3,'Test','Customer','customer',true),
                (4,'Other','Customer','customer',true);
            INSERT INTO customer_orders VALUES (10,3,'confirmed'),(11,4,'confirmed');
            GRANT SELECT ON users,customer_orders TO retail_account_writer;
        """)
        db.commit()
        db.execute((root / 'database/migrations/012_communication.sql').read_text())

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    roles = {1: 'super_admin', 2: 'logistics_manager', 3: 'customer', 4: 'customer'}

    def user(request: Request):
        uid = int(request.headers['x-test-user'])
        return {'user_id': uid, 'role': roles[uid]}

    prefix = '/api/communication'
    ids = [str(uuid4()) for _ in range(4)]
    thread, first, reply, ticket = ids
    payload = {'thread_id': thread, 'id': first, 'subject': 'Delivery problem', 'body': 'Please check this delivery.',
               'recipient_id': '1', 'attachment': {'media_type': 'application/pdf', 'base64': 'JVBERi0xLjcK'}}
    with patch.object(communication, 'account_connection', writer), patch.dict(app.dependency_overrides, {auth.get_current_user: user}), \
         TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 52005)) as client:
        def call(uid, method, path, status=200, **kwargs):
            response = client.request(method, prefix + path, headers={'x-test-user': str(uid)}, **kwargs)
            assert response.status_code == status, (path, response.status_code, response.text)
            return response

        for _ in range(2):
            call(2, 'POST', '/threads', 201, json=payload)
        assert call(1, 'GET', '/threads?search=delivery').json()[0]['unread'] == 1
        notices = call(1, 'GET', '/notifications?unread=true').json()
        assert notices['unread'] == 1 and notices['unread_messages'] == 1
        assert call(1, 'GET', f'/threads/{thread}/attachments/{first}').content.startswith(b'%PDF-')
        call(3, 'GET', f'/threads/{thread}/attachments/{first}', 404)
        call(3, 'GET', f'/threads/{thread}/messages', 404)
        assert call(3, 'GET', '/threads').json() == []
        call(1, 'POST', '/notifications/read', 204, json={'event_key': notices['items'][0]['event_key']})
        notices = call(1, 'GET', '/notifications').json()
        assert notices['unread'] == 0 and notices['unread_messages'] == 1
        call(1, 'POST', f'/threads/{thread}/read', 204)
        notices = call(1, 'GET', '/notifications').json()
        assert notices['unread'] == 0 and notices['unread_messages'] == 0
        assert call(2, 'GET', f'/threads/{thread}/messages').json()[0]['read_at']
        reply_payload = {'id': reply, 'body': 'I will review it.', 'reply_to': first}
        call(1, 'POST', f'/threads/{thread}/messages', 204, json=reply_payload)
        notices = call(2, 'GET', '/notifications').json()
        assert notices['unread'] == 1 and notices['unread_messages'] == 1
        call(2, 'PATCH', f'/threads/{thread}', 204, json={'archived': True})
        assert call(2, 'GET', '/threads').json() == []
        assert call(2, 'GET', '/threads?archived=true').json()[0]['id'] == thread
        assert call(1, 'GET', '/threads').json()[0]['id'] == thread
        print('PASS: staff message, retry deduplication, receipts, attachment isolation and personal archives')

        support = {'thread_id': ticket, 'id': str(uuid4()), 'subject': 'Address correction', 'body': 'Please correct the address.'}
        call(3, 'POST', '/threads', 404, json={**support, 'order_id': 11})
        call(3, 'POST', '/threads', 201, json={**support, 'order_id': 10})
        call(4, 'GET', f'/threads/{ticket}/messages', 404)
        call(2, 'GET', f'/threads/{ticket}/messages', 404)
        call(1, 'POST', f'/threads/{ticket}/messages', 204, json={'id': str(uuid4()), 'body': 'Thank you. We are checking.'})
        assert len(call(3, 'GET', f'/threads/{ticket}/messages').json()) == 2
        assert call(3, 'GET', '/notifications').json()['unread'] == 1
        print('PASS: customer order ownership and support isolation')

        with patch.dict('os.environ', {'RETAIL_COMMUNICATION_ORDER_ALERTS': 'true'}):
            with writer() as db:
                for _ in range(2):
                    communication.publish_order_event(db, 10, 'failed', sequence=1)
            try:
                with writer() as db:
                    communication.publish_order_event(db, 10, 'delivered')
                    raise RuntimeError('rollback')
            except RuntimeError:
                pass
        notices = call(3, 'GET', '/notifications').json()
        assert notices['unread'] == 2
        assert sum(item['category'] == 'delivery' for item in notices['items']) == 1
        assert call(4, 'GET', '/notifications').json()['items'] == []
        call(3, 'POST', '/notifications/read', 204, json={'event_key': None})
        assert call(3, 'GET', '/notifications').json()['unread'] == 0
        print('PASS: order alert deduplication, recipient isolation and transaction rollback')


if __name__ == '__main__':
    main(verify)
