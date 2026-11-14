"""Export product-only public source data for offline UI; never connects to DB.

Usage from repo root: python frontend/tools/build_catalog_preview.py <workbook>
No invoice numbers, customer IDs, dates or transaction countries are exported.
One record per StockCode; first positive price row is historical, not current.
Codes without a positive price remain present with an explicit unavailable price.
"""
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sys
import openpyxl


def extract(rows):
    products = {}
    count = 0
    for number, row in enumerate(rows, start=2):
        count += 1
        code = str(row[1]).strip() if row[1] is not None else ''
        if not code:
            continue
        description = str(row[2]).strip() if row[2] is not None else None
        description = description or None
        if code not in products:
            products[code] = dict(product_id=len(products)+1, stock_code=code,
                description=description, current_price=None, is_active=False,
                origin_country=None, price_basis='unavailable', source_row_number=None)
        record = products[code]
        if record['description'] is None and description:
            record['description'] = description
        try:
            price = Decimal(str(row[5]))
        except (InvalidOperation, ValueError):
            continue
        if record['current_price'] is None and price.is_finite() and price > 0:
            record.update(current_price=str(price),
                price_basis='historical_source_row', source_row_number=number)
            if description:
                record['description'] = description
    return list(products.values()), count


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Supply the source workbook path; no database settings accepted.')
    workbook = openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True)
    try:
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        if tuple(next(rows)) != ('InvoiceNo','StockCode','Description','Quantity','InvoiceDate','UnitPrice','CustomerID','Country'):
            raise SystemExit('Source header rejected.')
        records, count = extract(rows)
    finally:
        workbook.close()
    destination = Path(__file__).resolve().parents[1] / 'src/demo'
    # Common UI metadata is reconstructed by fixtures.js, avoiding repetition
    # across 4,070 records in the browser bundle. No precision is discarded.
    catalog = dict(format='online-retail-product-preview-v1', rows=[
        [r['stock_code'],r['description'],r['current_price'],r['source_row_number']]
        for r in records])
    (destination/'dataset-products.json').write_text(json.dumps(catalog,indent=2)+'\n',encoding='utf-8')
    summary = dict(source='Online Retail.xlsx', source_rows=count, unique_stock_codes=len(records),
        products_with_positive_historical_price=sum(r['current_price'] is not None for r in records),
        products_without_positive_price=sum(r['current_price'] is None for r in records),
        price_policy='first positive source-row price; never a verified current offer',
        origin_policy='not provided; transaction Country is not manufacture origin')
    (destination/'dataset-catalog-summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
