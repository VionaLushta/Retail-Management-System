from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from . import auth, finance
from .database import get_connection
from .main import app


class FinanceTests(TestCase):
    def setUp(self):
        self.user = {'user_id': 14, 'role': 'super_admin'}
        self.db = Mock()
        self.enterContext(patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: self.user, get_connection: lambda: self.db,
        }))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1',
                                                   client=('127.0.0.1', 50111)))

    def test_report_uses_utc_inclusive_range_and_exact_aggregates(self):
        self.user['role'] = 'supervisor'
        first, last = date(2026, 1, 31), date(2026, 2, 1)
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'customer_count': 4, 'product_count': 6, 'cancellation_reporting': True}),
            Mock(fetchall=lambda: [
                {'period':first, 'order_count':1, 'order_value':Decimal('0.10'),
                 'cancelled_order_count':1, 'cancelled_order_value':Decimal('0.10')},
                {'period':last, 'order_count':2, 'order_value':Decimal('0.20'),
                 'cancelled_order_count':0, 'cancelled_order_value':Decimal('0.00')},
            ]),
            Mock(fetchall=lambda: [
                {'product_id':8, 'stock_code':'S8', 'description':'Synthetic', 'quantity':3},
            ]),
            Mock(fetchone=lambda: {'available':True}),
            Mock(fetchall=lambda: [{'period':last, 'amount':Decimal('1.20')}]),
        ]
        response = self.client.get('/api/finance/report', params={'start':first, 'end':last, 'group':'day'})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data['order_count'], data['order_value'], data['expense_total']), (3, '0.30', '1.20'))
        self.assertEqual((data['cancelled_order_count'], data['cancelled_order_value']), (1, '0.10'))
        self.assertNotIn('revenue', data)
        self.assertNotIn('profit', data)
        parameters = self.db.execute.call_args_list[1].args[1]
        self.assertEqual(parameters, ('day', datetime(2026, 1, 31, tzinfo=timezone.utc),
                                      datetime(2026, 2, 2, tzinfo=timezone.utc)))
        self.assertIn('cancelled_at IS NULL', self.db.execute.call_args_list[-1].args[0])

    def test_report_returns_zero_cancellations_for_an_empty_range(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'customer_count': 0, 'product_count': 0, 'cancellation_reporting': True}),
            Mock(fetchall=lambda: []),
            Mock(fetchall=lambda: []),
            Mock(fetchone=lambda: {'available':False}),
        ]
        response = self.client.get('/api/finance/report')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data['cancelled_order_count'], data['cancelled_order_value']), (0, '0.00'))

    def test_report_remains_readable_without_the_status_grant(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'customer_count': 1, 'product_count': 1, 'cancellation_reporting': False}),
            Mock(fetchall=lambda: [{'period':date(2026, 1, 1), 'order_count':1, 'order_value':Decimal('1.00')}]),
            Mock(fetchall=lambda: []),
            Mock(fetchone=lambda: {'available':False}),
        ]
        response = self.client.get('/api/finance/report')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data['order_value'], data['cancelled_order_count'], data['cancelled_order_value']),
                         ('1.00', None, None))
        self.assertNotIn('status', self.db.execute.call_args_list[1].args[0])

    def test_report_validates_filters_and_denies_customer(self):
        path = '/api/finance/report'
        for params in ({'group':'week'}, {'start':'2026-02-01','end':'2026-01-01'},
                       {'start':'2020-01-01','end':'2026-01-01','group':'day'}):
            self.assertEqual(self.client.get(path, params=params).status_code, 422)
        for role in ('customer', 'payment_admin'):
            self.user['role'] = role
            self.assertEqual(self.client.get(path).status_code, 403)
        self.db.execute.assert_not_called()

    def test_expense_validation_role_and_transaction_actor(self):
        path = '/api/finance/expenses'
        data = dict(category='Hosting', description='Synthetic service', amount='19.99', expense_date='2026-11-28')
        with patch.object(finance, 'account_connection') as connection:
            for body in (dict(data, amount='10.001'), dict(data, amount='-5'), dict(data, updated_by=999)):
                self.assertEqual(self.client.post(path, json=body).status_code, 422)
            for role in ('supervisor', 'customer', 'payment_admin'):
                self.user['role'] = role
                self.assertEqual(self.client.get(path).status_code, 403)
                self.assertEqual(self.client.post(path, json=data).status_code, 403)
                self.assertEqual(self.client.patch(path+'/8', json=data).status_code, 403)
                self.assertEqual(self.client.delete(path+'/8').status_code, 403)
            connection.assert_not_called()

        @contextmanager
        def transaction():
            yield self.db

        self.user['role'] = 'super_admin'
        row = dict(data, expense_id=8, cancelled_at=None)
        cancelled = dict(row, cancelled_at=datetime(2026, 11, 28, tzinfo=timezone.utc))
        actor = Mock(fetchone=lambda: {'role':'super_admin', 'is_active':True})
        self.db.execute.side_effect = [actor, Mock(fetchone=lambda: row),
                                       actor, Mock(fetchone=lambda: row),
                                       actor, Mock(fetchone=lambda: cancelled)]
        with patch.object(finance, 'account_connection', transaction):
            self.assertEqual(self.client.post(path, json=data).status_code, 201)
            self.assertEqual(self.client.patch(path+'/8', json=data).status_code, 200)
            self.assertTrue(self.client.delete(path+'/8').json()['cancelled_at'])
        self.assertEqual(self.db.execute.call_args_list[1].args[1][-1], 14)
        self.assertEqual(self.db.execute.call_args_list[-1].args[1], (14, 8))
