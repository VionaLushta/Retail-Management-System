"""Offline analytics and authorization regression tests."""
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.auth import get_current_user
from backend.bi_exports import export_report
from backend.bi_models import forecast
from backend.database import get_connection
from backend.main import app


class ForecastTests(unittest.TestCase):
    def test_calendar_horizons_and_holdout(self):
        start = date(2010, 12, 1)
        daily = [{'date': start + timedelta(days=i), 'sales_gbp': (i % 7)*100}
                 for i in range(365)]
        for horizon in (7, 30, 90):
            with self.subTest(horizon=horizon):
                result = forecast(daily, horizon)
                self.assertEqual(len(result['rows']), horizon)
                self.assertEqual(result['rows'][0]['date'], daily[-1]['date'] + timedelta(days=1))
                self.assertEqual(result['evaluation']['model']['mae'], 0)
                self.assertEqual(result['evaluation']['start'], daily[-horizon]['date'])
                self.assertGreater(result['evaluation']['selection_folds'], 0)

    def test_insufficient_and_zero_sales(self):
        self.assertEqual(forecast([], 7)['rows'], [])
        rows = [{'date': date(2011, 1, 1) + timedelta(days=i), 'sales_gbp': 0} for i in range(70)]
        self.assertIsNone(forecast(rows, 7)['evaluation']['model']['wape_pct'])


class IntelligenceRoutesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
        self.addCleanup(self.client.close)
        original = app.dependency_overrides.copy()
        self.addCleanup(self.restore_overrides, original)
        app.dependency_overrides[get_connection] = self.unexpected_database_access

    @staticmethod
    def restore_overrides(original):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)

    @staticmethod
    def unexpected_database_access():
        raise AssertionError('A rejected analytics request must not open PostgreSQL.')

    def test_all_modules_and_exports_require_super_admin(self):
        endpoints = ('forecast', 'segments', 'recommendations', 'basket', 'inventory', 'abc',
                     'anomalies', 'reports', 'performance', 'reports/export/csv', 'reports/export/xlsx', 'reports/export/pdf')
        for role in (None, 'supervisor', 'customer', 'payment_admin', 'logistics_manager'):
            def actor():
                if role is None:
                    raise HTTPException(401, 'Authentication required.')
                return {'role': role}
            app.dependency_overrides[get_current_user] = actor
            for endpoint in endpoints:
                with self.subTest(role=role, endpoint=endpoint):
                    response = self.client.get('/api/bi/' + endpoint)
                    self.assertEqual(response.status_code, 401 if role is None else 403)

    def test_super_admin_can_request_forecast_by_horizon(self):
        class EmptyDB:
            def execute(self, *args):
                return self

            def fetchone(self):
                return {'first': None, 'last': None}

        app.dependency_overrides[get_current_user] = lambda: {'role': 'super_admin'}
        app.dependency_overrides[get_connection] = EmptyDB
        response = self.client.get('/api/bi/forecast?horizon=90')
        self.assertEqual(response.json(), {'rows': [], 'period': None})
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get('/api/bi/forecast?horizon=8').status_code, 422)


class ExportTests(unittest.TestCase):
    def test_csv_and_workbook_preserve_values(self):
        row = {'date': date(2011, 12, 1), 'sales_gbp': Decimal('125.60'), 'invoices': 3, 'units': 12}
        csv, kind = export_report([row], 'csv')
        self.assertEqual(kind, 'text/csv')
        self.assertIn('2011-12-01,125.60,3,12', csv.decode('utf-8-sig'))
        xlsx, kind = export_report([row], 'xlsx')
        self.assertTrue(kind.endswith('spreadsheetml.sheet'))
        with BytesIO(xlsx) as buffer:
            book = load_workbook(buffer)
            sheet = book['Historical sales']
            self.assertEqual(sheet['A2'].value.date(), row['date'])
            self.assertEqual(sheet['B2'].value, float(row['sales_gbp']))
            self.assertEqual((sheet['C2'].value, sheet['D2'].value), (3, 12))
            book.close()

class QualityTests(unittest.TestCase):
    def test_recommendations_explain_neighbors_and_popularity_fallback(self):
        from backend.bi_recommend import rank_products
        interactions = [
            {'customer_id': 1,'products': [1,2]},
            {'customer_id': 2,'products': [1,2,3]},
            {'customer_id': 3,'products': [1,3,4]},
        ]
        ranked = rank_products(interactions,1,('peers','items','popularity','hybrid'))
        self.assertEqual(ranked['peers'][0]['product_id'],3)
        self.assertIn('similar customers',ranked['peers'][0]['explanation'])
        self.assertIn('shared_buyers',ranked['items'][0])
        for recommendations in ranked.values():
            self.assertTrue(all(row['product_id'] not in {1,2} for row in recommendations))
        cold = rank_products(interactions,42,('peers',))['peers']
        self.assertEqual(cold[0]['product_id'],1)
        self.assertIn('Popularity fallback',cold[0]['explanation'])

    def test_pdf_bytes_and_live_export_currency(self):
        row = {'date': date(2011,12,1),'currency':'EUR','order_value':Decimal('27.00'),
               'invoices':2,'units':3,'cancelled':1}
        pdf, mime = export_report([row],'pdf',source='live')
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertEqual(mime,'application/pdf')
        csv, _ = export_report([row],'csv',source='live')
        self.assertIn('2011-12-01,EUR,27.00,2,3,1',csv.decode('utf-8-sig'))

    def test_live_source_is_unavailable_without_grants(self):
        from backend.bi_live import capabilities

        class DB:
            def execute(self,*args):
                return self

            def fetchall(self):
                return []

        self.assertFalse(capabilities(DB())['ready'])

class StockTimingTests(unittest.TestCase):
    def test_reservations_are_not_deducted_again_and_arrivals_are_scenarios(self):
        from backend.bi_stock import project_demand, shortage

        today = date(2026,12,17)
        demand, method = project_demand([3]*28,7)
        self.assertEqual(method,'Four-week weekday demand')
        base = shortage(demand,6,today)
        incoming = shortage(demand,6,today,20,today+timedelta(days=1))
        self.assertEqual(base['shortage_date'],today+timedelta(days=2))
        self.assertEqual(base['shortage_units'],15)
        self.assertIsNone(incoming['shortage_date'])
        self.assertIsNone(shortage(demand,None,today)['shortage_units'])

    def test_exact_stock_depletion_is_not_a_shortage(self):
        from backend.bi_stock import shortage

        self.assertIsNone(shortage([2,3],5,date(2026,12,17))['shortage_date'])
