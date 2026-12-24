"""Financial verification on the disposable main-profile PostgreSQL rehearsal."""
from contextlib import contextmanager
from datetime import date
from io import BytesIO
from statistics import median
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend import auth, finance, financial_performance
from backend.main import app


def verify(connect):
    with connect() as db:
        buyer = db.execute("SELECT user_id FROM users WHERE role='customer' LIMIT 1").fetchone()['user_id']
        admin = db.execute("SELECT user_id FROM users WHERE role='super_admin' LIMIT 1").fetchone()['user_id']
        product = db.execute("SELECT product_id FROM products WHERE stock_code='BI-QA'").fetchone()['product_id']

        def order(currency, value, created, status, issued=None):
            key = db.execute("""INSERT INTO customer_orders(user_id,request_id,request_hash,address,city,
                postal_code,country,phone,payment_method,items,total,created_at,status,stock_reserved,
                currency,delivery_address_details)
                VALUES (%s,%s,'finance-fixture','Test','Prishtina','10000','Kosovo','+38344123456','card',
                    jsonb_build_array(jsonb_build_object('product_id',%s::bigint,'quantity',1,'unit_price',%s::numeric)),
                    %s,%s,%s,false,%s,'{"municipality":"Prishtina"}') RETURNING order_id""",
                (buyer,uuid4(),product,value,value,created,status,currency)).fetchone()['order_id']
            if issued:
                db.execute("""INSERT INTO operational_invoices(order_id,invoice_no,issued_at,currency,total,
                    delivery_fee,items,billing) SELECT order_id,'FIN-QA-'||order_id,%s,currency,total,0,items,'{}'
                    FROM customer_orders WHERE order_id=%s""",(issued,key))
            return key

        def event(key, kind, value, when):
            db.execute("""INSERT INTO operational_payment_events(request_id,order_id,kind,amount,method,
                reference,actor_id,recorded_at) VALUES (%s,%s,%s,%s,'card',%s,%s,%s)""",
                (uuid4(),key,kind,value,str(uuid4()),admin,when))

        first = order('GBP',100,'2024-01-31 23:59:59+00','confirmed','2024-01-31 23:59:59+00')
        cancelled = order('GBP',40,'2024-02-01 00:00+00','cancelled','2024-02-01 00:00+00')
        order('GBP',25,'2024-02-02 12:00+00','pending')
        old = order('GBP',80,'2023-12-31 12:00+00','confirmed','2023-12-31 12:00+00')
        eur = order('EUR',60,'2024-02-01 12:00+00','confirmed','2024-02-01 12:00+00')
        event(first,'payment',30,'2024-01-31 23:59:59+00')
        event(first,'payment',20,'2024-02-01 01:00+00')
        event(first,'refund',10,'2024-02-02 01:00+00')
        event(cancelled,'payment',40,'2024-02-01 01:00+00')
        event(cancelled,'refund',40,'2024-02-02 02:00+00')
        event(old,'payment',15,'2024-02-01 02:00+00')
        event(eur,'payment',20,'2024-02-01 01:00+00')
        event(eur,'refund',5,'2024-02-02 01:00+00')
        db.execute("""INSERT INTO expenses(category,description,amount,expense_date,updated_by,cancelled_at)
            VALUES ('QA','Active synthetic',12,'2024-01-31',%s,NULL),
                   ('QA','Cancelled synthetic',99,'2024-02-01',%s,now())""",(admin,admin))
        # A legacy historical payment is intentionally absent from the canonical event ledger.
        legacy = db.execute("""INSERT INTO invoices(invoice_no,invoice_date)
            VALUES ('FIN-QA-HISTORICAL','2024-02-01') RETURNING invoice_id""").fetchone()['invoice_id']
        db.execute("""INSERT INTO payments(invoice_id,amount,payment_status,paid_at)
            VALUES (%s,500,'completed','2024-02-01')""",(legacy,))

    @contextmanager
    def writer(*, read_only):
        assert read_only
        with connect() as db:
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            db.execute('SET LOCAL ROLE retail_account_writer')
            assert db.execute('SELECT current_user AS role').fetchone()['role']=='retail_account_writer'
            yield db

    start, end = date(2024,1,31), date(2024,2,2)
    expected = dict(order_value='165.00',invoiced_amount='140.00',collected_payments='105.00',
                    outstanding_balance='50.00',refunds='50.00',net_collections='55.00',
                    order_count=3,cancelled_order_count=1,cancellation_rate='33.33',expenses='12.00')
    actor = {'user_id':admin,'role':'super_admin'}
    with patch.dict(app.dependency_overrides,{auth.get_current_user:lambda:actor}), \
         patch.object(finance,'account_connection',writer), \
         TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50111)) as client:
        path = '/api/finance/performance'
        filters = {'start':start.isoformat(),'end':end.isoformat(),'currency':'GBP'}
        for group in ('day','month','year'):
            response = client.get(path,params=dict(filters,group=group))
            assert response.status_code==200, response.text
            data = response.json()
            assert data['summary']==expected,data
            assert not any(data['quality'].values()), data['quality']
            assert len(data['rows'])=={'day':3,'month':2,'year':1}[group]
            if group=='day':
                assert data['rows'][0]['order_value']=='100.00'
                assert data['rows'][2]['net_collections']=='-50.00'
        result = client.get(path,params=dict(filters,currency='EUR')).json()['summary']
        assert result==dict(order_value='60.00',invoiced_amount='60.00',collected_payments='20.00',
                            outstanding_balance='40.00',refunds='5.00',net_collections='15.00',
                            order_count=1,cancelled_order_count=0,cancellation_rate='0.00',expenses=None),result
        empty = client.get(path,params=dict(filters,start='2022-01-01',end='2022-01-03',group='day')).json()
        assert len(empty['rows'])==3 and empty['summary']['order_count']==0 and empty['summary']['cancellation_rate'] is None
        csv = client.get(path,params=dict(filters,format='csv'))
        assert csv.status_code==200 and 'Total,GBP,165.00,140.00,105.00,50.00,50.00,55.00' in csv.text
        xlsx = client.get(path,params=dict(filters,format='xlsx'))
        assert xlsx.status_code==200 and load_workbook(BytesIO(xlsx.content)).active['H2'].value==55
        with connect() as db:
            db.execute("UPDATE operational_invoices SET total=45,currency='EUR' WHERE order_id=%s",(first,))
            db.execute("UPDATE operational_invoices SET delivery_fee=1 WHERE order_id=%s",(cancelled,))
            db.execute("UPDATE customer_orders SET status='confirmed' WHERE status='pending' AND total=25")
            db.execute("DELETE FROM operational_invoices WHERE order_id IN (SELECT order_id FROM customer_orders WHERE total=25)")
            event_date = '2024-03-01 00:00+00'
            db.execute("""INSERT INTO operational_payment_events(request_id,order_id,kind,amount,method,
                reference,actor_id,recorded_at) VALUES (gen_random_uuid(),%s,'refund',41,'card','QA-over',%s,%s)""",
                (first,admin,event_date))
        checks = client.get(path,params=filters).json()['quality']
        assert checks == dict(missing_invoices=1,total_mismatches=2,overpayments=1,
                              excess_refunds=1,currency_mismatches=1), checks
        assert not any(client.get(path,params=dict(filters,currency='EUR')).json()['quality'].values())
        print('PASS financial quality checks',flush=True)
        # Restore the original fixture before the concurrent and browser checks.
        with connect() as db:
            db.execute("UPDATE operational_invoices SET total=100,currency='GBP' WHERE order_id=%s",(first,))
            db.execute("UPDATE operational_invoices SET delivery_fee=0 WHERE order_id=%s",(cancelled,))
            db.execute("UPDATE customer_orders SET status='pending' WHERE status='confirmed' AND total=25")
            db.execute("DELETE FROM operational_payment_events WHERE order_id=%s AND reference='QA-over'",(first,))
        actor['role']='supervisor'
        assert client.get(path,params=filters).json()['summary']['expenses'] is None
        for role in ('payment_admin','customer','courier','logistics_manager'):
            actor['role']=role
            for fmt in ('json','csv','xlsx'):
                assert client.get(path,params=dict(filters,format=fmt)).status_code==403
    print('PASS financial ledger: daily/monthly/yearly, GBP/EUR, legacy exclusion, cancellation, refunds, outstanding, exports, roles',flush=True)
    # Commit a second payment between the two report queries on a disposable invoice.
    with connect() as db:
        db.execute("UPDATE customer_orders SET status='delivered' WHERE order_id=%s", (eur,))
    with writer(read_only=True) as db:
        params = ('EUR', start, end)
        before = financial_performance.read_performance(db,start,end,'day','EUR',expense_access=True)
        snapshot = db.execute('SELECT pg_current_snapshot() AS snapshot').fetchone()
        with connect() as other:
            other.execute('SELECT public.post_operational_payment(%s,%s,%s,%s,%s,%s)',
                          (eur,uuid4(),'payment',40,'QA-concurrent',admin))
        assert not any(db.execute(financial_performance.QUALITY_SQL,params).fetchone().values())
        assert snapshot == db.execute('SELECT pg_current_snapshot() AS snapshot').fetchone()
        assert before['summary']['outstanding_balance']=='40.00'
        assert financial_performance.read_performance(db,start,end,'day','EUR',expense_access=True)==before
    with writer(read_only=True) as db:
        after = financial_performance.read_performance(db,start,end,'day','EUR',expense_access=True)
        assert after['summary']['outstanding_balance']=='0.00'
    print('PASS concurrent payment and stable snapshot',flush=True)

