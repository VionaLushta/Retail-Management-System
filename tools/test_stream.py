"""Opt-in integration test. Disposable PostgreSQL with a unique container and test.* Kafka only."""
import os
import json
import secrets
import subprocess
import sys
import time
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
from decimal import Decimal
from unittest.mock import patch
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.update(RETAIL_STREAM_ENV='testing',RETAIL_KAFKA_BROKERS='127.0.0.1:9092',RETAIL_EUR_DELIVERY_FEE='2.30')
from backend.stream_worker import db,topics,producer,publish_one,envelope,send
from backend.stream_api import snapshot
from backend import orders, auth
from fastapi.testclient import TestClient
from fastapi import FastAPI, APIRouter
from backend.stream_api import router
import threading
import uvicorn
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse

def sql(name):
    return (ROOT/'database'/name).read_text(encoding='utf8')

def setup(c):
    # No inventory ledger in this fixture. NULL version selects the quantity-only form.
    c.execute("""CREATE ROLE retail_account_writer;
        CREATE ROLE retail_publisher; CREATE ROLE retail_consumer; CREATE ROLE retail_stream_reader;
        CREATE TABLE users(user_id bigint PRIMARY KEY,notification_preferences jsonb,role text);
        INSERT INTO users VALUES (1,NULL,'customer'),(9,NULL,'super_admin');
        CREATE TABLE products(product_id bigint PRIMARY KEY,unit_price numeric(12,2),unit_price_eur numeric(12,2),
            description text,stock_code text,is_active bool,catalog_metadata jsonb,promotion_kind text,
            promotion_value numeric(12,2),promotion_starts_at timestamptz,promotion_ends_at timestamptz,
            inventory_discontinued boolean default false,stock_updated_at timestamptz,inventory_version bigint,inventory_order_reserved bigint DEFAULT 0);
        CREATE TABLE logistics_shipments(order_id bigint PRIMARY KEY,assigned_user_id bigint,status text);
        CREATE TABLE communication_notifications(recipient_id bigint, title text);
        CREATE TABLE order_returns(order_id bigint,request_id uuid,product_id bigint,quantity int,received_at timestamptz, PRIMARY KEY(order_id,request_id));""")
    c.execute(sql('migrations/002_customer_orders.sql'))
    c.execute(sql('migrations/003_order_delivery_details.sql'))
    c.execute(sql('migrations/005_order_delivery_location.sql'))
    c.execute("""ALTER TABLE customer_orders ADD status text DEFAULT 'pending', ADD currency text DEFAULT 'GBP',
      ADD delivery_fee numeric DEFAULT 0, ADD delivery_address_details jsonb;""")
    c.execute(sql('migrations/007_product_inventory.sql'))
    finance=sql('migrations/018_operational_finance_couriers.sql')
    c.execute(finance[finance.index('CREATE TABLE public.operational_invoices'):finance.index('FOR EACH ROW EXECUTE FUNCTION public.issue_operational_invoice();')+len('FOR EACH ROW EXECUTE FUNCTION public.issue_operational_invoice();')])
    c.execute(sql('stream/022_stream.sql'))
    c.execute(sql('stream/023_stream_read_indexes.sql'))
    c.execute(sql('stream_permissions.sql'))
    c.execute(sql('stream_checks.sql'))
    c.execute(sql('stream_baseline.sql'))
    c.execute("SET search_path=public,retail_stream")

def wait_until(test,seconds=60):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if test(): return
        time.sleep(.4)
    raise AssertionError('timeout')

