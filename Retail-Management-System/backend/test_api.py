"""Controlled integration/security checks. SELECT only; no data fixtures inserted."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql

from .database import get_connection, read_only_connection
from .auth import get_current_user
from .main import app

EXPECTED = dict(users=0, customers=4369, products=4070, invoices=25851,
                invoice_items=538438, payments=0, payment_documents=0)
ROOT = Path(__file__).resolve().parents[1]


def integrity_snapshot():
    # The integrity audit intentionally needs importer/operator SELECT access
    # to all seven tables and sequence state, unlike the normal runtime API.
    # Capture this diagnostic connection before restoring the API environment.
    with patch.dict(os.environ):
        os.environ.pop('API_PGUSER', None)
        os.environ.pop('API_PGPASSWORD', None)
        dependency = read_only_connection(verify_privileges=False)
        db = next(dependency)
    try:
        result = {'tables': {}, 'protected_files': {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*(ROOT/'database').glob('*.py'), ROOT/'database/PENDING_DATA_ISSUES.md']}}
        for table, count in EXPECTED.items():
            query = sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(table))
            h, n = hashlib.sha256(), 0
            # Explicit value-type tags distinguish NULL, text, decimals and
            # timestamps; column order and primary-key row order are fixed.
            with db.cursor(name='integrity_' + table) as cursor:
                cursor.execute(query)
                for row in cursor:
                    h.update(json.dumps([(k, type(v).__name__, v) for k, v in row.items()],
                                        default=str, separators=(',', ':')).encode())
                    h.update(b'\n')
                    n += 1
            if n != count:
                raise AssertionError('Unexpected table count: ' + table)
            result['tables'][table] = dict(rows=n, sha256=h.hexdigest())
        result['columns'] = db.execute('''SELECT table_name,column_name,data_type,is_nullable,column_default,is_identity,
            numeric_precision,numeric_scale FROM information_schema.columns WHERE table_schema='public'
            ORDER BY table_name,ordinal_position''').fetchall()
        result['constraints'] = db.execute('''SELECT t.relname,k.conname,pg_get_constraintdef(k.oid),k.convalidated
            FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
            WHERE n.nspname='public' ORDER BY 1,2''').fetchall()
        result['inventory'] = db.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
        result['indexes'] = db.execute("SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY indexname").fetchall()
        result['sequences'] = {}
        for row in db.execute("SELECT sequencename FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename"):
            name = row['sequencename']
            result['sequences'][name] = db.execute(sql.SQL('SELECT last_value,is_called FROM public.{}').format(sql.Identifier(name))).fetchone()
        return result
    finally:
        dependency.close()


class APITests(unittest.TestCase):
    before = after = None

    @classmethod
    def setUpClass(cls):
        cls.before = integrity_snapshot()
        cls.client = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.after = integrity_snapshot()
        if cls.before != cls.after:
            raise AssertionError('Database contents/schema/sequences changed during tests.')

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def setUp(self):
        # Explicit test doubles only: no mocked identity is installed by the
        # application/launcher, and no test users are written to PostgreSQL.
        app.dependency_overrides[get_current_user] = lambda: dict(
            user_id=999999,first_name='Test',last_name='Fixture',email='fixture@example.test',role='super_admin',is_active=True)
        app.dependency_overrides[get_connection] = lambda: None
        def diagnostic_read():
            yield from read_only_connection(verify_privileges=False)
        app.dependency_overrides[get_connection] = diagnostic_read

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_products_pagination_and_total(self):
        a = self.get('/api/products', page_size=3)
        b = self.get('/api/products', page=2, page_size=3)
        self.assertEqual(a['total'], 4070)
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
        self.assertEqual(self.get('/api/products/' + str(pads['product_id'])), pads)

    def test_customers_search_nulls_and_projection(self):
        page = self.get('/api/customers', search='17850')
        self.assertEqual(page['total'], 1)
        customer = page['items'][0]
        self.assertEqual(customer['original_customer_id'], 17850)
        self.assertIsNone(customer['first_name'])
        self.assertIsNone(customer['email'])
        self.assertIsNone(customer['phone'])
        self.assertNotIn('user_id', customer)
        self.assertNotIn('created_at', customer)
        self.assertNotIn('password_hash', customer)
        self.assertEqual(self.get('/api/customers/' + str(customer['customer_id'])), customer)
        self.assertIsNone(self.get('/api/customers', search='12431')['items'][0]['country'])

    def test_customers_pagination(self):
        a = self.get('/api/customers', page_size=2)
        b = self.get('/api/customers', page=2, page_size=2)
        self.assertEqual(a['total'], 4369)
        self.assertNotEqual(a['items'], b['items'])

    def test_invoice_listing_and_linked_customer(self):
        page = self.get('/api/invoices', search='536365')
        self.assertEqual(page['total'], 1)
        self.assertEqual(page['items'][0]['customer']['original_customer_id'], 17850)
        self.assertEqual(Decimal(page['items'][0]['total']), Decimal('139.12'))
        self.assertTrue(page['items'][0]['invoice_date'].startswith('2010-12-01T08:26:00'))
        self.assertEqual(self.get('/api/invoices')['total'], 25851)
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
        dependency = read_only_connection(verify_privileges=False)
        db = next(dependency)
        try:
            row = db.execute('''SELECT l.invoice_id,l.invoice_item_id,l.unit_price,p.current_price
                FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
                WHERE l.unit_price<>p.current_price ORDER BY l.invoice_item_id LIMIT 1''').fetchone()
        finally:
            dependency.close()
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
        self.assertLess(self.get('/api/products', search='%')['total'], 4070)
        self.assertEqual(self.get('/api/customers', search='_')['total'], 0)

    def test_no_write_methods_or_security_fields(self):
        for resource in ('products', 'customers', 'invoices'):
            for suffix in ('', '/1'):
                for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                    self.assertEqual(self.client.request(method, '/api/' + resource + suffix).status_code, 405)
        spec = self.get('/openapi.json')
        for path, methods in spec['paths'].items():
            if path.startswith(('/api/products','/api/customers','/api/invoices','/api/my/')):
                self.assertEqual(set(methods), {'get'})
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
        dependency = read_only_connection(verify_privileges=False)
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

    def test_launcher_binds_only_loopback(self):
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex(('127.0.0.1', 8000)), 0, 'Port 8000 is already in use; stop the existing local server before this test.')
        env = dict(os.environ, APP_ENV='test')
        proc = subprocess.Popen([sys.executable, '-m', 'backend.main'], cwd=ROOT, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    self.fail('Local launcher exited before becoming ready.')
                try:
                    with urlopen('http://127.0.0.1:8000/openapi.json', timeout=1) as response:
                        self.assertEqual(response.status, 200)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                self.fail('Local launcher did not start.')
            # Structured Windows output avoids localized netstat state labels
            # and venv-launcher PID differences between Windows/Python versions.
            output = subprocess.run(['powershell', '-NoProfile', '-Command',
                'Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess | ConvertTo-Json -Compress'],
                capture_output=True, text=True, check=True).stdout
            listeners = json.loads(output)
            if isinstance(listeners, dict):
                listeners = [listeners]
            self.assertEqual([(r['LocalAddress'], r['LocalPort']) for r in listeners], [('127.0.0.1', 8000)])
            for listener in listeners:
                owner = subprocess.run(['powershell', '-NoProfile', '-Command',
                    'Get-CimInstance Win32_Process -Filter "ProcessId=' + str(int(listener['OwningProcess'])) + '" | Select-Object CommandLine | ConvertTo-Json -Compress'],
                    capture_output=True, text=True, check=True).stdout
                self.assertIn('-m backend.main', json.loads(owner)['CommandLine'])
        finally:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                proc.terminate()
            proc.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
