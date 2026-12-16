"""Inventory API coverage with disposable, in-memory read and write fixtures."""
import csv
import io
import os
from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import auth, neon_runtime, routes
from .database import get_connection
from .main import app
from .test_fixtures import FixtureDB, Rows


class InventoryTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'APP_ENV': 'test', 'DB_ENV': 'local'}))
        self.enterContext(patch.object(neon_runtime, '_required', False))
        self.db = FixtureDB(inventory=True)
        self.addCleanup(self.db.close)
        self.enterContext(patch.dict(app.dependency_overrides, {get_connection: lambda: self.db}))
        self.user = dict(user_id=17, first_name='Synthetic', last_name='Admin',
                         email='admin@example.invalid', role='super_admin', is_active=True)
        self.enterContext(patch.object(auth, 'user_by_id', side_effect=lambda uid: dict(self.user)))
        self.enterContext(patch.object(routes, 'account_connection', self.transaction))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)))
        self.client.cookies.set(auth.COOKIE, auth.create_session(self.user['user_id']))

    @contextmanager
    def transaction(self):
        class Writer:
            def execute(writer, query, params=()):
                if query.lstrip().startswith('SELECT'):
                    return self.db.execute(query, params)
                cursor = self.db.connection.execute(query.replace('public.', '').replace('%s', '?'), params)
                return Rows([dict(row) for row in cursor.fetchall()])

        self.db.connection.execute('PRAGMA query_only=OFF')
        try:
            with self.db.connection:
                yield Writer()
        finally:
            self.db.connection.execute('PRAGMA query_only=ON')

    def test_summary_status_boundaries_sort_search_and_pagination(self):
        rows = self.client.get('/api/inventory', params={
            'search': 'fixture', 'sort': 'stock_quantity', 'direction': 'desc', 'page_size': 2,
        }).json()
        self.assertEqual(rows['summary'], {'total': 160, 'in_stock': 1, 'low_stock': 2, 'out_of_stock': 1,
                                           'pending_restock': 0, 'reserved_units': 0})
        self.assertEqual([row['stock_quantity'] for row in rows['items']], [6, 5])
        self.assertEqual(rows['total'], 157)
        low = self.client.get('/api/inventory?stock_status=low_stock&page_size=1&page=2').json()
        self.assertEqual(low['total'], 2)
        self.assertEqual(low['items'][0]['stock_quantity'], 5)
        zero = self.client.get('/api/inventory?search=heart').json()['items'][0]
        self.assertEqual((zero['stock_quantity'], zero['stock_status']), (0, 'out_of_stock'))
        self.assertEqual(self.client.get('/api/inventory?stock_status=unknown').status_code, 422)

    def test_operational_filters_overlap_and_summary_counts_units(self):
        with self.transaction() as db:
            db.execute("""UPDATE products SET inventory_manual_reserved=2,
                          inventory_order_reserved=3, inventory_incoming=4,
                          inventory_expected_date='2027-01-01', inventory_discontinued=1
                          WHERE product_id=6""")
        for status in ('reserved', 'pending_restock', 'discontinued'):
            with self.subTest(status=status):
                response = self.client.get('/api/inventory', params={'operational_status': status})
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual([item['product_id'] for item in data['items']], [6])
                self.assertEqual(data['summary']['reserved_units'], 5)
                self.assertEqual(data['summary']['pending_restock'], 1)

    def test_inventory_browser_query_contract_and_filtered_summary(self):
        path = '/api/inventory'
        response = self.client.get(path, params={'page': 1, 'page_size': 25})
        self.assertEqual(response.status_code, 200)
        summary = response.json()['summary']
        self.assertEqual(len(response.json()['items']), 25)
        for filters in ({'stock_status': status} for status in ('in_stock', 'low_stock', 'out_of_stock')):
            for sort, direction in (('description', 'asc'), ('stock_quantity', 'asc'), ('stock_quantity', 'desc')):
                response = self.client.get(path, params={'page': 1, 'page_size': 10, 'sort': sort,
                                                        'direction': direction, **filters})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['summary'], summary)
        for path, message in (
            ('/api/inventory?sort=', 'Invalid request parameters or body.'),
            ('/api/inventory?page=1&page=2', 'Unexpected or repeated query parameters.'),
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()['error']['message'], message)

    def test_csv_uses_all_matching_rows_and_neutralizes_spreadsheet_formulas(self):
        response = self.client.get('/api/inventory/export?stock_status=low_stock&sort=stock_quantity&direction=desc')
        self.assertTrue(response.headers['content-type'].startswith('text/csv'))
        rows = list(csv.DictReader(io.StringIO(response.text)))
        self.assertEqual([row['SKU'] for row in rows], ['SKU5', 'SKU4'])
        self.assertEqual(routes.csv_cell('  =SUM(A1)'), "'  =SUM(A1)")
        self.assertEqual(self.client.get('/api/inventory/export?page=1').status_code, 422)

    def test_inventory_suggestions_search_all_products_and_selection_is_exact(self):
        suggestions = self.client.get('/api/inventory?search=sKu15&page_size=6').json()
        self.assertIn('SKU150', [row['stock_code'] for row in suggestions['items']] +
                      [row['stock_code'] for row in self.client.get('/api/inventory?search=sKu15&page_size=6&page=2').json()['items']])
        selected = self.client.get('/api/inventory?product_id=150&page_size=25').json()
        self.assertEqual([row['product_id'] for row in selected['items']], [150])
        self.assertEqual(selected['summary']['total'], 160)
        export = self.client.get('/api/inventory/export?product_id=150')
        self.assertEqual([row['SKU'] for row in csv.DictReader(io.StringIO(export.text))], ['SKU150'])

    def test_role_origin_and_quantity_validation(self):
        path = '/api/inventory/3'
        payload = {'expected_quantity': 0, 'stock_quantity': 6}
        self.user['role'] = 'supervisor'
        for endpoint in ('', '/export', '/3/history'):
            self.assertEqual(self.client.get('/api/inventory' + endpoint).status_code, 403)
        self.assertEqual(self.client.patch(path, json=payload).status_code, 403)
        self.assertEqual(self.client.patch('/api/inventory/bulk', json={'items': []}).status_code, 403)
        self.user['role'] = 'super_admin'
        self.assertEqual(self.client.patch(path, json=payload, headers={'Origin': 'https://example.com'}).status_code, 403)
        for invalid in (-1, 1.5, '5', 1_000_000_001):
            self.assertEqual(self.client.patch(path, json=payload | {'stock_quantity': invalid}).status_code, 422)

    def test_single_adjustment_updates_history_summary_and_store_availability(self):
        catalog = '/api/public/products?available_only=true&search=heart'
        self.assertEqual(self.client.get(catalog).json()['total'], 0)
        payload = {'expected_quantity': 0, 'stock_quantity': 6, 'reason': '  Restock  '}
        self.assertEqual(self.client.patch('/api/inventory/3', json=payload).status_code, 200)
        self.assertEqual(self.client.patch('/api/inventory/3', json=payload).status_code, 409)
        self.assertEqual(self.client.get(catalog).json()['total'], 1)
        inventory = self.client.get('/api/inventory?search=heart').json()
        self.assertEqual(inventory['summary']['in_stock'], 2)
        self.assertIsNotNone(inventory['items'][0]['stock_updated_at'])
        history = self.client.get('/api/inventory/3/history?page=1').json()
        self.assertEqual(history['total'], 1)
        entry = history['items'][0]
        self.assertEqual((entry['previous_quantity'], entry['new_quantity'], entry['quantity_difference']), (0, 6, 6))
        self.assertEqual((entry['stock_code'], entry['administrator'], entry['reason']),
                         ('HEART', 'admin@example.invalid', 'Restock'))

    def test_bulk_conflict_rolls_back_stock_and_history_then_valid_batch_commits(self):
        path = '/api/inventory/bulk'
        first = {'product_id': 3, 'expected_quantity': 0, 'stock_quantity': 7}
        second = {'product_id': 4, 'expected_quantity': 9, 'stock_quantity': 7}
        self.assertEqual(self.client.patch(path, json={'items': [first, first]}).status_code, 422)
        self.assertEqual(self.client.patch(path, json={'items': [second, first]}).status_code, 409)
        self.assertEqual(self.client.get('/api/public/products/3').json()['stock_quantity'], 0)
        self.assertEqual(self.client.get('/api/inventory/3/history').json()['total'], 0)
        self.assertEqual(self.client.patch(path, json={'items': [first, second | {'expected_quantity': 1}]}).json(),
                         {'updated': 2})
        for product_id in (3, 4):
            self.assertEqual(self.client.get(f'/api/public/products/{product_id}').json()['stock_quantity'], 7)
            self.assertEqual(self.client.get(f'/api/inventory/{product_id}/history').json()['total'], 1)
