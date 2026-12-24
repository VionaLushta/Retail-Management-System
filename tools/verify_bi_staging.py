"""Disposable PostgreSQL release rehearsal. Never connects to a configured target."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from statistics import median
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row

from backend import auth, customer_experience, bi_analytics, bi_live, bi_readiness, inventory_operations, logistics, operations, orders
from backend.database import get_connection
from backend.main import app, verify_payment_runtime

ROOT = Path(__file__).resolve().parents[1]
PR = '5dfe7f4a3b98d6d955029522c55bf18bebc7c4a8'
PR_FILES = ('007_product_inventory.sql','008_inventory_adjustment_history.sql',
            '009_inventory_operations.sql','010_store_operations.sql')


def run(bin_dir, output, profile, load_orders=0, *, browser=False, full_suite=False, financial=False):
    with (patch.object(auth,'notify_account_event'),
          patch('smtplib.SMTP',side_effect=AssertionError('External SMTP forbidden in disposable rehearsal')),
          patch('smtplib.SMTP_SSL',side_effect=AssertionError('External SMTP forbidden in disposable rehearsal')),
          tempfile.TemporaryDirectory(prefix='cluster-',dir=output) as directory):
        lab = Path(directory)
        data = lab/'data'
        secret = secrets.token_hex(32)
        pwfile = lab/'password'
        pwfile.write_text(secret,encoding='ascii')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port = probe.getsockname()[1]

        def pg(tool,*args,input_text=None):
            env = {key:value for key,value in os.environ.items() if not key.upper().startswith('PG')}
            env['PGPASSWORD'] = secret
            return subprocess.run([str(bin_dir/(tool+'.exe')),*map(str,args)], input=input_text,
                                  capture_output=True,text=True,check=True,timeout=45,env=env)

        def connect(database='neondb'):
            return psycopg.connect(host='127.0.0.1', port=port, dbname=database,user='bi_owner',
                                   password=secret,row_factory=dict_row,connect_timeout=3)

        pg('initdb','-D',data,'--username=bi_owner','--encoding=UTF8','--locale=C','--auth=scram-sha-256','--pwfile='+str(pwfile))
        pwfile.unlink()
        with (lab/'server.log').open('w') as log:
            server = subprocess.Popen([str(bin_dir/'postgres.exe'),'-D',str(data),'-h','127.0.0.1','-p',str(port)],
                                      stdout=log,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    if server.poll() is not None:
                        raise RuntimeError((lab/'server.log').read_text())
                    if 'ready to accept connections' in (lab/'server.log').read_text(errors='replace'):
                        break
                    time.sleep(.15)
                else:
                    raise RuntimeError('Disposable PostgreSQL did not become ready.')
                args = ('-h','127.0.0.1','-p',port,'-U','bi_owner')
                with connect('postgres') as db:
                    db.autocommit=True
                    db.execute('CREATE ROLE retail_api_readonly NOINHERIT')
                    db.execute('CREATE ROLE retail_account_writer NOINHERIT')
                    db.execute('CREATE DATABASE neondb')
                    db.execute('CREATE DATABASE bi_restore')
                    if load_orders:
                        db.execute('CREATE DATABASE bi_full_restore')
                        db.execute('CREATE ROLE retail_backup_reader LOGIN NOINHERIT')
                pg('psql',*args,'-d','neondb','-v','ON_ERROR_STOP=1','-f',ROOT/'database/schema.sql')
                with connect() as db:
                    db.execute('GRANT SELECT ON users,customers,products,invoices,invoice_items TO retail_api_readonly')
                    db.execute("INSERT INTO products(stock_code,description,unit_price) VALUES ('BI-QA','Staging fixture',10)")
                    db.execute("INSERT INTO invoices(invoice_no,invoice_date) VALUES ('10001','2011-12-01')")
                backup = output/f'{profile}-before-migrations.dump'
                pg('pg_dump',*args,'-Fc','-f',backup,'neondb')
                pg('pg_restore',*args,'--exit-on-error','-d','bi_restore',backup)
                with connect('bi_restore') as db:
                    assert db.execute("SELECT invoice_no FROM invoices").fetchone()['invoice_no']=='10001'
                    assert db.execute("SELECT to_regclass('public.customer_orders') AS t").fetchone()['t'] is None
                print(profile,'backup restored and fixture invoice reconciled',flush=True)

                for path in sorted((ROOT/'database/migrations').glob('*.sql')):
                    name = path.name
                    if name=='016_main_inventory_ledger.sql' and profile=='pr2':
                        continue
                    if name=='006_activate_illustrated_products.sql':
                        print('SKIP dataset-pinned activation:',name,flush=True)
                        continue
                    if profile=='pr2' and name=='007_product_inventory.sql':
                        for migration in PR_FILES:
                            sql = subprocess.check_output(['git','show',f'{PR}:database/migrations/{migration}'],cwd=ROOT).decode()
                            pg('psql',*args,'-d','neondb','-v','ON_ERROR_STOP=1',input_text=sql)
                            print('PR2',migration,flush=True)
                        continue
                    if name.startswith('018_') and profile in ('pr2','rms'):
                        if profile=='rms':
                            alternate = subprocess.check_output(['git','show',
                                'e13f183:database/migrations/011_issue_order_invoices.sql'],cwd=ROOT).decode()
                            pg('psql',*args,'-d','neondb','-v','ON_ERROR_STOP=1',input_text=alternate)
                        rehearse_payment_cutover(connect,path,profile)
                    else:
                        pg('psql',*args,'-d','neondb','-v','ON_ERROR_STOP=1','-f',path)
                    print('Applied',name,flush=True)
                exercise(connect,profile,output)
                if financial:
                    from tools.verify_financial_performance import verify
                    verify(connect)
                if profile=='main':
                    verify_skipped_cases(connect,pg,args,data,port,secret)
                    if full_suite:
                        verify_full_suite(connect,port,secret)
                if browser:
                    from tools.verify_functional_browser import verify
                    verify(connect, ROOT, financial=financial)
                if financial:
                    from tools.verify_financial_performance import measure
                    measure(connect)
                if load_orders:
                    measure_load(connect,load_orders)
                    # Use the same explicit class of rights as the DBA script,
                    # including sequences added by operational migrations.
                    with connect() as db:
                        db.execute("ALTER ROLE retail_backup_reader PASSWORD " +
                                   psycopg.sql.Literal(secret).as_string(db))
                        db.execute("ALTER ROLE retail_backup_reader SET default_transaction_read_only=on")
                        db.execute("GRANT CONNECT ON DATABASE neondb TO retail_backup_reader")
                        db.execute("GRANT USAGE ON SCHEMA public TO retail_backup_reader")
                        db.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO retail_backup_reader")
                        db.execute("GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO retail_backup_reader")
                    full=output/f'{profile}-{load_orders}-operational.dump'
                    pg('pg_dump','-h','127.0.0.1','-p',port,'-U','retail_backup_reader','--no-password',
                       '-Fc','-f',full,'neondb')
                    pg('pg_restore',*args,'--exit-on-error','-d','bi_full_restore',full)
                    with connect() as source, connect('bi_full_restore') as restored:
                        for query in ('SELECT count(*) AS n FROM customer_orders',
                                      'SELECT count(*) AS n FROM invoices',
                                      'SELECT count(*) AS n FROM order_returns',
                                      'SELECT last_value,is_called FROM customer_orders_order_id_seq'):
                            assert source.execute(query).fetchone()==restored.execute(query).fetchone(),query
                        for query in (
                            'SELECT * FROM operational_invoices ORDER BY order_id',
                            'SELECT * FROM operational_payment_events ORDER BY request_id',
                        ):
                            assert source.execute(query).fetchall()==restored.execute(query).fetchall(),query
                    print(profile,'PASS dedicated backup login, restored ledger, invoices, returns and sequence state',flush=True)
            finally:
                if server.poll() is None:
                    try:
                        pg('pg_ctl','stop','-w','-t','12','-D',data,'-m','fast')
                    finally:
                        if server.poll() is None:
                            server.terminate()
                            server.wait(timeout=10)


def verify_skipped_cases(connect, pg, args, data, port, secret):
    from backend.test_bootstrap import BootstrapLabTests
    from backend.test_schema_mapping import SchemaMappingTests
    from backend import test_schema_mapping

    with connect() as db:
        product = db.execute("""INSERT INTO products(stock_code,description,unit_price)
            VALUES ('SYNTHETIC-INVOICE','Isolated invoice verification',15.75) RETURNING product_id""").fetchone()
        invoice = db.execute("""INSERT INTO invoices(invoice_no,invoice_date)
            VALUES ('CODEX-E2E-CATALOG-INVOICE-001','2010-01-01') RETURNING invoice_id""").fetchone()
        db.execute('INSERT INTO invoice_items(invoice_id,product_id,quantity,unit_price) VALUES (%s,%s,2,12.50)',
                   (invoice['invoice_id'],product['product_id']))

    def reader():
        with connect() as db:
            db.execute('SET TRANSACTION READ ONLY')
            db.execute('SET LOCAL ROLE retail_api_readonly')
            yield db

    name = 'test_synthetic_invoice_preserves_catalog_independent_prices_and_role_boundaries'
    with patch.object(test_schema_mapping,'read_only_connection',reader), patch.dict(app.dependency_overrides,{get_connection:reader}):
        result = unittest.TextTestRunner(verbosity=2).run(SchemaMappingTests(name))
    assert result.wasSuccessful() and not result.skipped

    database = 'retail_management_db'
    runtime = 'retail_api_readonly'
    bootstrap = 'retail_admin_bootstrap'
    with connect('postgres') as db:
        db.autocommit=True
        db.execute('CREATE DATABASE retail_management_db')
        db.execute('CREATE ROLE retail_admin_bootstrap LOGIN NOINHERIT')
        for role in (runtime,bootstrap):
            db.execute(psycopg.sql.SQL('ALTER ROLE {} LOGIN PASSWORD {}').format(
                psycopg.sql.Identifier(role),psycopg.sql.Literal(secret)))
    pg('psql',*args,'-d',database,'-v','ON_ERROR_STOP=1','-f',ROOT/'database/schema.sql')
    pg('psql',*args,'-d',database,'-v','ON_ERROR_STOP=1','-f',
       ROOT/'database/migrations/001_account_security.sql')
    with connect(database) as db:
        db.execute('REVOKE CREATE,TEMP ON DATABASE retail_management_db FROM PUBLIC')
        db.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        db.execute('GRANT SELECT ON users TO retail_admin_bootstrap')
        db.execute('GRANT INSERT(first_name,last_name,email,password_hash,role,is_active) ON users TO retail_admin_bootstrap')
        db.execute('GRANT SELECT ON users,customers,products,invoices,invoice_items TO retail_api_readonly')
    kwargs = dict(host='127.0.0.1',port=port,dbname=database,password=secret,sslmode='disable')
    lab = dict(directory=data,admin=dict(kwargs,user='bi_owner'),runtime=dict(kwargs,user=runtime),
               bootstrap=dict(kwargs,user=bootstrap),application_password=secrets.token_hex(24))
    environment = dict(APP_ENV='test',DB_ENV='local',PGHOST='127.0.0.1',PGPORT=str(port),
        PGDATABASE=database,PGSSLMODE='disable',API_PGUSER=runtime,API_PGPASSWORD=secret,
        RETAIL_PERSISTENT_SESSIONS='false')
    with patch.object(BootstrapLabTests,'lab',lab), patch.dict(os.environ,environment,clear=True):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(BootstrapLabTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.wasSuccessful() and not result.skipped


def verify_full_suite(connect, port, secret):
    """Run the complete read-only runner against the provisioned loopback cluster."""
    with connect() as db:
        db.execute("INSERT INTO customers(source_customer_id) VALUES ('RELEASE-FIXTURE-001')")
    environment = {key:value for key,value in os.environ.items() if key.upper() in {
        'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT','USERPROFILE','LOCALAPPDATA','PYTHONPATH'
    }}
    environment.update(APP_ENV='test',DB_ENV='local',PGHOST='127.0.0.1',PGPORT=str(port),
        PGDATABASE='neondb',PGSSLMODE='disable',API_PGUSER='retail_api_readonly',
        API_PGPASSWORD=secret,RETAIL_PERSISTENT_SESSIONS='false',
        SMTP_ENABLED='false',PYTHONIOENCODING='utf-8')
    subprocess.run([sys.executable,'-B','-m','tools.run_tests','--all'],
                   cwd=ROOT,env=environment,check=True,timeout=360)


def rehearse_payment_cutover(connect, path, profile):
    migration = path.read_text(encoding='utf-8')
    evidence_key = uuid4()
    with connect() as db:
        actor = db.execute("""INSERT INTO users(first_name,last_name,email,password_hash,role)
            VALUES ('Legacy','Reviewer','legacy-reviewer@example.invalid','fixture','super_admin')
            RETURNING user_id""").fetchone()['user_id']
        buyer = db.execute("""INSERT INTO users(first_name,last_name,email,password_hash,role)
            VALUES ('Legacy','Buyer','legacy-buyer@example.invalid','fixture','customer')
            RETURNING user_id""").fetchone()['user_id']
        product = db.execute("SELECT product_id FROM products WHERE stock_code='BI-QA'").fetchone()['product_id']
        db.execute('UPDATE products SET stock_quantity=5,is_active=true WHERE product_id=%s',(product,))
        order = db.execute("""INSERT INTO customer_orders(user_id,request_id,request_hash,address,city,
            postal_code,country,phone,payment_method,items,total,created_at)
            VALUES (%s,%s,'fixture','Fixture','Prishtina','10000','Kosovo','12345','card',%s::jsonb,10,'2001-01-01')
            RETURNING order_id""",(buyer,uuid4(),json.dumps([dict(product_id=product,stock_code='BI-QA',
                description='Fixture',unit_price='10.00',quantity=1)]))).fetchone()['order_id']
        for status in ('confirmed','processing','shipped','delivered'):
            db.execute('UPDATE customer_orders SET status=%s WHERE order_id=%s',(status,order))
        if profile=='pr2':
            db.execute('SELECT collect_store_payment(%s,%s)',(order,actor))
        else:
            db.execute("""INSERT INTO payments(invoice_id,amount,payment_method,payment_status,paid_at)
                SELECT invoice_id,10,'card','completed','2001-01-02' FROM invoices WHERE order_id=%s""",(order,))
        source = db.execute("""SELECT p.payment_id,p.paid_at,i.invoice_no FROM payments p
            JOIN invoices i USING(invoice_id) WHERE i.order_id=%s""",(order,)).fetchone()
    with connect() as db:
        db.autocommit=True
        try:
            db.execute(migration,prepare=False)
            raise AssertionError('Unreviewed payment passed the cutover.')
        except psycopg.errors.RaiseException as exc:
            assert 'Unreconciled' in str(exc),exc
            db.execute('ROLLBACK')
        assert db.execute("SELECT to_regclass('operational_invoices') AS t").fetchone()['t'] is None
        db.execute("""CREATE TEMP TABLE operational_payment_cutover(payment_id bigint PRIMARY KEY,
           request_id uuid NOT NULL UNIQUE,reference text NOT NULL,actor_id bigint NOT NULL,currency text NOT NULL)
           ON COMMIT PRESERVE ROWS""")
        db.execute("INSERT INTO pg_temp.operational_payment_cutover VALUES (%s,%s,'reviewed-fixture',%s,'GBP')",
                   (source['payment_id'],evidence_key,actor))
        db.execute(migration,prepare=False)
        row = db.execute("""SELECT i.invoice_no,e.recorded_at,e.amount FROM operational_invoices i
            JOIN operational_payment_events e USING(order_id) WHERE e.request_id=%s""",(evidence_key,)).fetchone()
        assert row==dict(invoice_no=source['invoice_no'],recorded_at=source['paid_at'],amount=10),row
        assert db.execute('SELECT count(*) AS n FROM payments WHERE payment_id=%s',(source['payment_id'],)).fetchone()['n']==1
        for role,writer in (('retail_api_readonly',False),('retail_account_writer',True)):
            with db.transaction():
                db.execute('SET LOCAL ROLE '+role)
                verify_payment_runtime(db,writer=writer)
                if writer:
                    try:
                        with db.transaction():
                            db.execute("SELECT post_operational_payment(%s,%s,'payment',10,'dup',%s)",
                                       (order,uuid4(),actor))
                    except psycopg.errors.CheckViolation:
                        pass
                    else:
                        raise AssertionError('Legacy payment was posted again.')
                else:
                    try:
                        with db.transaction():
                            db.execute("SELECT post_operational_payment(%s,%s,'refund',1,'denied',%s)",
                                       (order,uuid4(),actor))
                    except psycopg.errors.InsufficientPrivilege:
                        pass
                    else:
                        raise AssertionError('Read-only role posted a refund.')
    print(profile,'PASS legacy receipt preserved, unreviewed migration rolled back, effective grants and duplicate denial',flush=True)


def exercise(connect,profile,output):
    with connect() as db:
        users = db.execute("""INSERT INTO users(first_name,last_name,email,password_hash,role)
            VALUES ('QA','Buyer','buyer@example.invalid','disabled fixture','customer'),
                   ('QA','Admin','staff@example.invalid','disabled fixture','super_admin'),
                   ('QA','Logistics','logistics@example.invalid','disabled fixture','logistics_manager')
            RETURNING user_id,role,email""").fetchall()
        product = db.execute("""UPDATE products SET stock_quantity=5,is_active=true
            WHERE stock_code='BI-QA' RETURNING product_id""").fetchone()['product_id']
    actors = {user['role']:user for user in users}
    current = actors['customer']

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            try:
                yield db
            except psycopg.Error as exc:
                print('Staging writer:',exc.diag.message_primary,exc.diag.context,flush=True)
                raise

    def reader():
        with connect() as db:
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            db.execute('SET LOCAL ROLE retail_api_readonly')
            yield db

    def checkout(client,quantity):
        return client.post('/api/my/orders',json={
            'request_id':str(uuid4()),'address':'1 Test Street','city':'Prishtin\xeb','postal_code':'10000',
            'country':'Kosovo','phone':'+383 44 123456','payment_method':'cash',
            'items':[{'product_id':product,'quantity':quantity,'unit_price':'10.00'}]})

    app.dependency_overrides.update({get_connection:reader,auth.get_current_user:lambda: current})
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            with patch.object(customer_experience,'account_connection',writer), patch.object(logistics,'send_order_status'), patch.object(orders,'account_connection',writer), patch.object(orders.neon_runtime,'required',return_value=True),                     patch.object(orders,'send_order_confirmation'), patch.object(orders,'send_order_status'):
                # Two independent transactions contend for the same five units.
                with ThreadPoolExecutor(max_workers=2) as pool:
                    attempts = list(pool.map(lambda _: checkout(client,4),range(2)))
                assert sorted(res.status_code for res in attempts)==[201,409],[(r.status_code,r.text) for r in attempts]
                first = next(res.json()['order_id'] for res in attempts if res.status_code==201)
                reserved = checkout(client,1)
                assert reserved.status_code==201,reserved.text
                second = reserved.json()['order_id']
                assert client.get('/api/my/orders/'+first).status_code==200
                favorite=f'/api/my/wishlist/{product}'
                assert client.put(favorite).status_code==204
                assert client.put(favorite).status_code==204
                assert client.get('/api/my/wishlist/ids').json()==[str(product)]
                assert len(client.get('/api/my/wishlist').json()['items'])==1
                prefs='/api/auth/notification-preferences'
                assert client.get(prefs).json()['promotion'] is False
                assert client.put(prefs,json={'order':False,'email':False}).status_code==200
                assert not client.get(prefs).json()['email']
                from backend import communication
                with writer() as db:
                    communication.notify(db,current['user_id'],'audit:muted-order','order','Muted audit event')
                with connect() as db:
                    assert db.execute("SELECT count(*) AS n FROM communication_notifications WHERE event_key='audit:muted-order'").fetchone()['n']==0
                with writer() as db:
                    db.execute("UPDATE products SET promotion_kind='percent',promotion_value=10 WHERE product_id=%s",(product,))
                assert client.put(prefs,json={'promotion':True}).status_code==200
                with writer() as db:
                    db.execute("UPDATE products SET promotion_value=15 WHERE product_id=%s",(product,))
                with connect() as db:
                    assert db.execute("SELECT count(*) AS n FROM communication_notifications WHERE category='promotion'").fetchone()['n']==1
                    db.execute("UPDATE products SET promotion_kind=NULL,promotion_value=NULL WHERE product_id=%s",(product,))
                assert client.put(prefs,json={}).status_code==200
                assert client.delete(favorite).status_code==204
                assert client.get('/api/my/wishlist/ids').json()==[]

                assert client.get('/api/bi/reports?source=live').status_code==403
                current = actors['super_admin']
                with patch.object(inventory_operations,'account_connection',writer):
                    inventory_url = f'/api/inventory/{product}'
                    first_product = client.get('/api/inventory').json()['items'][0]
                    ledger_payload = {'request_id':str(uuid4()),'operation':'restock','quantity':6,
                                      'expected_version':first_product['inventory_version'],
                                      'expected_date':today}
                    planned = client.post(inventory_url+'/operations',json=ledger_payload)
                    assert planned.status_code==200,planned.text
                    assert client.post(inventory_url+'/operations',json=ledger_payload).json()['replayed']
                    entries = client.get(inventory_url+'/history')
                    assert entries.status_code==200,entries.text
                    assert entries.json()['items'][0]['operation']=='restock'
                    assert 'administrator' not in entries.json()['items'][0]
                    with contextmanager(reader)() as db:
                        access = db.execute("""
                            SELECT has_table_privilege('public.inventory_adjustments','SELECT') AS broad,
                              has_column_privilege('public.inventory_adjustments','administrator','SELECT') AS personal,
                              has_column_privilege('public.inventory_adjustments','operation','SELECT') AS operation,
                              has_sequence_privilege('public.inventory_adjustments_adjustment_id_seq','USAGE') AS sequence
                        """).fetchone()
                        assert access==dict(broad=False,personal=False,operation=True,sequence=False),access

                def status(order,value):
                    response = client.patch(f'/api/staff/orders/{order}/status',json={'status':value})
                    assert response.status_code==200,response.text

                status(second,'cancelled')
                status(second,'cancelled')
                with connect() as db:
                    courier_rows=db.execute("""
                        INSERT INTO users(first_name,last_name,email,password_hash,role)
                        VALUES ('QA','Courier','courier@example.invalid',%s,'courier'),
                               ('QA','Other','courier2@example.invalid',%s,'courier')
                        RETURNING user_id,role,email
                    """,(auth.hash_password('disposable-test-password'),auth.hash_password('disposable-test-password'))).fetchall()
                current=actors['customer']
                with patch.object(operations,'account_connection',writer), patch.dict(os.environ,{'RETAIL_EUR_DELIVERY_FEE':'2.30'}):
                    with connect() as db:
                        db.execute("UPDATE products SET unit_price_eur=12.50,stock_quantity=stock_quantity+2 WHERE product_id=%s",(product,))
                    quote=client.post('/api/my/eur-quote',json={'items':[{'product_id':product,'quantity':1,'unit_price':'10.00'}]})
                    assert quote.status_code==200,quote.text
                    assert quote.json()['total']=='14.80'
                    eur_payload={'request_id':str(uuid4()),'address':'1 Test Street',
                      'city':'Prishtin\xeb','postal_code':'10000','country':'Kosovo','phone':'+383 44 123456',
                      'payment_method':'card','currency':'EUR','expected_delivery_fee':'2.30',
                      'address_details':{'municipality':'Prishtin\u00eb','house_number':'7'},
                      'items':[{'product_id':product,'quantity':1,'unit_price':'12.50'}]}
                    for details in (None,{'municipality':'Prishtin\u00eb','house_number':None},
                                    {'municipality':'Prizren','house_number':'7'}):
                        invalid={**eur_payload,'request_id':str(uuid4()),'address_details':details}
                        assert client.post('/api/my/orders',json=invalid).status_code==422
                    eur=client.post('/api/my/orders',json=eur_payload)
                    assert eur.status_code==201,eur.text
                    assert eur.json()['currency']=='EUR' and eur.json()['total']=='14.80'
                    with connect() as db:
                        db.execute("UPDATE products SET promotion_kind='percent',promotion_value=20 WHERE product_id=%s",(product,))
                    discounted=client.post('/api/my/eur-quote',json={'items':[{'product_id':product,'quantity':1,'unit_price':'10.00'}]})
                    assert discounted.status_code==200 and discounted.json()['total']=='12.30',discounted.text
                    eur_id=eur.json()['order_id']
                current=actors['logistics_manager']
                with patch.object(logistics,'account_connection',writer):
                    company=client.post('/api/logistics/couriers',json={'name':'Staging Courier'})
                    assert company.status_code==201,company.text
                    courier_id=int(company.json()['courier_id'])
                    zone=client.post('/api/logistics/zones',json={'courier_id':courier_id,'city':'Prishtin\xeb'})
                    assert zone.status_code==201,zone.text
                    confirm=client.post(f'/api/logistics/orders/{first}/confirm')
                    assert confirm.status_code==204,confirm.text
                    shipment=f'/api/logistics/shipments/{first}'
                    registered=client.post(shipment,json={'courier_id':courier_id})
                    assert registered.status_code==201,registered.text
                    def dispatch(steps):
                        for step in steps:
                            payload={'status':step, **({'collection':'collected'} if step=='delivered' else {})}
                            transition=client.patch(shipment,json=payload)
                            assert transition.status_code==200,transition.text
                    dispatch(('ready',))
                    current=actors['super_admin']
                    with patch.object(operations,'account_connection',writer):
                        first_courier,assigned=courier_rows
                        for courier in (first_courier,assigned):
                            response=client.put(f'/api/staff/deliveries/{first}/courier',json={'user_id':courier['user_id']})
                            assert response.status_code==200,response.text
                        estimate_url=f'/api/logistics/shipments/{first}/estimate'
                        expected_arrival=(datetime.now(timezone.utc)+timedelta(days=1)).replace(microsecond=0)
                        assert client.put(estimate_url,json={'estimated_delivery_at':expected_arrival.isoformat()}).status_code==204
                        current=actors['customer']
                        order_tracking=client.get(f'/api/orders/{first}/tracking')
                        assert datetime.fromisoformat(order_tracking.json()['estimated_delivery_at'])==expected_arrival
                        assert client.put(estimate_url,json={'estimated_delivery_at':None}).status_code==403
                        current=first_courier
                        assert client.get(f'/api/orders/{first}/tracking').status_code==404
                        assert client.get('/api/courier/deliveries').json()['items']==[]
                        assert client.get(f'/api/operational-invoices/{first}').status_code==404
                        assert client.get(f'/api/operational-invoices/{first}/pdf').status_code==404
                        assert client.get(f'/api/courier/deliveries?order_id={first}').json()['items']==[]
                        assert client.patch(f'/api/courier/deliveries/{first}',json={'status':'picked_up'}).status_code==404
                        # Real Argon2 login and session authorization, using the disposable reader.
                        del app.dependency_overrides[auth.get_current_user]
                        try:
                            with patch.object(auth,'get_connection',reader), patch.object(auth.session_store,'enabled',return_value=False):
                                success=client.post('/api/auth/login',json={'email':assigned['email'],'password':'disposable-test-password'})
                                assert success.status_code==200,success.text
                                assert success.json()['role']=='courier'
                                assert len(client.get('/api/courier/deliveries').json()['items'])==1
                                linked = client.get(f'/api/courier/deliveries?order_id={first}')
                                assert [item['order_id'] for item in linked.json()['items']]==[str(first)]
                                assert client.get('/api/bi/reports?source=live').status_code==403
                                assert client.get(f'/api/operational-invoices/{first}').status_code==200
                                assert client.get(f'/api/operational-invoices/{first}/pdf').content.startswith(b'%PDF-')
                                assert client.get('/api/operational-invoices').json()['items'][0]['order_id']==str(first)
                                assert client.post(f'/api/operational-invoices/{first}/payments',json={}).status_code==403
                                endpoint=f'/api/courier/deliveries/{first}'
                                for new_status in ('picked_up','in_transit'):
                                    assert client.patch(endpoint,json={'status':new_status}).status_code==200
                                tracking=f'/api/orders/{first}/tracking'
                                location=endpoint+'/location'
                                for no_consent in (False,1,'true'):
                                    assert client.put(location,json={'latitude':0,'longitude':0,'consent':no_consent}).status_code==422
                                assert client.put(location,json={'latitude':0,'longitude':0,'consent':True}).status_code==204
                                assert client.get(tracking).json()['location']=={'latitude':0,'longitude':0}
                                assert client.delete(location).status_code==204
                                assert client.get(tracking).json()['location'] is None
                                assert client.put(location,json={'latitude':0,'longitude':0,'consent':True}).status_code==204
                                assert client.patch(endpoint,json={'status':'failed'}).status_code==422
                                assert client.patch(endpoint,json={'status':'failed','notes':'Road closure'}).status_code==200
                                assert client.patch(endpoint,json={'status':'out_for_delivery'}).status_code==200
                                delivered=client.patch(endpoint,json={'status':'delivered','collection':'collected'})
                                assert delivered.status_code==200,delivered.text
                                data=client.get(tracking).json()
                                assert data['location'] is None and data['tracking_stages']['delivered']
                        finally:
                            app.dependency_overrides[auth.get_current_user]=lambda:current
                current=actors['super_admin']
                with patch.object(operations,'account_connection',writer):
                    cash_invoice=f'/api/operational-invoices/{first}'
                    invoice=client.get(cash_invoice)
                    assert invoice.status_code==200,invoice.text
                    assert float(invoice.json()['outstanding'])==40
                    event={'request_id':str(uuid4()),'kind':'payment','amount':'40.00','reference':'staging-cash'}
                    def post(event):
                        return client.post(cash_invoice+'/payments',json=event)
                    assert post(event).json()['payment_status']=='paid'
                    assert len(post(event).json()['payments'])==1
                    assert post({**event,'request_id':str(uuid4())}).status_code==409
                    refund={**event,'request_id':str(uuid4()),'kind':'refund','amount':'10.00','reference':'staging-refund'}
                    assert post(refund).json()['payment_status']=='partially_refunded'
                    assert len(post(refund).json()['payments'])==2
                    assert post({**refund,'request_id':str(uuid4()),'amount':'40.00'}).status_code==409
                    pdf=client.get(cash_invoice+'/pdf')
                    assert pdf.content.startswith(b'%PDF-'),pdf.text
                    (output/f'{profile}-invoice.pdf').write_bytes(pdf.content)
                    status(eur_id,'confirmed')
                    # Use the existing company in this disposable fixture and exercise
                    # the assignment API for an independent EUR billing document.
                    with connect() as db:
                        db.execute("INSERT INTO public.logistics_shipments(order_id,courier_id,tracking_code,history) VALUES (%s,%s,%s,'[]'::jsonb)",(eur_id,courier_id,uuid4()))
                    eur_invoice=f'/api/operational-invoices/{eur_id}'
                    assignment=f'/api/staff/deliveries/{eur_id}/courier'
                    for courier in (first_courier,assigned):
                        current=actors['super_admin']
                        assert client.put(assignment,json={'user_id':courier['user_id']}).status_code==200
                        current=courier
                        assert client.get(eur_invoice).json()['currency']=='EUR'
                        assert client.get(eur_invoice+'/pdf').content.startswith(b'%PDF-')
                    current=first_courier
                    assert client.get(eur_invoice).status_code==404
                    assert client.get(eur_invoice+'/pdf').status_code==404
                    current=actors['super_admin']
                    for step in ('processing','shipped','delivered'):
                        status(eur_id,step)
                    card={'request_id':str(uuid4()),'kind':'payment','amount':'14.80','reference':'staging-terminal'}
                    assert client.post(eur_invoice+'/payments',json=card).json()['payment_status']=='paid'
                    current=actors['customer']
                    assert client.get(eur_invoice).json()['currency']=='EUR'
                    assert client.get(eur_invoice+'/pdf').content.startswith(b'%PDF-')
                    assert client.post(eur_invoice+'/payments',json=card).status_code==403
                    current={'role':'customer','user_id':999999}
                    assert client.get(eur_invoice).status_code==404
                    assert client.get(eur_invoice+'/pdf').status_code==404
                    current={'role':'supervisor','user_id':999997}
                    assert client.get(eur_invoice).status_code==200
                    assert client.get(eur_invoice+'/pdf').content.startswith(b'%PDF-')
                    assert client.post(eur_invoice+'/payments',json=card).status_code==403
                    current={'role':'payment_admin','user_id':999998}
                    assert client.get(eur_invoice).json()['billing'] is None
                    assert client.get(eur_invoice+'/pdf').content.startswith(b'%PDF-')
                    assert client.post(eur_invoice+'/payments',json=card).status_code==403
                    current=actors['super_admin']
                url = f'/api/bi/reports?source=live&start={today}&end={today}'
                live_rows=client.get(url).json()['rows']
                assert {row['currency'] for row in live_rows}=={'EUR','GBP'}
                before=next(row for row in live_rows if row['currency']=='GBP')
                assert (before['units'],before['cancelled'])==(4,1)
                body = {'request_id':str(uuid4()),'product_id':product,'quantity':2,'restock':True}
                endpoint=f'/api/staff/orders/{first}/returns'
                original=client.post(endpoint,json=body)
                assert original.status_code==200,original.text
                assert client.post(endpoint,json=body).json()==original.json()
                assert client.post(endpoint,json={**body,'request_id':str(uuid4()),'quantity':3}).status_code==409
                after=next(row for row in client.get(url).json()['rows'] if row['currency']=='GBP')
                assert (after['returned_units'],after['restocked_units'],after['units'])==(2,2,4)
                with connect() as db:
                    stock = db.execute('SELECT stock_quantity FROM products WHERE product_id=%s',(product,)).fetchone()
                    assert stock['stock_quantity']==4
                    assert db.execute("SELECT count(*) AS n FROM invoices WHERE invoice_no='10001'").fetchone()['n']==1
                with connect() as db:
                    if profile=='pr2':
                        db.execute("""UPDATE products SET inventory_incoming=6,
                                   inventory_expected_date=current_date+1 WHERE product_id=%s""", (product,))
                    db.execute('UPDATE products SET stock_quantity=stock_quantity+2 WHERE product_id=%s',(product,))
                inventory = client.get('/api/bi/inventory?source=live').json()
                with contextmanager(reader)() as db:
                    stock = bi_live.inventory(db,bi_live.period(None,None),7)['rows'][0]
                    assert stock['stock']==6
                    if profile=='pr2':
                        assert stock['incoming']==6 and stock['reserved_orders']==0
                    historical = bi_analytics.window(db,None,None,complete_only=False)
                    assert historical['end'].isoformat()=='2011-12-01'
                    indexes = db.execute("""
                        SELECT count(*) AS healthy FROM pg_index WHERE indisvalid AND indisready
                        AND indexrelid IN ('public.customer_orders_bi_created_at_idx'::regclass,
                                           'public.inventory_adjustments_product_time'::regclass)
                    """).fetchone()
                    assert indexes['healthy']==2,indexes
                    readiness=bi_readiness.check(db)
                    assert readiness['returns_available'] and readiness['stock_available']
                    assert not any(row['ready'] for row in readiness['evaluations'])
                for name,value in (('reports-live',client.get(url).json()),('inventory-live',inventory),
                                   ('readiness',readiness)):
                    (output/f'{profile}-{name}.json').write_text(json.dumps(value,default=str),encoding='utf-8')
    finally:
        app.dependency_overrides.clear()
    print(profile,'PASS checkout race, delivery, cancellation replay, return replay, instant BI visibility, and readiness',flush=True)


def measure_load(connect, count):
    with connect() as db:
        db.execute("""
            INSERT INTO customer_orders(user_id,request_id,request_hash,address,city,postal_code,country,
                phone,payment_method,items,total,created_at,status,stock_reserved)
            SELECT u.user_id,gen_random_uuid(),'load-fixture','Test','Test','10000','Test','0','cash',
                    jsonb_build_array(jsonb_build_object('product_id',p.product_id,
                        'quantity',1,'unit_price','10','stock_code',p.stock_code,'description',p.description)),
                    10, current_date-mod(i,180)*interval '1 day', 'delivered',false
            FROM generate_series(1,%s) i
            CROSS JOIN (SELECT user_id FROM users WHERE role='customer' LIMIT 1) u
            CROSS JOIN (SELECT product_id,stock_code,description FROM products WHERE stock_code='BI-QA') p
        """, (count,))
        db.commit()
        db.execute('ANALYZE customer_orders')
        db.commit()
    def read(index):
        started=time.perf_counter()
        with connect() as db:
            db.execute('SET TRANSACTION READ ONLY')
            db.execute('SET LOCAL ROLE retail_api_readonly')
            end=datetime.now(timezone.utc).date()
            params=bi_live.period(end-timedelta(days=179),end)
            if index % 2:
                assert bi_live.report(db,params)
            else:
                assert bi_live.inventory(db,params,30)['rows']
        return (time.perf_counter()-started)*1000
    with ThreadPoolExecutor(max_workers=8) as pool:
        timings=sorted(pool.map(read,range(32)))
    print(f'Load: {count} isolated orders; 32 report/inventory reads, 8 workers; '
          f'p50={median(timings):.1f}ms p95={timings[30]:.1f}ms max={timings[-1]:.1f}ms',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--postgres-bin',type=Path,required=True)
    parser.add_argument('--profile',choices=('main','pr2','rms'),required=True)
    parser.add_argument('--load-orders',type=int,choices=(0,50000),default=0)
    parser.add_argument('--browser',action='store_true',help='Exercise the UI using real isolated database sessions')
    parser.add_argument('--financial',action='store_true',help='Verify operational financial performance in the disposable lab')
    parser.add_argument('--full-suite',action='store_true',help='Run the complete read-only backend suite in the main lab')
    args=parser.parse_args()
    if args.full_suite and args.profile!='main':
        parser.error('--full-suite requires --profile main')
    output=(ROOT/'local-artifacts/bi-phase3').resolve()
    output.mkdir(parents=True,exist_ok=True)
    try:
        run(args.postgres_bin.resolve(),output,args.profile,args.load_orders,browser=args.browser,full_suite=args.full_suite,financial=args.financial)
    except subprocess.CalledProcessError as exc:
        print(exc.stderr)
        raise
