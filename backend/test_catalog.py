"""Catalog authorization/projection checks with SELECT-only in-memory fixtures."""
import os
import unittest
from unittest.mock import patch
import psycopg
from fastapi.testclient import TestClient
from . import auth, neon_runtime
from .main import app
from .database import get_connection
from .test_fixtures import FixtureDB

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'APP_ENV':'test','DB_ENV':'local'}))
        self.enterContext(patch.object(neon_runtime,'_required',False))
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('No live DB')))
        self.db=FixtureDB()
        self.addCleanup(self.db.close)
        self.baseline=self.db.snapshot()
        app.dependency_overrides[get_connection]=lambda:self.db
        self.addCleanup(app.dependency_overrides.clear)
        self.user=dict(user_id=17,first_name='Synthetic',last_name='Customer',email='test@example.invalid',role='customer',is_active=True)
        self.enterContext(patch.object(auth,'user_by_id',side_effect=lambda uid:dict(self.user)))
        self.client=self.enterContext(TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)))
        self.client.cookies.set(auth.COOKIE,auth.create_session(self.user['user_id']))

    def tearDown(self):
        self.assertEqual(self.db.snapshot(),self.baseline,'Catalog must not change fixture DB')

    def test_customer_catalog_pagination_search_and_projection(self):
        response=self.client.get('/api/catalog/products',params={'search':'HEART','page_size':1})
        self.assertEqual(response.status_code,200)
        data=response.json()
        self.assertGreater(data['total'],0)
        self.assertEqual(set(data['items'][0]),{'product_id','stock_code','description','current_price','is_active'})
        self.assertIsInstance(data['items'][0]['current_price'],str)
        self.assertEqual(self.client.get('/api/catalog/products/3').json()['current_price'],'9')

    def test_staff_and_payment_role_boundaries(self):
        for role,expected in [('super_admin',200),('supervisor',200),('payment_admin',403)]:
            self.user['role']=role
            for suffix in ('','/3'):
                self.assertEqual(self.client.get('/api/catalog/products'+suffix).status_code,expected)

    def test_customer_still_cannot_access_staff_records(self):
        for path in ['/api/products','/api/customers','/api/invoices','/api/products/3','/api/customers/1','/api/invoices/1']:
            self.assertEqual(self.client.get(path,headers={'X-Role':'super_admin'}).status_code,403)

    def test_no_authentication_bypass_or_inactive_access(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get('/api/catalog/products').status_code,401)
        self.client.cookies.set(auth.COOKIE,auth.create_session(self.user['user_id']))
        self.user['is_active']=False
        self.assertEqual(self.client.get('/api/catalog/products/3').status_code,401)

    def test_guest_catalog_exposes_only_public_product_fields(self):
        self.client.cookies.clear()
        page = self.client.get('/api/public/products', params={'page_size': 1})
        self.assertEqual(page.status_code, 200)
        detail = self.client.get('/api/public/products/3')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(set(detail.json()), {'product_id', 'stock_code', 'description', 'current_price', 'is_active'})
        self.assertEqual(self.client.get('/api/my/orders').status_code, 401)

    def test_catalog_has_no_write_operations(self):
        for method in ('post','put','patch','delete'):
            self.assertEqual(getattr(self.client,method)('/api/catalog/products/3').status_code,405)

    def test_invalid_queries_and_missing_products(self):
        for params in ({'page':0},{'page_size':101},{'search':'x'*201},{'country':'UK'}):
            self.assertEqual(self.client.get('/api/catalog/products',params=params).status_code,422)
        self.assertEqual(self.client.get('/api/catalog/products/9999999').status_code,404)
        self.assertEqual(self.client.get('/api/catalog/products/0').status_code,422)

    def test_literal_search_does_not_become_sql_wildcard(self):
        self.assertEqual(self.client.get('/api/catalog/products',params={'search':"%' OR 1=1 --"}).json()['items'],[])

    def test_admin_filters_and_sorts_the_dataset_before_pagination(self):
        self.user['role'] = 'supervisor'
        query = dict(status='inactive', sort='current_price', direction='desc', page_size=1)
        first = self.client.get('/api/products', params=query).json()
        second = self.client.get('/api/products', params={**query, 'page':2}).json()
        self.assertEqual(first['total'], 2)
        self.assertEqual([first['items'][0]['product_id'], second['items'][0]['product_id']], [2, 1])
        invoices = self.client.get('/api/invoices', params={'sort':'total','direction':'desc','page_size':1})
        self.assertEqual(invoices.status_code, 200)
        self.assertEqual(invoices.json()['items'][0]['invoice_id'], 4)
        self.assertEqual(self.client.get('/api/products', params={'sort':'password_hash'}).status_code, 422)

if __name__=='__main__':unittest.main()
