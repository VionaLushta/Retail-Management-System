"""Authenticated browser audit over the complete disposable release schema."""
from contextlib import ExitStack, contextmanager
import json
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
    super_admin_audit=os.getenv('RETAIL_SUPER_ADMIN_AUDIT')=='1'
    password = secrets.token_urlsafe(24)
    digest = auth.hash_password(password)
    expected_orders = ''
    dashboard_evidence = {}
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
        if super_admin_audit:
            db.execute("""UPDATE products SET catalog_metadata = coalesce(catalog_metadata,'{}'::jsonb)
                || jsonb_build_object('category','QA Lifecycle Category') WHERE stock_code='BI-QA'""")
            db.execute("INSERT INTO customers(source_customer_id,first_name,last_name) VALUES ('SUPER-ADMIN-AUDIT','Audit','Customer')")
            db.execute('''WITH batch AS (
                INSERT INTO customer_orders(user_id,request_id,request_hash,address,city,postal_code,country,
                    phone,payment_method,items,total,created_at,status,stock_reserved)
                SELECT o.user_id,gen_random_uuid(),'search-audit',
                    CASE WHEN sample=1 THEN 'Older fixture %%_ marker' ELSE 'Search audit street' END,
                    o.city,o.postal_code,o.country,o.phone,o.payment_method,o.items,o.total,
                    current_date+sample*interval '1 minute','delivered',false
                FROM customer_orders o CROSS JOIN generate_series(1,27) sample WHERE o.order_id=%s
                ORDER BY sample RETURNING order_id
            )
            INSERT INTO logistics_shipments(order_id,courier_id,tracking_code,status,history)
            SELECT batch.order_id,s.courier_id,gen_random_uuid(),'delivered','[]'::jsonb
            FROM batch CROSS JOIN logistics_shipments s WHERE s.order_id=%s''',(order['order_id'],order['order_id']))
            dashboard_evidence = db.execute("""
                SELECT
                    (SELECT count(*) FROM customer_orders WHERE status='pending'
                        AND order_id NOT IN (SELECT order_id FROM logistics_shipments)) AS pending,
                    (SELECT count(*) FROM customer_orders WHERE status IN ('confirmed','processing')
                        AND order_id NOT IN (SELECT order_id FROM logistics_shipments)) AS unassigned,
                    (SELECT count(*) FROM logistics_shipments WHERE status='failed') AS failed,
                    (SELECT count(*) FROM logistics_shipments WHERE status='returned') AS returned,
                    (SELECT product_id FROM products WHERE stock_code='BI-QA') AS product_id,
                    (SELECT customer_id FROM customers WHERE source_customer_id='SUPER-ADMIN-AUDIT') AS customer_id
            """).fetchone()
            expected_orders=str(db.execute('SELECT count(*) AS n FROM customer_orders').fetchone()['n'])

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
        script='super-admin-audit.mjs' if super_admin_audit else 'functional-audit-browser.mjs'
        run_authenticated_browser(root,output,password,script,settings={
            'RETAIL_PERSISTENT_SESSIONS':'true','RETAIL_COMMUNICATION_ORDER_ALERTS':'true','RETAIL_AUDIT_ORDER':str(order['order_id']),
            'RETAIL_AUDIT_EXPECTED_ORDERS':expected_orders,
            'RETAIL_AUDIT_DASHBOARD':json.dumps(dashboard_evidence),
        })
    if super_admin_audit:
        if os.getenv('RETAIL_AUDIT_BATCH') == '1' and (not os.getenv('RETAIL_AUDIT_FOCUS') or '/app/inventory' in os.getenv('RETAIL_AUDIT_FOCUS').split(',')):
            with connect() as db:
                evidence=db.execute('''SELECT a.previous_quantity,a.new_quantity,a.operation
                    FROM inventory_adjustments a JOIN products p USING(product_id)
                    WHERE p.stock_code='BI-QA' AND a.reason='Isolated admin audit' ''').fetchall()
                assert len(evidence)==1 and evidence[0]['operation']=='add'
                assert evidence[0]['new_quantity']-evidence[0]['previous_quantity']==3
            print('PASS: independent PostgreSQL query confirmed one +3 stock adjustment',flush=True)
        if '/app/products' in os.getenv('RETAIL_AUDIT_FOCUS','').split(',') and os.getenv('RETAIL_AUDIT_FRAMEWORK')=='1':
            with connect() as db:
                rows=db.execute('''SELECT is_active,unit_price FROM public.products
                    WHERE stock_code LIKE 'SA-AUDIT-%' AND description IN ('Isolated product audit','Isolated product audit updated') ''').fetchall()
                assert len(rows)==1 and not rows[0]['is_active'] and str(rows[0]['unit_price'])=='9.50',rows
            print('PASS: independent PostgreSQL query confirmed one inactive product at GBP 9.50',flush=True)
        if '/app/customers' in os.getenv('RETAIL_AUDIT_FOCUS','').split(',') and os.getenv('RETAIL_AUDIT_FRAMEWORK')=='1':
            with connect() as db:
                rows = db.execute("""SELECT first_name,last_name,user_id FROM customers
                    WHERE source_customer_id LIKE 'SA-CUSTOMER-%' """).fetchall()
                assert rows == [{'first_name':'Functional','last_name':'Audit','user_id':None}], rows
            print('PASS: independent PostgreSQL query confirmed one unlinked customer after duplicate rejection',flush=True)
        return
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
