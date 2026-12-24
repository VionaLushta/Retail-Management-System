"""Verify communication against real isolated PostgreSQL transactions via FastAPI."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
from threading import Thread
from time import sleep
from unittest.mock import patch
from uuid import uuid4

from fastapi import Request
from fastapi.testclient import TestClient
import uvicorn

from backend import auth, communication
from backend.main import app
from tools.verify_persistent_security import main


def verify(connect):
    root = Path(__file__).resolve().parents[1]
    with connect() as db:
        db.execute("""
            CREATE ROLE retail_account_writer NOLOGIN;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY, first_name text, last_name text,
                role text, is_active boolean, credential_version bigint DEFAULT 0);
            CREATE TABLE public.customer_orders(order_id bigint PRIMARY KEY, user_id bigint REFERENCES users,
                status text);
            CREATE TABLE public.logistics_shipments(order_id bigint PRIMARY KEY REFERENCES customer_orders,
                assigned_user_id bigint REFERENCES users);
            INSERT INTO users(user_id,first_name,last_name,role,is_active) VALUES (1,'Test','Admin','super_admin',true),
                (2,'Test','Logistics','logistics_manager',true),(3,'Test','Customer','customer',true),
                (4,'Other','Customer','customer',true),
                (5,'Test','Courier','courier',true);
            INSERT INTO customer_orders VALUES (10,3,'confirmed'),(11,4,'confirmed');
            GRANT SELECT ON users,customer_orders,logistics_shipments TO retail_account_writer;
        """)
        db.commit()
        for migration in ('012_communication.sql', '019_communication_folders.sql'):
            db.execute((root / 'database/migrations' / migration).read_text())

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    roles = {1: 'super_admin', 2: 'logistics_manager', 3: 'customer', 4: 'customer', 5: 'courier'}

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
        call(1, 'PATCH', f'/threads/{thread}', 204, json={'starred': True})
        assert call(1, 'GET', '/threads?mailbox=starred').json()[0]['id'] == thread
        assert call(2, 'GET', '/threads?archived=true&mailbox=starred').json() == []
        assert call(2, 'GET', f'/threads/{thread}').json()['archived'] is True
        call(3, 'PATCH', f'/threads/{thread}', 404, json={'starred': True})
        for attachment in (
            {'media_type': 'image/png', 'base64': 'JVBERi0xLjcK'},
            {'media_type': 'image/png', 'base64': 'not-base64!'},
            {'media_type': 'text/html', 'base64': 'PGh0bWw+'},
            {'media_type': 'application/pdf', 'base64': 'A' * 1398105},
        ):
            call(1, 'POST', f'/threads/{thread}/messages', 422,
                 json={'id': str(uuid4()), 'body': 'Rejected upload', 'attachment': attachment})
        assert len(call(1, 'GET', f'/threads/{thread}/messages').json()) == 2
        print('PASS: per-person stars and archives, retry deduplication, receipts, attachment validation and isolation')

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

        assert [row['user_id'] for row in call(1, 'GET', '/staff?search=Courier').json()] == ['5']
        for recipient in (3, 5):
            direct = str(uuid4())
            call(1, 'POST', '/threads', 201, json={
                'thread_id': direct, 'id': str(uuid4()), 'subject': 'Direct message',
                'body': 'Please confirm.', 'recipient_id': str(recipient),
            })
            call(recipient, 'GET', f'/threads/{direct}/messages')
            call(recipient, 'POST', f'/threads/{direct}/messages', 204,
                 json={'id': str(uuid4()), 'body': 'Confirmed.'})
            call(4, 'GET', f'/threads/{direct}/messages', 404)
        print('PASS: Super Admin selects active customers and couriers, and both can reply privately')


    if os.getenv('RETAIL_COMMUNICATION_BROWSER') == '1':
        browser_audit(connect, writer, root)


def browser_audit(connect, writer, root):
    """Real API and PostgreSQL. Only connection provisioning and outbound mail are isolated."""
    password = secrets.token_urlsafe(24)
    encoded = auth.hash_password(password)
    accounts = [(101,'Audit Admin','super_admin','admin'), (102,'Audit Customer','customer','customer'),
                (103,'Audit Courier','courier','courier'), (104,'Audit Logistics','logistics_manager','logistics'),
                (105,'Unrelated Customer','customer','other'), (106,'Read-only Reviewer','supervisor','supervisor')]
    with connect() as db:
        db.execute('ALTER TABLE users ADD COLUMN email text UNIQUE, ADD COLUMN password_hash text')
        for uid, name, role, slug in accounts:
            first, last = name.split(' ', 1)
            db.execute("""INSERT INTO users(user_id,first_name,last_name,role,is_active,email,password_hash)
                VALUES (%s,%s,%s,%s,true,%s,%s)""", (uid,first,last,role,slug+'@example.invalid',encoded))
        db.execute("INSERT INTO customer_orders VALUES (501,102,'confirmed'),(502,105,'confirmed')")
        db.execute("INSERT INTO logistics_shipments VALUES (501,103)")
        db.execute('CREATE ROLE retail_api_readonly NOLOGIN')
        db.execute('GRANT SELECT ON users TO retail_api_readonly')

    def reader():
        with connect() as db:
            db.execute('SET TRANSACTION READ ONLY')
            db.execute('SET LOCAL ROLE retail_api_readonly')
            yield db

    output = root/'local-artifacts'/'communication-audit'
    output.mkdir(parents=True,exist_ok=True)
    with patch.object(auth,'get_connection',reader), patch.object(communication,'account_connection',writer), patch.object(communication,'send_email'):
        run_authenticated_browser(root,output,password,'communication-browser-check.mjs')
    with connect() as db:
        rows = db.execute("""SELECT t.subject,t.order_id,m.sender_id,m.body,(m.attachment_data IS NOT NULL) AS attachment
            FROM communication_messages m JOIN communication_threads t ON t.id=m.thread_id
            WHERE m.sender_id BETWEEN 101 AND 106 ORDER BY m.created_at,m.id""").fetchall()
    assert len(rows)==6, rows
    assert {row['sender_id'] for row in rows}=={101,102,103,104},rows
    assert sum(row['attachment'] for row in rows)==1,rows
    assert sum(row['order_id']==501 for row in rows)==4,rows
    (output/'postgres-message-proof.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
    print('PASS: six sent messages and replies persist in PostgreSQL, including a stored attachment and linked orders.')


def run_authenticated_browser(root, output, password, script, *, settings=None):
    """Run a browser against the API wired to the caller's isolated database."""
    output.mkdir(parents=True,exist_ok=True)
    with socket.socket() as listener, socket.socket() as probe:
        listener.bind(('127.0.0.1',0))
        probe.bind(('127.0.0.1',0))
        front_port = probe.getsockname()[1]
        probe.close()
        environment = dict(os.environ, APP_ENV='test', DB_ENV='local', RETAIL_HTTPS_ORIGIN='',
            RETAIL_PERSISTENT_SESSIONS='false', RETAIL_COMMS_API_PORT=str(listener.getsockname()[1]),
            RETAIL_COMMS_FRONT_PORT=str(front_port), RETAIL_COMMS_PASSWORD=password,
            RETAIL_COMMS_OUTPUT=str(output))
        environment.update(settings or {})
        config = uvicorn.Config(app, host='127.0.0.1', proxy_headers=False, access_log=False, log_level='warning')
        server = uvicorn.Server(config)
        with patch.dict(os.environ,environment), patch.object(auth,'notify_account_event'):
            worker = Thread(target=server.run, kwargs={'sockets':[listener]}, daemon=True)
            worker.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    if not worker.is_alive():
                        raise RuntimeError('Isolated audit API exited before startup.')
                    sleep(.1)
                if not server.started:
                    raise RuntimeError('Isolated audit API did not start.')
                subprocess.run(['node','tools/'+script],cwd=root/'frontend',
                               env=environment,check=True,timeout=900 if script=='super-admin-audit.mjs' else 360 if script=='functional-audit-browser.mjs' else 220)
            finally:
                server.should_exit = True
                worker.join(15)


if __name__ == '__main__':
    main(verify)
