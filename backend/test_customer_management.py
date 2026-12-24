from contextlib import contextmanager
from decimal import Decimal
import sqlite3
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation

from . import auth
from .database import get_connection
from .main import app
from .test_fixtures import FixtureDB


class DuplicateSourceId(UniqueViolation):
    @property
    def diag(self):
        return SimpleNamespace(constraint_name='customers_source_customer_id_key')


class CustomerManagementTests(TestCase):
    def setUp(self):
        self.db = FixtureDB(writable_customers=True)
        self.addCleanup(self.db.close)
        self.user = {'user_id': 17, 'role': 'super_admin'}
        self.enterContext(patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: self.user, get_connection: lambda: self.db,
        }))

        @contextmanager
        def writer():
            try:
                with self.db.connection:
                    yield self.db
            except sqlite3.IntegrityError as exc:
                if str(exc) != 'UNIQUE constraint failed: customers.source_customer_id':
                    raise
                raise DuplicateSourceId() from exc

        self.enterContext(patch('backend.routes.account_connection', writer))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1',
                                                  client=('127.0.0.1', 50000)))

    def test_create_edit_duplicate_and_no_implicit_link(self):
        values = {'first_name': 'Synthetic', 'last_name': 'Customer', 'email': 'same@example.test'}
        payload = dict(values, original_customer_id='TEST-004')
        response = self.client.post('/api/customers', json=payload)
        self.assertEqual(response.status_code, 201)
        row = response.json()
        self.assertFalse(row['has_account'])
        self.assertEqual(row['customer_revision'], '0')
        self.assertEqual(self.client.post('/api/customers', json=payload).status_code, 409)
        self.assertEqual(self.client.post('/api/customers', json=dict(payload, original_customer_id='TEST-005')).status_code, 201)
        self.assertEqual(self.client.get('/api/customers', params={'search':'same@example.test'}).json()['total'], 2)
        path = f"/api/customers/{row['customer_id']}"
        contact = dict(values, phone=None, country=None, city='Test city', address=None)
        self.assertEqual(self.client.patch(path, json={'city':'Incomplete','expected_revision':'0'}).status_code, 422)
        edited = self.client.patch(path, json=dict(contact, expected_revision='0'))
        self.assertEqual(edited.status_code, 200)
        self.assertEqual(self.client.get(path).json(), edited.json())
        self.assertEqual(self.client.patch(path, json=dict(contact, expected_revision='0')).status_code, 412)
        self.assertEqual(self.client.delete(path).status_code, 405)
        self.assertEqual(self.client.get(path+'/history').json()['order_count'], 0)

    def test_invalid_fields_and_roles(self):
        for payload in ({}, {'first_name':'Only'}, {'original_customer_id':'x','email':'invalid'},
                        {'original_customer_id':'x','user_id':17}, {'original_customer_id':'x','phone':'invalid'}):
            self.assertEqual(self.client.post('/api/customers', json=payload).status_code, 422)
        for role, read_status in (('supervisor', 200), ('payment_admin', 403), ('customer', 403)):
            self.user['role'] = role
            self.assertEqual(self.client.get('/api/customers/1').status_code, read_status)
            self.assertEqual(self.client.get('/api/customers/1/history').status_code, read_status)
            self.assertEqual(self.client.post('/api/customers', json={'original_customer_id':'new'}).status_code, 403)
            self.assertEqual(self.client.patch('/api/customers/1', json={'expected_revision':'0'}).status_code, 403)
        self.assertEqual(self.client.get('/api/my/customer').json()['customer_id'], 2)
        self.assertEqual(self.client.get('/api/my/customer?customer_id=1').status_code, 422)
        self.user['user_id'] = 99
        self.assertIsNone(self.client.get('/api/my/customer').json())

    def test_linked_history_independent_pagination_and_legacy_invoices(self):
        path = '/api/customers/2/history'
        page = self.client.get(path, params={'order_page':2,'page_size':1})
        self.assertEqual(page.status_code, 200)
        data = page.json()
        self.assertEqual(data['order_count'], 2)
        self.assertEqual(Decimal(data['recorded_order_value']), Decimal('19.75'))
        self.assertEqual(data['last_order_at'], '2026-11-02T12:00:00')
        self.assertEqual(data['orders']['items'][0]['order_id'], '8')
        self.assertEqual(data['orders']['items'][0]['status'], 'delivered')
        self.assertEqual(data['orders']['items'][0]['payment_method'], 'cash')
        self.assertEqual(data['orders']['items'][0]['items'][0]['product_id'], 3)
        self.assertEqual(data['invoices']['items'][0]['invoice_id'], 4)
        self.assertEqual(self.client.get(path+'?order_page=1&order_page=2').status_code, 422)
        legacy = self.client.get('/api/customers/1/history').json()
        self.assertEqual(legacy['order_count'], 0)
        self.assertIsNone(legacy['last_order_at'])
        self.assertEqual(legacy['invoices']['total'], 2)
        self.assertEqual(Decimal(legacy['invoices']['items'][0]['total']), Decimal('-27.50'))
        self.assertEqual(self.client.get('/api/customers/9999/history').status_code, 404)