def measure(connect):
    with connect() as db:
        buyer = db.execute("SELECT user_id FROM users WHERE role='customer' LIMIT 1").fetchone()['user_id']
        admin = db.execute("SELECT user_id FROM users WHERE role='super_admin' LIMIT 1").fetchone()['user_id']
        product = db.execute("SELECT product_id FROM products WHERE stock_code='BI-QA'").fetchone()['product_id']
        db.execute("""WITH inserted AS (
            INSERT INTO customer_orders(user_id,request_id,request_hash,address,city,postal_code,country,phone,
                payment_method,items,total,created_at,status,stock_reserved)
            SELECT %s,gen_random_uuid(),'finance-load','Test','Test','10000','Test','0','card',
              jsonb_build_array(jsonb_build_object('product_id',%s::bigint,'quantity',1,'unit_price',10)),
              10,'2023-01-01 00:00:00+00'::timestamptz + (n%%180)*interval '1 day','confirmed',false
            FROM generate_series(1,50000) n RETURNING order_id,currency,total,items,created_at
        ), documents AS (
            INSERT INTO operational_invoices(order_id,invoice_no,issued_at,currency,total,delivery_fee,items,billing)
            SELECT order_id,'FIN-LOAD-'||order_id,created_at,currency,total,0,items,'{}' FROM inserted
            RETURNING order_id,issued_at
        )
        INSERT INTO operational_payment_events(request_id,order_id,kind,amount,method,reference,actor_id,recorded_at)
        SELECT gen_random_uuid(),order_id,'payment',5,'card','FIN-LOAD-'||order_id,%s,issued_at FROM documents""",
        (buyer,product,admin))
        db.execute('ANALYZE customer_orders')
        db.execute('ANALYZE operational_invoices')
        db.execute('ANALYZE operational_payment_events')
    timings=[]
    quality_timings=[]
    for _ in range(5):
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            db.execute('SET TRANSACTION READ ONLY')
            db.execute("SET LOCAL statement_timeout='10s'")
            started=perf_counter()
            result=financial_performance.read_performance(db,date(2023,1,1),date(2023,6,30),'month','GBP',expense_access=True)
            timings.append((perf_counter()-started)*1000)
            assert result['summary']['order_count']==50000,result['summary']
            assert result['summary']['invoiced_amount']=='500000.00'
            assert result['summary']['collected_payments']=='250000.00'
            started=perf_counter()
            checks=db.execute(financial_performance.QUALITY_SQL, ('GBP',date(2023,1,1),date(2023,6,30))).fetchone()
            quality_timings.append((perf_counter()-started)*1000)
            assert not any(checks.values()), checks
    print(f'PASS quality 50k median={median(quality_timings):.1f} ms max={max(quality_timings):.1f} ms',flush=True)
    print(f'PASS 50,000 orders/invoices/events, five sequential reads: median={median(timings):.1f} ms, max={max(timings):.1f} ms',flush=True)
