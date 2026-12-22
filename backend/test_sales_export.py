from decimal import Decimal
from io import BytesIO
from unittest import TestCase

from openpyxl import load_workbook

from .sales_export import export_sales


class SalesExportTests(TestCase):
    report = {'months': [{'month': '2026-12', 'sales': Decimal('12.34')}],
              'sales': Decimal('45.67')}

    def test_excel_separates_month_from_lifetime_sales(self):
        response = export_sales(self.report, 'xlsx')
        sheet = load_workbook(BytesIO(response.body)).active
        self.assertEqual(list(sheet.values)[1:], [('2026-12', 12.34), ('All time', 45.67)])
        self.assertEqual(response.headers['cache-control'], 'private, no-store')

    def test_pdf(self):
        response = export_sales(self.report, 'pdf')
        self.assertTrue(response.body.startswith(b'%PDF'))
        self.assertEqual(response.media_type, 'application/pdf')
