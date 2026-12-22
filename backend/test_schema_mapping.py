"""Read-only regression checks against the configured PostgreSQL schema."""
from contextlib import contextmanager
from decimal import Decimal
import unittest

from fastapi.testclient import TestClient

from .auth import get_current_user
from .database import read_only_connection
from .main import app
from .routes import invoice
from .schemas import Customer


class SchemaMappingTests(unittest.TestCase):
    def setUp(self):
        # Only identity is a test double. Database dependencies stay unchanged.
        app.dependency_overrides[get_current_user] = lambda: dict(
            user_id=999999, role='super_admin', is_active=True)
        self.client = TestClient(app, base_url='http://127.0.0.1',
                                 client=('127.0.0.1', 50000))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        app.dependency_overrides.clear()

    def test_product_list_detail_search_and_price(self):
        with contextmanager(read_only_connection)() as db:
            row = db.execute("""SELECT product_id,stock_code,unit_price,
                to_jsonb(products)->>'catalog_revision' AS catalog_revision
                FROM public.products
                WHERE to_jsonb(products)->>'promotion_kind' IS NULL
                  AND to_jsonb(products)->'catalog_metadata'->>'scheduled_price' IS NULL
                ORDER BY product_id LIMIT 1""").fetchone()
        self.assertIsNotNone(row, 'An existing product is required; no fixtures are inserted.')
        response = self.client.get('/api/products', params={'search': row['stock_code'], 'page_size': 100})
        self.assertEqual(response.status_code, 200)
        product = next(p for p in response.json()['items'] if p['product_id'] == row['product_id'])
        self.assertEqual(Decimal(product['current_price']), row['unit_price'])
        self.assertNotIn('unit_price', product)
        detail = self.client.get('/api/products/' + str(row['product_id']))
        self.assertEqual(detail.status_code, 200)
        expected_detail = dict(product)
        if row['catalog_revision'] is not None:
            expected_detail['catalog_revision'] = row['catalog_revision']
        self.assertEqual(detail.json(), expected_detail)

    def test_customer_list_detail_search_and_source_id(self):
        with contextmanager(read_only_connection)() as db:
            row = db.execute('SELECT customer_id,source_customer_id FROM public.customers WHERE source_customer_id IS NOT NULL ORDER BY customer_id LIMIT 1').fetchone()
        self.assertIsNotNone(row, 'An existing customer is required; no fixtures are inserted.')
        response = self.client.get('/api/customers', params={'search': row['source_customer_id'], 'page_size': 100})
        self.assertEqual(response.status_code, 200)
        customer = next(c for c in response.json()['items'] if c['customer_id'] == row['customer_id'])
        self.assertEqual(customer['original_customer_id'], row['source_customer_id'])
        self.assertNotIn('source_customer_id', customer)
        detail = self.client.get('/api/customers/' + str(row['customer_id']))
        self.assertEqual(detail.status_code, 200)
        record = detail.json()
        self.assertEqual({key: record[key] for key in customer}, customer)
        self.assertNotIn('user_id', record)
        history = self.client.get(f"/api/customers/{row['customer_id']}/history")
        self.assertEqual(history.status_code, 200)
        self.assertIn('recorded_order_value', history.json())

    def test_customer_source_id_preserves_text_and_null(self):
        for value in ('00123', 'EXT-A7', None):
            model = Customer(customer_id=1, original_customer_id=value,
                first_name=None, last_name=None, email=None, phone=None, country=None)
            self.assertEqual(model.model_dump(mode='json')['original_customer_id'], value)

    def test_synthetic_invoice_preserves_catalog_independent_prices_and_role_boundaries(self):
        number = 'CODEX-E2E-CATALOG-INVOICE-001'
        with contextmanager(read_only_connection)() as db:
            fixture = db.execute('SELECT invoice_id, customer_id FROM public.invoices WHERE invoice_no=%s',
                                 (number,)).fetchone()
        if fixture is None:
            self.skipTest('Requires the isolated synthetic invoice fixture.')
        self.assertIsNone(fixture['customer_id'])
        role = {'user_id': 999999, 'role': 'super_admin', 'is_active': True}
        app.dependency_overrides[get_current_user] = lambda: role
        path = f"/api/invoices/{fixture['invoice_id']}"
        for name in ('super_admin', 'supervisor', 'payment_admin'):
            with self.subTest(role=name):
                role['role'] = name
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body['invoice_no'], number)
                self.assertIsNone(body['customer'])
                self.assertEqual(Decimal(body['total']), Decimal('25.00'))
                line, = body['items']
                self.assertEqual(line['quantity'], 2)
                self.assertEqual(Decimal(line['unit_price']), Decimal('12.50'))
                self.assertEqual(Decimal(line['line_total']), Decimal('25.00'))
                self.assertEqual(Decimal(line['product']['current_price']), Decimal('15.75'))
        role['role'] = 'customer'
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get('/api/invoices').status_code, 403)
        own = self.client.get('/api/my/invoices', params={'search': number})
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()['total'], 0)

    def test_invoice_join_uses_real_columns_and_historical_price(self):
        with contextmanager(read_only_connection)() as db:
            class Probe:
                def execute(self, query, params):
                    # Compile every real invoice query, even when invoices are empty.
                    db.execute('EXPLAIN ' + query, params).fetchall()
                    if 'FROM public.invoices WHERE' in query:
                        self.rows = [dict(invoice_id=1, invoice_no='probe', invoice_date=None, customer_id=None)]
                    else:
                        self.rows = [dict(invoice_item_id=1, quantity=2, unit_price=Decimal('3.00'),
                            product_id=1, stock_code='probe', description=None,
                            current_price=Decimal('9.00'), is_active=False)]
                    return self
                def fetchone(self): return self.rows[0]
                def fetchall(self): return self.rows
            result = invoice(1, Probe(), user={'role': 'super_admin'})
        self.assertEqual(result['total'], Decimal('6.00'))
        self.assertEqual(result['items'][0]['product']['current_price'], Decimal('9.00'))


if __name__ == '__main__':
    unittest.main()
