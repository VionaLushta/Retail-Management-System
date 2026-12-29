"""API behavior on isolated in-memory fixtures; runtime connection checked separately."""
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import socket
import runpy
import re
import warnings
import subprocess
import sys
import time
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from fastapi.testclient import TestClient
import psycopg

from .database import get_connection, read_only_connection
from .auth import get_current_user
from .main import app
from .test_fixtures import FixtureDB

ROOT = Path(__file__).resolve().parents[1]


class APITests(unittest.TestCase):
    before = after = None

    @classmethod
    def setUpClass(cls):
        cls.db = FixtureDB()
        cls.before = cls.db.snapshot()
        cls.client = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.after = cls.db.snapshot()
        cls.db.close()
        if cls.before != cls.after:
            raise AssertionError('In-memory fixture changed during API tests.')

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def setUp(self):
        # Explicit test doubles only: no mocked identity is installed by the
        # application/launcher, and no test users are written to PostgreSQL.
        app.dependency_overrides[get_current_user] = lambda: dict(
            user_id=999999,first_name='Test',last_name='Fixture',email='fixture@example.test',role='super_admin',is_active=True)
        app.dependency_overrides[get_connection] = lambda: self.db

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_sales_summary_real_aggregates_and_empty_range(self):
        summary = self.get('/api/reports/sales', start='2010-12-01', end='2010-12-01')
        self.assertEqual(summary['total_products'], 160)
        self.assertEqual(summary['invoice_count'], 6)
        self.assertEqual(summary['cancellation_count'], 1)
        self.assertEqual(Decimal(summary['returns']), Decimal('27.50'))
        self.assertEqual(Decimal(summary['gross_sales']), Decimal('382.40'))
        self.assertEqual(Decimal(summary['net_sales']), Decimal('354.90'))
        self.assertEqual(summary['monthly'][0]['label'], '2010-12')
        self.assertEqual(summary['countries'][0]['label'], 'Unknown')
        self.assertEqual(self.get('/api/reports/sales', start='2011-01-01')['invoice_count'], 0)
        response = self.client.get('/api/reports/sales', params={'start': '2011-01-01', 'end': '2010-12-01'})
        self.assertEqual(response.status_code, 422)

    def test_sales_summary_staff_permissions(self):
        for role, status in [('supervisor', 200), ('customer', 403), ('payment_admin', 403)]:
            app.dependency_overrides[get_current_user] = lambda: {'role': role}
            self.assertEqual(self.client.get('/api/reports/sales').status_code, status)

    def test_products_pagination_and_total(self):
        a = self.get('/api/products', page_size=3)
        b = self.get('/api/products', page=2, page_size=3)
        self.assertEqual(a['total'], 160)
        self.assertEqual(len(a['items']), 3)
        self.assertEqual(len(self.get('/api/products', page_size=100)['items']), 100)
        self.assertFalse({p['product_id'] for p in a['items']} & {p['product_id'] for p in b['items']})
        self.assertEqual(self.get('/api/products', page=1000000)['items'], [])

    def test_products_stock_description_price_and_null(self):
        p = self.get('/api/products', search='PADS')['items']
        pads = next(row for row in p if row['stock_code'] == 'PADS')
        self.assertEqual(Decimal(pads['current_price']), Decimal('0'))
        self.assertIs(pads['is_active'], False)
        rows = self.get('/api/products', search='WHITE HANGING HEART')['items']
        self.assertTrue(rows)
        self.assertTrue(all('WHITE HANGING HEART' in (r['description'] or '').upper() for r in rows))
        null_product = self.get('/api/products', search='10123G')['items'][0]
        self.assertIsNone(null_product['description'])
        detail = self.get('/api/products/' + str(pads['product_id']))
        self.assertEqual(detail, {key: pads[key] for key in detail})
        self.assertEqual(pads['regular_price'], pads['current_price'])

    def test_customers_search_nulls_and_projection(self):
        page = self.get('/api/customers', search='17850')
        self.assertEqual(page['total'], 1)
        customer = page['items'][0]
        self.assertEqual(customer['original_customer_id'], '17850')
        self.assertIsNone(customer['first_name'])
        self.assertIsNone(customer['email'])
        self.assertIsNone(customer['phone'])
        self.assertNotIn('user_id', customer)
        self.assertNotIn('created_at', customer)
        self.assertNotIn('password_hash', customer)
        self.assertEqual(self.get('/api/customers/' + str(customer['customer_id'])),
                         {**customer, 'city': None, 'address': None, 'has_account': False, 'customer_revision': None})
        self.assertIsNone(self.get('/api/customers', search='12431')['items'][0]['country'])

    def test_customers_pagination(self):
        a = self.get('/api/customers', page_size=2)
        b = self.get('/api/customers', page=2, page_size=2)
        self.assertEqual(a['total'], 3)
        self.assertNotEqual(a['items'], b['items'])

    def test_invoice_listing_and_linked_customer(self):
        page = self.get('/api/invoices', search='536365')
        self.assertEqual(page['total'], 1)
        self.assertEqual(page['items'][0]['customer']['original_customer_id'], '17850')
        self.assertEqual(Decimal(page['items'][0]['total']), Decimal('139.12'))
        self.assertTrue(page['items'][0]['invoice_date'].startswith('2010-12-01T08:26:00'))
        self.assertEqual(self.get('/api/invoices')['total'], 6)
        self.assertNotEqual(self.get('/api/invoices', page_size=2)['items'], self.get('/api/invoices', page=2, page_size=2)['items'])

    def invoice_by_number(self, number):
        match = next(i for i in self.get('/api/invoices', search=number)['items'] if i['invoice_no'] == number)
        return self.get('/api/invoices/' + str(match['invoice_id']))

    def test_invoice_negative_and_historical_prices(self):
        inv = self.invoice_by_number('C536379')
        self.assertEqual(Decimal(inv['total']), Decimal('-27.50'))
        self.assertLess(inv['items'][0]['quantity'], 0)
        total = Decimal('0')
        for item in inv['items']:
            self.assertIn('stock_code', item['product'])
            total += item['quantity'] * Decimal(item['unit_price'])
            self.assertEqual(Decimal(item['line_total']), item['quantity'] * Decimal(item['unit_price']))
        self.assertEqual(total, Decimal(inv['total']))
        self.assertIsInstance(inv['total'], str)

    def test_invoice_missing_customer_and_zero_price(self):
        inv = self.invoice_by_number('536414')
        self.assertIsNone(inv['customer'])
        self.assertEqual(Decimal(inv['items'][0]['unit_price']), Decimal('0'))
        self.assertEqual(Decimal(inv['total']), Decimal('0'))

    def test_invoice_duplicate_occurrences(self):
        inv = self.invoice_by_number('536409')
        self.assertEqual(len(inv['items']), 58)
        c = Counter((i['product']['stock_code'], i['quantity'], i['unit_price']) for i in inv['items'])
        self.assertEqual(sum(n-1 for n in c.values()), 4)
        self.assertEqual(len({i['invoice_item_id'] for i in inv['items']}), 58)
        self.assertEqual(Decimal(inv['total']), Decimal('243.28'))

    def test_invoice_never_substitutes_catalog_price(self):
        row = self.db.execute('''SELECT l.invoice_id,l.invoice_item_id,l.unit_price,p.unit_price AS current_price
            FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
            WHERE l.unit_price<>p.unit_price ORDER BY l.invoice_item_id LIMIT 1''').fetchone()
        self.assertIsNotNone(row)
        invoice = self.get('/api/invoices/' + str(row['invoice_id']))
        item = next(i for i in invoice['items'] if i['invoice_item_id'] == row['invoice_item_id'])
        self.assertEqual(Decimal(item['unit_price']), row['unit_price'])
        self.assertEqual(Decimal(item['product']['current_price']), row['current_price'])
        self.assertNotEqual(Decimal(item['unit_price']), Decimal(item['product']['current_price']))

    def test_pending_invoices_are_absent(self):
        self.assertEqual(self.get('/api/invoices', search='A563186')['total'], 0)
        self.assertEqual(self.get('/api/invoices', search='536591')['total'], 0)

    def test_not_found(self):
        for resource in ('products', 'customers', 'invoices'):
            response = self.client.get('/api/' + resource + '/9223372036854775807')
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()['error']['code'], 'not_found')

    def test_invalid_ids(self):
        for resource in ('products', 'customers', 'invoices'):
            for value in ('-1', '0', 'abc', '1.5', '9223372036854775808'):
                self.assertEqual(self.client.get('/api/' + resource + '/' + value).status_code, 422)

    def test_inventory_history_accepts_only_its_pagination_parameters(self):
        from fastapi import HTTPException, Request
        from .routes import validate_query

        def request(query):
            return Request({'type':'http','scheme':'http','server':('localhost',80),
                            'path':'/api/inventory/1/history','query_string':query,'headers':[],
                            'path_params':{'product_id':1}})

        validate_query(request(b'page=2&page_size=20'))
        for query in (b'page=1&page=2', b'search=unexpected'):
            with self.subTest(query=query), self.assertRaises(HTTPException) as failure:
                validate_query(request(query))
            self.assertEqual(failure.exception.status_code,422)

    def test_invalid_parameters(self):
        for resource in ('products', 'customers', 'invoices'):
            url = '/api/' + resource
            for params in ({'page': -1}, {'page': 0}, {'page_size': -1}, {'page_size': 101},
                           {'page_size': 0}, {'page': 1000001}, {'search': 'x'*201}, {'unexpected': 'x'}, {'page': 'abc'}):
                self.assertEqual(self.client.get(url, params=params).status_code, 422)
            self.assertEqual(self.client.get(url + '?page=1&page=2').status_code, 422)
            self.assertEqual(self.client.get(url + '/1?unexpected=x').status_code, 422)

    def test_sql_injection_and_literal_wildcards(self):
        for resource in ('products', 'customers', 'invoices'):
            for value in ("' OR 1=1 --", "'; DROP TABLE products; --"):
                self.assertEqual(self.get('/api/' + resource, search=value)['total'], 0)
        # A percent sign is a literal substring, not an unbounded match-all.
        self.assertLess(self.get('/api/products', search='%')['total'], 160)
        self.assertEqual(self.get('/api/customers', search='_')['total'], 0)

    def test_no_write_methods_or_security_fields(self):
        for resource in ('invoices',):
            for suffix in ('', '/1'):
                for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                    self.assertEqual(self.client.request(method, '/api/' + resource + suffix).status_code, 405)
        spec = self.get('/openapi.json')
        for path, methods in spec['paths'].items():
            if path.startswith(('/api/invoices','/api/my/invoices')):
                self.assertEqual(set(methods), {'get'})
        self.assertEqual(set(spec['paths']['/api/customers']), {'get', 'post'})
        self.assertEqual(set(spec['paths']['/api/customers/{customer_id}']), {'get', 'patch'})
        self.assertEqual(set(spec['paths']['/api/customers/{customer_id}/history']), {'get'})
        self.assertEqual(self.client.delete('/api/customers/1').status_code, 405)
        self.assertEqual(set(spec['paths']['/api/products']), {'get', 'post'})
        self.assertEqual(set(spec['paths']['/api/products/{product_id}']), {'get', 'patch'})
        self.assertEqual(set(spec['paths']['/api/products/{product_id}/status']), {'patch'})
        self.assertEqual(self.client.delete('/api/products/1').status_code, 405)
        self.assertEqual(set(spec['paths']['/api/my/orders']), {'get', 'post'})
        self.assertEqual(set(spec['paths']['/api/my/orders/{order_id}']), {'get'})
        self.assertEqual(set(spec['paths']['/api/staff/orders/{order_id}/status']), {'patch'})
        self.assertNotIn('password_hash', json.dumps(spec))

    def test_cors_disabled_and_security_headers(self):
        for origin in ('https://untrusted.example', 'http://localhost:5173'):
            r = self.client.get('/api/products', headers={'Origin': origin})
            self.assertNotIn('access-control-allow-origin', r.headers)
            self.assertEqual(r.headers['cache-control'], 'no-store')
            self.assertEqual(r.headers['x-content-type-options'], 'nosniff')
            r = self.client.options('/api/products', headers={'Origin': origin, 'Access-Control-Request-Method': 'GET'})
            self.assertNotIn('access-control-allow-origin', r.headers)

    def test_local_only_and_untrusted_headers(self):
        with TestClient(app, base_url='http://127.0.0.1', client=('192.0.2.10', 1234)) as remote:
            r = remote.get('/api/products', headers={'X-Forwarded-For': '127.0.0.1', 'X-Role': 'super_admin'})
            self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get('/api/products', headers={'Host': 'untrusted.example'}).status_code, 400)

    def test_database_read_only_and_error_sanitization(self):
        dependency = read_only_connection()
        db = next(dependency)
        try:
            self.assertEqual(db.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'], 'on')
        finally:
            dependency.close()
        def unavailable():
            raise psycopg.OperationalError('SENSITIVE_CONNECTION_MARKER')
            yield
        app.dependency_overrides[get_connection] = unavailable
        try:
            with self.assertLogs('backend.main', level='WARNING') as logs:
                r = self.client.get('/api/products')
            self.assertEqual(r.status_code, 503)
            self.assertNotIn('SENSITIVE_CONNECTION_MARKER', r.text + str(logs.output))
            self.assertNotIn('Traceback', r.text)
        finally:
            app.dependency_overrides.clear()

    def test_production_startup_refused(self):
        with patch.dict(os.environ, {'APP_ENV': 'production'}):
            with self.assertRaises(RuntimeError):
                with TestClient(app, client=('127.0.0.1', 50000)):
                    pass

    def test_unexpected_failure_is_sanitized(self):
        def broken_configuration():
            raise RuntimeError('SENSITIVE_CONFIGURATION_MARKER')
            yield
        app.dependency_overrides[get_connection] = broken_configuration
        try:
            with self.assertLogs('backend.main', level='ERROR') as logs:
                response = self.client.get('/api/products')
            self.assertEqual(response.status_code, 500)
            self.assertNotIn('SENSITIVE_CONFIGURATION_MARKER', response.text + str(logs.output))
            self.assertNotIn('Traceback', response.text)
        finally:
            app.dependency_overrides.clear()

    def test_launcher_configuration_is_loopback_only(self):
        # Check the actual __main__ configuration without starting another server.
        # OS socket inventories may not expose the tool environment's networking.
        with patch('uvicorn.run') as run, warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            runpy.run_module('backend.main', run_name='__main__')
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs['host'], '127.0.0.1')
        self.assertEqual(run.call_args.kwargs['port'], 8000)
        self.assertIs(run.call_args.kwargs['proxy_headers'], False)
        self.assertIs(run.call_args.kwargs['access_log'], False)

    def test_launcher_binds_only_loopback(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        # Exercise the actual launcher on a free port. The default port is
        # asserted separately by test_launcher_configuration_is_loopback_only.
        launch = f'''import runpy
import uvicorn

run = uvicorn.run
def run_on_test_port(*args, **kwargs):
    kwargs['port'] = {port}
    return run(*args, **kwargs)

uvicorn.run = run_on_test_port
runpy.run_module('backend.main', run_name='__main__')
'''
        url = f'http://127.0.0.1:{port}/openapi.json'
        env = dict(os.environ, APP_ENV='test', DB_ENV='local')
        proc = subprocess.Popen([sys.executable, '-B', '-c', launch], cwd=ROOT, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    self.fail('Local launcher exited before becoming ready.')
                try:
                    with urlopen(url, timeout=1) as response:
                        self.assertEqual(response.status, 200)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                self.fail('Local launcher did not start.')
            with urlopen(url, timeout=2) as response:
                self.assertEqual(json.load(response)['info']['title'], 'Retail Management System')

        finally:
            # Terminate the exact subprocess started above first. taskkill /T
            # can return before its parent handle is reaped on Windows CI.
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)

    def test_launcher_uses_ephemeral_port_for_isolated_subprocess(self):
        env = dict(os.environ, APP_ENV='test', DB_ENV='local', RETAIL_EPHEMERAL_TEST_PORT='1')
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            log = Path(tmp) / 'launcher.log'
            with log.open('wb') as stream:
                proc = subprocess.Popen([sys.executable, '-B', '-m', 'backend.main'], cwd=ROOT, env=env,
                    stdout=stream, stderr=stream,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                try:
                    for _ in range(100):
                        match = re.search(r'Uvicorn running on http://127\.0\.0\.1:(\d+)', log.read_text())
                        if match:
                            break
                        self.assertIsNone(proc.poll(), 'Local launcher exited before becoming ready.')
                        time.sleep(.1)
                    else:
                        self.fail('Loopback launcher did not start.')
                    for _ in range(20):
                        try:
                            with urlopen(f'http://127.0.0.1:{match[1]}/openapi.json', timeout=5) as response:
                                self.assertEqual(json.load(response)['info']['title'], 'Retail Management System')
                            break
                        except (OSError, TimeoutError):
                            if proc.poll() is not None:
                                self.fail('Loopback launcher exited before serving OpenAPI.')
                            time.sleep(.1)
                    else:
                        self.fail('Loopback launcher did not serve OpenAPI.')
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
