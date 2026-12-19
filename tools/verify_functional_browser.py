"""Authenticated browser audit over the complete disposable release schema."""
from contextlib import ExitStack, contextmanager
import os
import secrets
from types import SimpleNamespace
from unittest.mock import patch

from backend import accounts, auth, communication, customer_experience, finance, inventory_operations, logistics, operations, order_lifecycle, orders, product_pricing, routes, session_store
from backend.database import get_connection
from backend import main
from backend.main import app
from tools.verify_communication import run_authenticated_browser


def verify(connect, root):
    password = secrets.token_urlsafe(24)
    digest = auth.hash_password(password)
    with connect() as db:
        db.execute("UPDATE users SET password_hash=%s WHERE email LIKE '%%@example.invalid'",(digest,))
        for first, email, role in (('Finance','finance-audit','payment_admin'),('Review','review-audit','supervisor')):
            db.execute("""INSERT INTO users(first_name,last_name,email,password_hash,role)
                VALUES (%s,'Audit',%s,%s,%s)""",(first,email+'@example.invalid',digest,role))
        order = db.execute("""SELECT o.order_id FROM customer_orders o JOIN users u USING(user_id)
            JOIN operational_invoices i USING(order_id)
            WHERE u.email='buyer@example.invalid' AND o.status='delivered'
            ORDER BY o.order_id LIMIT 1""").fetchone()
        assert order
        db.execute("UPDATE products SET stock_quantity=100 WHERE stock_code='BI-QA'")

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    def reader():
        with connect() as db:
            db.execute('SET TRANSACTION READ ONLY')
            db.execute('SET LOCAL ROLE retail_api_readonly')
            yield db

    # Capture outbound reset delivery without contacting SMTP or bypassing token validation.
    resets = []
    def capture_reset(user, link):
        resets.append((user['email'], link))
        return True

    output = root/'local-artifacts'/'functional-audit'
    with ExitStack() as stack:
        stack.enter_context(patch.dict(app.dependency_overrides,{get_connection:reader}))
        stack.enter_context(patch.object(auth,'get_connection',reader))
        stack.enter_context(patch.object(main,'read_only_connection',reader))
        for module in (accounts, communication, customer_experience, finance, inventory_operations, logistics, operations, order_lifecycle, orders,
                       product_pricing, routes, session_store):
            if hasattr(module, 'account_connection'):
                stack.enter_context(patch.object(module,'account_connection',writer))
        stack.enter_context(patch.object(accounts,'notify_reset_link',side_effect=capture_reset))
        stack.enter_context(patch.object(accounts,'notify_account_event'))
        stack.enter_context(patch.object(auth,'notify_account_event'))
        stack.enter_context(patch.object(communication,'send_email'))
        stack.enter_context(patch.object(logistics,'send_order_status'))
        stack.enter_context(patch.object(orders,'send_order_confirmation'))
        stack.enter_context(patch.object(orders,'send_order_status'))
        stack.enter_context(patch.object(orders,'neon_runtime',SimpleNamespace(required=lambda:True)))
        from fastapi.testclient import TestClient
        with TestClient(app,base_url='http://127.0.0.1:5173',client=('127.0.0.1',51000)) as client:
            email='review-audit@example.invalid'
            with patch.object(accounts,'account_settings',return_value={'FRONTEND_URL':'http://127.0.0.1:5173'}):
                assert client.post('/api/auth/forgot-password',json={'email':email}).status_code==202
            assert len(resets)==1 and resets[0][0]==email, 'Reset delivery did not reach the test outbox'
            reset_token=resets[0][1].split('#token=',1)[1]
            changed=secrets.token_urlsafe(24)
            payload={'token':reset_token,'new_password':changed}
            assert client.post('/api/auth/reset-password',json=payload).status_code==200
            assert client.post('/api/auth/reset-password',json=payload).status_code==400
            assert client.post('/api/auth/login',json={'email':email,'password':password}).status_code==401
            assert client.post('/api/auth/login',json={'email':email,'password':changed}).status_code==200
            with writer() as db:
                db.execute('UPDATE users SET password_hash=%s WHERE email=%s',(digest,email))
        print('PASS: one-use reset, old-password denial and new-password login in a disposable database',flush=True)
        run_authenticated_browser(root,output,password,'functional-audit-browser.mjs',settings={
            'RETAIL_PERSISTENT_SESSIONS':'true','RETAIL_COMMUNICATION_ORDER_ALERTS':'true','RETAIL_AUDIT_ORDER':str(order['order_id']),
        })
    with connect() as db:
        user=db.execute("SELECT first_name FROM users WHERE email='buyer@example.invalid'").fetchone()
        if os.getenv('RETAIL_LIFECYCLE_ONLY')!='1':
            assert user['first_name']=='Audit buyer',user
        order=db.execute('''SELECT o.status,o.status_history,s.history
            FROM customer_orders o JOIN logistics_shipments s USING(order_id)
            WHERE o.address='Lifecycle fixture street' ORDER BY order_id DESC LIMIT 1''').fetchone()
        assert order['status']=='delivered'
        assert all(event['actor_id'] for event in order['status_history'])
        transitions=[event for event in order['history'] if event.get('previous_status')]
        assert any(event['status']=='rescheduled' and event['previous_status']=='failed' and event['notes']
                   for event in transitions)
        print('PASS: PostgreSQL retained status actors, previous statuses and rescheduling reason',flush=True)
    if os.getenv('RETAIL_LIFECYCLE_ONLY')!='1':
        print('PASS: browser profile mutation remained stored in PostgreSQL',flush=True)