def browser_check(c):
    from backend import routes
    app=FastAPI()
    app.include_router(router)
    app.get('/api/auth/me')(auth.me)
    # Only expose the existing stock list and optimistic quantity update in the lab.
    inventory_router=APIRouter()
    inventory_router.routes.extend(route for route in routes.router.routes
                                   if route.endpoint in (routes.inventory, routes.adjust_stock))
    app.include_router(inventory_router)
    def inventory_connection():
        with db('inventory') as inventory:
            yield inventory
    app.dependency_overrides[routes.get_connection]=inventory_connection
    root=ROOT/'frontend/dist'
    app.mount('/assets',StaticFiles(directory=root/'assets'))
    @app.get('/')
    @app.get('/admin')
    @app.get('/app/intelligence')
    @app.get('/app/inventory')
    @app.get('/app/intelligence/live')
    def page():
        return HTMLResponse((root/'index.html').read_text().replace('<head>',
            '<head><meta name="retail-stream" content="enabled">'))
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=58122,access_log=False,log_level='error'))
    thread=threading.Thread(target=server.run,daemon=True)
    admin=dict(user_id=9,role='super_admin',first_name='Test',last_name='Admin',email='test@example.invalid',is_active=True)
    with patch.object(auth,'COOKIE','retail_lab_session'), \
         patch.object(auth,'user_by_id',side_effect=lambda uid:admin if uid==9 else None), \
         patch.object(auth.session_store,'enabled',return_value=False), \
         patch.object(routes,'account_connection',contextmanager(inventory_connection)):
        with TestClient(app,base_url='http://127.0.0.1') as probe:
            probe.cookies.set(auth.COOKIE,auth.create_session(9))
            response=probe.get('/api/inventory')
            assert response.status_code==200,response.status_code
        thread.start()
        try:
            wait_until(lambda:server.started,10)
            flags=['--present'] if '--present' in sys.argv else []
            with subprocess.Popen(['node','tools/stream-check.mjs',*flags],cwd=ROOT/'frontend',
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as browser:
                browser.stdin.write(auth.create_session(9)+'\n')
                browser.stdin.flush()
                assert browser.stdout.readline().strip()=='READY'
                if flags and '--inventory' not in sys.argv:
                    input('PostgreSQL test only. Press Enter to change stock from 7 to 3. ')
                c.execute('UPDATE products SET stock_quantity=3')
                event_id=c.execute("""SELECT id FROM retail_stream.outbox WHERE kind='inventory.low'
                                      ORDER BY seq DESC LIMIT 1""").fetchone()['id']
                wait_until(lambda:c.execute("""SELECT 1 FROM retail_stream.outbox
                    WHERE id=%s AND state='published'""",(event_id,)).fetchone())
                wait_until(lambda:c.execute('SELECT 1 FROM retail_stream.facts WHERE id=%s',(event_id,)).fetchone())
                browser.stdin.write(f'{event_id}\n')
                browser.stdin.flush()
                print(browser.stdout.read(),flush=True)
                assert browser.wait()==0
        finally:
            server.should_exit=True
            thread.join(20)

def check(c,publisher):
    def count(q):
        return next(iter(c.execute(q).fetchone().values()))
    c.execute("""INSERT INTO products(product_id,stock_code,description,unit_price,unit_price_eur,
        is_active,stock_quantity) VALUES (1,'ABC','Private text',10,10,true,6)""")
    with c.transaction() as tx:
        c.execute('UPDATE products SET stock_quantity=0')
        from psycopg import Rollback
        raise Rollback(tx)
    assert count("SELECT count(*) FROM outbox WHERE kind='inventory.out'")==0
    print('PASS rollback',flush=True)
    payload=dict(request_id=str(uuid4()),address='Private Street',phone='+38344000000',city='Prishtin\xeb',
      postal_code='10000',country='Kosovo',address_details=dict(municipality='Prishtin\xeb',house_number='12B'),
      delivery=dict(first_name='Test',last_name='Recipient',courier='mali'),
      exchange_rate='1.00000000',exchange_rate_date='2026-12-24',currency='EUR',expected_delivery_fee='2.30',
      items=[dict(product_id=1,quantity=1,unit_price='10.00')],payment_method='cash')
    app=FastAPI()
    app.include_router(orders.router)
    app.include_router(router)
    user={'user_id':1,'role':'customer'}
    app.dependency_overrides[auth.get_current_user]=lambda:user
    @contextmanager
    def connection():
        with c.transaction(): yield c
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',4000)) as client, patch.object(orders,'account_connection',connection), patch.object(orders.neon_runtime,'required',return_value=True), patch.object(orders,'publish_order_event'),patch.object(orders,'email_allowed',return_value=False):
        response=client.post('/api/my/orders',json=payload)
        assert response.status_code==201,response.status_code
        assert count('SELECT stock_quantity FROM products')==5
        assert count("SELECT count(*) FROM outbox WHERE kind='orders.created'")==1
        assert client.get('/api/stream/analytics').status_code==403
        print('PASS checkout, stock, authorization',flush=True)
    c.execute("UPDATE customer_orders SET status='confirmed'")
    c.execute("""INSERT INTO operational_payment_events VALUES(gen_random_uuid(),1,'payment',12.30,'cash','private',1,now());
      INSERT INTO logistics_shipments VALUES(1,2,'registered');
      UPDATE logistics_shipments SET status='accepted';
      UPDATE logistics_shipments SET status='rescheduled';
      UPDATE logistics_shipments SET status='delivered';
      UPDATE customer_orders SET status='delivered';
      INSERT INTO communication_notifications VALUES(1,'Private text');
      UPDATE products SET stock_quantity=0;
      UPDATE products SET stock_quantity=7,unit_price=12;
      INSERT INTO operational_payment_events VALUES(gen_random_uuid(),1,'refund',2,'cash','private refund',1,now())""")
    with c.transaction():
        orders.save_order(c,1,orders.CheckoutRequest(**{**payload,'request_id':uuid4(), 'items':[{**payload['items'][0], 'unit_price':'12.00'}]}))
        c.execute("UPDATE customer_orders SET status='cancelled' WHERE order_id=2")
    assert count('SELECT stock_quantity FROM products')==7
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',4000)) as client, patch.object(orders,'account_connection',connection):
        assert client.get('/api/my/orders/1').json()['status']=='delivered'
        user['user_id']=3
        assert client.get('/api/my/orders/1').status_code==404
        user['user_id']=1
        print('PASS order status and owner isolation',flush=True)
    assert 'Private' not in str(c.execute('SELECT payload FROM outbox').fetchall())
    from confluent_kafka import Producer
    bad=Producer({'bootstrap.servers':'127.0.0.1:1','message.timeout.ms':500,'log_level':0})
    publish_one(publisher,bad)
    assert count("SELECT count(*) FROM outbox WHERE state='retry'")==1
    print('PASS offline publisher retry',flush=True)
    p=producer()
    with patch.object(auth,'get_current_user',return_value=user),client.websocket_connect('ws://127.0.0.1/api/stream/ws',headers={'origin':'http://127.0.0.1'}) as ws:
        assert ws.receive_json()['type']=='sync'
        def drain():
            while publish_one(publisher,p): pass
            return count("SELECT count(*) FROM outbox WHERE state<>'published'")==0
        wait_until(drain)
        wait_until(lambda:count('SELECT count(*) FROM facts')==count('SELECT count(*) FROM outbox'))
        # A consumer group rebalance may take longer than the heartbeat interval.
        deadline=time.monotonic()+45
        updates=ws.receive_json()
        while updates['type']=='heartbeat' and time.monotonic()<deadline:
            updates=ws.receive_json()
        assert updates['type']=='changes',updates['type']
        assert all(x['topic'] not in ('retail.inventory','retail.products') for x in updates['events'])
    print('PASS consumer to customer websocket',flush=True)
    event=envelope(c.execute("SELECT * FROM outbox WHERE kind='payments.received'").fetchone())
    send(p,event.topic,event.key,event.model_dump_json(exclude_none=True))
    send(p,event.topic,event.key,'{}')
    wait_until(lambda:count('SELECT count(*) FROM failures')>0)
    assert count("SELECT count(*) FROM facts WHERE kind='payments.received'")==1
    assert count("SELECT count(DISTINCT kind) FROM facts WHERE kind IN ('inventory.low','inventory.out','inventory.restocked','payments.invoice_issued','deliveries.assigned','orders.cancelled','products.price_changed')")==7
    assert count("SELECT count(DISTINCT payload->>'status') FROM facts WHERE kind='deliveries.changed' AND payload->>'status' IN ('accepted','rescheduled')")==2
    now=datetime.now(timezone.utc)
    report=snapshot(c,now-timedelta(hours=1),now,'minute','EUR','','','','')
    assert sum(x['revenue'] for x in report['series'])==Decimal('10.30')
    for interval in ('minute','hour','day','week','month'):
        for currency,net in [('EUR','10.30'),('GBP','0')]:
            window=snapshot(c,now-timedelta(hours=1),now+timedelta(minutes=2),interval,currency,'','','','')
            assert sum(x['revenue'] for x in window['series'])==Decimal(net)
            assert sum(x['orders'] for x in window['series'])==2
    assert report['units']==1 and report['inventory']['empty']==0
    assert len(report['feed'])==count('SELECT count(*) FROM outbox')
    print('PASS analytics, net revenue, duplicate, invalid, assignments, alerts, invoices, cancellations',flush=True)

def main():
    password=secrets.token_hex(24)
    name='retail-stream-check-'+uuid4().hex[:10]
    subprocess.run(['docker','run','--rm','--name',name,'-d','--tmpfs','/var/lib/postgresql',
       '-p','127.0.0.1:55432:5432','-e','POSTGRES_PASSWORD','-e','POSTGRES_DB=retail_stream_test',
       'postgres:18.7-alpine'],env={**os.environ,'POSTGRES_PASSWORD':password},check=True)
    worker=None
    try:
        for role in ('READER','PUBLISHER','CONSUMER'):
            os.environ['RETAIL_STREAM_'+role+'_DSN']=f'host=127.0.0.1 port=55432 dbname=retail_stream_test user=postgres password={password}'
        wait_until(lambda:subprocess.run(['docker','exec',name,'pg_isready','-h','127.0.0.1','-U','postgres'],capture_output=True).returncode==0)
        topics()
        with db('reader',autocommit=True) as c:
            c.execute('SET search_path=public')
            setup(c)
            from psycopg import sql as query
            c.execute('CREATE ROLE lab_inventory; GRANT SELECT(user_id,role) ON public.users TO lab_inventory; GRANT SELECT, UPDATE(stock_quantity) ON public.products TO lab_inventory')
            for role,login in [('publisher','retail_publisher'),('consumer','retail_consumer'),('reader','retail_stream_reader'),('inventory','lab_inventory')]:
                secret=secrets.token_hex(24)
                c.execute(query.SQL('ALTER ROLE {} LOGIN PASSWORD {}').format(query.Identifier(login),query.Literal(secret)))
                os.environ['RETAIL_STREAM_'+role.upper()+'_DSN']=f'host=127.0.0.1 port=55432 dbname=retail_stream_test user={login} password={secret}'
            with db('publisher',autocommit=True) as publisher:
                assert not publish_one(publisher,producer())
            def start_worker(role):
                return subprocess.Popen([sys.executable,'-B','-m','backend.stream_worker',role],cwd=ROOT)
            worker=start_worker('consumer')
            with db('publisher',autocommit=True) as publisher:
                with patch('backend.eur_checkout.gbp_to_eur_rate', return_value=(Decimal('1'),datetime(2026,12,24).date())):
                    check(c,publisher)
            if '--browser' in sys.argv or '--present' in sys.argv:
                # Only start after the deliberate offline/retry checks. Keep publishing
                # and probing the broker for the full lifetime of the dashboard.
                pub=start_worker('publisher')
                try:
                    wait_until(lambda:c.execute("""SELECT count(*)=2 AS ready FROM health
                        WHERE updated>now()-interval '35 seconds' AND broker
                        AND (worker='publisher' OR (worker='consumer' AND lag=0))""").fetchone()['ready'])
                    browser_check(c)
                finally:
                    pub.terminate()
                    pub.wait()
            if '--outage' in sys.argv:
                broker=os.environ['AUDIT_BROKER']
                pub=start_worker('publisher')
                try:
                    wait_until(lambda:c.execute("""SELECT 1 FROM health WHERE worker='publisher'
                        AND broker AND updated>now()-interval '5 seconds'""").fetchone())
                    subprocess.run(['docker','pause',broker],check=True)
                    try:
                        c.execute('UPDATE products SET stock_quantity=11')
                        wait_until(lambda:c.execute("""SELECT 1 FROM outbox WHERE state='retry'
                            AND kind='inventory.changed' AND payload->>'stock'='11'""").fetchone())
                        wait_until(lambda:c.execute("SELECT 1 FROM health WHERE NOT broker").fetchone())
                    finally:
                        subprocess.run(['docker','unpause',broker],check=True)
                    resumed=c.execute('SELECT clock_timestamp() AS t').fetchone()['t']
                    wait_until(lambda:c.execute("""SELECT 1 FROM facts WHERE kind='inventory.changed'
                         AND payload->>'stock'='11'""").fetchone(),90)
                    wait_until(lambda:c.execute("""SELECT count(*)=2 AS healthy FROM health
                        WHERE updated>%s AND broker AND (worker='publisher' OR lag=0)""",(resumed,)).fetchone()['healthy'])
                    assert worker.poll() is None and pub.poll() is None
                    assert c.execute("""SELECT count(*) AS n FROM facts WHERE kind='inventory.changed'
                        AND payload->>'stock'='11'""").fetchone()['n']==1
                    assert not c.execute('SELECT 1 FROM outbox o LEFT JOIN facts f USING(id) WHERE f.id IS NULL').fetchone()
                    assert c.execute("SELECT count(*) AS n FROM facts WHERE kind='payments.received'").fetchone()['n']==1
                    print('PASS broker pause, resume, worker recovery and deduplication')
                finally:
                    pub.terminate()
                    pub.wait()
    finally:
        if worker:
            worker.terminate()
            worker.wait()
        subprocess.run(['docker','stop',name],check=True)

if __name__=='__main__':
    def block_mail(event, args):
        if event.startswith('smtplib.'):
            raise RuntimeError('SMTP disabled during integration tests')
    sys.addaudithook(block_mail)
    if '--outage' not in sys.argv:
        main()
    else:
        # Derive a standalone, disposable broker. Never stop the shared lab or mount its volume.
        config=json.loads(subprocess.check_output(
            ['docker','compose','-f',str(ROOT/'compose.kafka.yml'),'config','--format','json']))
        service=config['services']['broker']
        env=service['environment']
        env['KAFKA_ADVERTISED_LISTENERS']='LOCAL://127.0.0.1:19092,INTERNAL://localhost:29092'
        env['KAFKA_CONTROLLER_QUORUM_VOTERS']='1@localhost:9093'
        name='audit-kafka-'+uuid4().hex[:12]
        os.environ.update(AUDIT_BROKER=name,RETAIL_KAFKA_BROKERS='127.0.0.1:19092')
        subprocess.run(['docker','run','--rm','--name',name,'-d','-p','127.0.0.1:19092:9092',
            *['--env='+k+'='+v for k,v in env.items()],service['image']],check=True)
        try:
            wait_until(lambda:subprocess.run(['docker','exec',name,'/opt/kafka/bin/kafka-topics.sh',
                '--bootstrap-server','localhost:29092','--list'],capture_output=True,timeout=45).returncode==0)
            main()
        finally:
            subprocess.run(['docker','stop',name],check=True)
