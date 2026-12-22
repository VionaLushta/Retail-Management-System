"""Product lifecycle and role boundaries using a writable in-memory catalog."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
import sqlite3
from threading import RLock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation

from . import auth, orders
from .database import get_connection
from .main import app
from .test_fixtures import FixtureDB


class DuplicateCode(UniqueViolation):
    @property
    def diag(self):
        return SimpleNamespace(constraint_name='products_stock_code_key')


class ProductManagementTests(TestCase):
    def setUp(self):
        self.db = FixtureDB(writable_catalog=True)
        self.addCleanup(self.db.close)
        self.user = {'user_id': 17, 'role': 'super_admin'}
        self.payload = {'stock_code': 'TEST-PRODUCT', 'description': 'Synthetic product',
                        'current_price': '12.50'}
        self.enterContext(patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: self.user, get_connection: lambda: self.db,
        }))
        lock = RLock()

        @contextmanager
        def writer():
            try:
                with lock, self.db.connection:
                    yield self.db
            except sqlite3.IntegrityError as exc:
                if str(exc) != 'UNIQUE constraint failed: products.stock_code':
                    raise
                raise DuplicateCode() from exc

        self.enterContext(patch('backend.routes.account_connection', writer))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1',
                                                  client=('127.0.0.1', 50000)))

    def test_mutation_projection_does_not_require_whole_row_select(self):
        from .routes import PRODUCT_MUTATION_FIELDS, product_mutation_columns
        db = Mock()
        db.execute.return_value.fetchall.return_value = [
            {'attname': name} for name in PRODUCT_MUTATION_FIELDS]
        projection = product_mutation_columns(db)
        self.assertNotIn('to_jsonb(products)', projection)
        self.assertNotIn('created_at', projection)
        self.assertNotIn('stock_updated_at', projection)
        self.assertIn("'stock_quantity', stock_quantity", projection)
        self.assertIn("'catalog_metadata', catalog_metadata", projection)
        db.execute.return_value.fetchall.return_value = [{'attname': 'stock_quantity'}]
        self.assertIn("'catalog_metadata', NULL", product_mutation_columns(db))

    def test_create_detail_edit_duplicate_and_revision(self):
        response = self.client.post('/api/products', json=self.payload)
        self.assertEqual(response.status_code, 201)
        created = response.json()
        path = f"/api/products/{created['product_id']}"
        self.assertFalse(created['is_active'])
        self.assertEqual(created['catalog_revision'], '0')
        self.assertEqual(self.client.get(path).json(), created)
        self.assertEqual(self.client.post('/api/products', json=self.payload).status_code, 409)
        self.assertEqual(self.client.patch(path, json={**self.payload, 'stock_code': 'HEART',
                                                       'expected_revision': '0'}).status_code, 409)
        edited = self.client.patch(path, json={**self.payload, 'current_price': '15.00', 'expected_revision': '0'})
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(Decimal(edited.json()['current_price']), Decimal('15.00'))
        self.assertEqual(edited.json()['catalog_revision'], '1')
        self.assertEqual(self.client.patch(path, json={**self.payload, 'expected_revision': '0'}).status_code, 412)
        self.assertEqual(self.client.get(path).json(), edited.json())
        self.assertEqual(self.client.delete(path).status_code, 405)

    def test_invalid_payloads_and_role_enforcement(self):
        for invalid in ({'current_price': '-0.01'}, {'current_price': '1.001'},
                        {'current_price': '10000000000.00'}, {'current_price': 'NaN'},
                        {'description': '  '}, {'stock_code': 'BAD CODE'}, {'stock_quantity': 99}):
            self.assertEqual(self.client.post('/api/products', json={**self.payload, **invalid}).status_code, 422)
        self.assertEqual(self.client.patch('/api/products/3/status',
            json={'is_active': 0, 'expected_revision': '0'}).status_code, 422)
        for role, read_status in (('supervisor', 200), ('customer', 403), ('payment_admin', 403)):
            self.user['role'] = role
            self.assertEqual(self.client.get('/api/products/3').status_code, read_status)
            self.assertEqual(self.client.post('/api/products', json=self.payload).status_code, 403)
            self.assertEqual(self.client.patch('/api/products/3',
                json={**self.payload, 'expected_revision': '0'}).status_code, 403)
            self.assertEqual(self.client.patch('/api/products/3/status',
                json={'is_active': False, 'expected_revision': '0'}).status_code, 403)

    def test_status_checkout_inventory_and_historical_invoice(self):
        before = self.client.get('/api/invoices/1').json()
        status_path = '/api/products/3/status'
        self.assertEqual(self.client.patch(status_path,
            json={'is_active': False, 'expected_revision': '0'}).status_code, 200)
        for prefix in ('/api/public/products', '/api/catalog/products'):
            self.assertEqual(self.client.get(prefix + '/3').status_code, 404)
            self.assertEqual(self.client.get(prefix, params={'search': 'HEART', 'available_only': 'false'}).json()['total'], 0)
        payload = orders.CheckoutRequest(request_id='cd00fae5-7b15-47c6-aeae-f3670f775e75',
            address='Test street', city='Test city', postal_code='10000', country='Test',
            phone='+383 44 123456', payment_method='cash',
            items=[{'product_id': 3, 'quantity': 1, 'unit_price': '9.00'}])

        def lookup(query, params):
            self.assertIn('FROM public.products', query)
            return self.db.execute(query, params)

        db = Mock()
        db.execute.side_effect = lookup
        with patch.object(orders, 'find_order', return_value=None), self.assertRaises(HTTPException) as error:
            orders.save_order(db, 17, payload)
        self.assertEqual(error.exception.status_code, 409)
        db.execute.assert_called_once()
        self.assertEqual(self.client.patch('/api/products/3', json={**self.payload, 'stock_code': 'HEART',
            'expected_revision': '1'}).status_code, 200)
        self.assertEqual(self.client.patch(status_path,
            json={'is_active': True, 'expected_revision': '2'}).status_code, 200)
        current = self.client.get('/api/public/products/3').json()
        self.assertEqual(current['stock_quantity'], 6)
        self.assertEqual(Decimal(current['current_price']), Decimal('12.50'))
        after = self.client.get('/api/invoices/1').json()
        self.assertEqual(after['items'][0]['unit_price'], before['items'][0]['unit_price'])
        self.assertEqual(after['total'], before['total'])

    def test_simultaneous_edits_accept_only_one_expected_revision(self):
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50001)) as other, \
                ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(client.patch, '/api/products/3',
                json={**self.payload, 'stock_code': 'HEART', 'description': name, 'expected_revision': '0'})
                for client, name in ((self.client, 'Edit A'), (other, 'Edit B'))]
            responses = [future.result() for future in requests]
        self.assertEqual(sorted(response.status_code for response in responses), [200, 412])
        saved = next(response.json() for response in responses if response.status_code == 200)
        self.assertEqual(self.client.get('/api/products/3').json(), saved)
