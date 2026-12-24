from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch
from contextlib import contextmanager

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from psycopg.errors import UndefinedTable

from . import auth, finance, financial_performance
from .main import app


class FinancialPerformanceTests(TestCase):
    def setUp(self):
        self.user = {'user_id': 14, 'role': 'super_admin'}
        self.db = Mock()
        self.enterContext(patch.dict(app.dependency_overrides, {auth.get_current_user: lambda: self.user}))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1',
                                                   client=('127.0.0.1', 50111)))
        self.path = '/api/finance/performance'

    def fixture(self, **kwargs):
        return dict(period=date(2024,1,1), order_count=2, cancelled_order_count=1,
                    order_value=Decimal('15.50'), invoiced_amount=Decimal('10.25'),
                    collected_payments=Decimal('8.20'), outstanding_balance=Decimal('2.05'),
                    refunds=Decimal('1.10'), expenses=Decimal('3.15')) | kwargs

    def test_summary_calculates_exact_totals_and_weighted_rate(self):
        self.db.execute.return_value.fetchall.return_value = [
            self.fixture(), self.fixture(period=date(2024,2,1), order_count=1, cancelled_order_count=0,
                collected_payments=Decimal('0.00'), refunds=Decimal('2.00'))]
        data = financial_performance.read_performance(self.db, date(2024,1,1), date(2024,2,1),
                                                       'month', 'GBP', expense_access=True)
        self.assertEqual(data['summary']['net_collections'], '5.10')
        self.assertEqual(data['summary']['cancellation_rate'], '33.33')
        self.assertEqual(data['summary']['order_value'], '31.00')
        self.assertEqual(data['rows'][1]['net_collections'], '-2.00')
        self.assertEqual(data['summary']['expenses'], '6.30')
        self.assertNotIn('profit', data['summary'])

    def test_role_checks_and_invalid_filters_do_not_open_ledger(self):
        with patch.object(finance, 'account_connection') as connection:
            for role in ('customer', 'courier', 'payment_admin', 'logistics_manager'):
                self.user['role'] = role
                for format in ('json','csv','xlsx'):
                    self.assertEqual(self.client.get(self.path, params={'format':format}).status_code, 403)
            self.user['role'] = 'super_admin'
            for params in ({'currency':'USD'}, {'format':'html'}, {'group':'week'},
                           {'start':'2024-02-01','end':'2024-01-01'},
                           {'start':'2020-01-01','end':'2024-01-01','group':'day'},
                           [('currency','GBP'),('currency','EUR')]):
                self.assertEqual(self.client.get(self.path, params=params).status_code, 422)
            connection.assert_not_called()

    def test_report_and_exports_use_same_filters_and_expense_scope(self):
        @contextmanager
        def connection():
            yield self.db
        params = {'start':'2024-01-01','end':'2024-01-31','group':'month','currency':'EUR'}
        self.user['role'] = 'supervisor'
        with patch.object(finance, 'account_connection', connection):
            for format in ('json','csv','xlsx'):
                self.db.execute.return_value.fetchall.return_value = [self.fixture(expenses=None)]
                self.db.execute.return_value.fetchone.return_value = dict(
                    missing_invoices=1, total_mismatches=0, overpayments=0,
                    excess_refunds=0, currency_mismatches=0)
                self.db.execute.reset_mock()
                response = self.client.get(self.path, params=dict(params,format=format))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.db.execute.call_args_list[0].args[0], 'SET TRANSACTION READ ONLY')
                self.assertFalse(self.db.execute.call_args_list[1].args[1]['expenses'])
                if format == 'json':
                    self.assertEqual(response.json()['quality']['missing_invoices'], 1)
                    self.assertIsNone(response.json()['summary']['expenses'])
                    self.assertEqual(response.json()['summary']['net_collections'], '7.10')
                elif format == 'csv':
                    self.assertIn('Total,EUR,15.50,10.25,8.20,2.05,1.10,7.10', response.text)
                else:
                    sheet = load_workbook(BytesIO(response.content)).active
                    self.assertEqual(sheet['B2'].value, 'EUR')
                    self.assertAlmostEqual(sheet['H2'].value, 7.10)

    def test_missing_ledger_is_unavailable(self):
        @contextmanager
        def connection():
            yield self.db
        self.db.execute.side_effect = UndefinedTable()
        with patch.object(finance, 'account_connection', connection):
            self.assertEqual(self.client.get(self.path).status_code, 503)
