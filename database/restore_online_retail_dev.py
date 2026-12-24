"""Restore the reviewed Online Retail academic dataset into Neon development.

The default command is a local, read-only source audit. ``--apply`` is an
explicit one-shot development import and fails closed unless the protected
retail-development writer profile, branch pin, backup, source hash, schema,
temporary column grants, and expected empty target all match.

Personal customer identifiers from the workbook are used only in memory to
link historical invoices. PostgreSQL receives deterministic synthetic IDs,
country only, and no names, email addresses, phone numbers, or addresses.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from openpyxl import load_workbook

from backend import neon_runtime
from backend.account_database import WRITER_ROLE, account_settings
from backend.config import database_config
from database.import_data import COLUMNS, ROOT, identifier, source_bytes
from database.staging_import import EXCLUSIONS, EXPECTED, parse_rows

SOURCE_PATH = ROOT / 'online+retail (2).zip'
PREVIEW_PATH = ROOT / 'frontend/src/demo/dataset-products.json'
SOURCE_SHA256 = '43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d'
IMPORT_ID = 'uci-online-retail-historical-gbp-v1'
INVENTORY_POLICY = 'sha256-stock-code-10-to-50-v1'
HISTORICAL_CUSTOMER_PREFIX = 'HIST-ONLINE-RETAIL-'


class RestoreRefused(RuntimeError):
    """Static, non-sensitive refusal message."""


def demo_quantity(stock_code: str) -> int:
    """Stable development-only quantity in [10, 50], never inferred as stock."""
    digest = hashlib.sha256(('retail-studio-demo-inventory-v1\0' + stock_code).encode()).digest()
    return 10 + int.from_bytes(digest[:4], 'big') % 41


def _parse_source(path: Path):
    workbook_bytes = source_bytes(path)
    actual_hash = hashlib.sha256(workbook_bytes).hexdigest()
    if actual_hash != SOURCE_SHA256:
        raise RestoreRefused('Original Online Retail workbook hash does not match the reviewed source.')

    preview_doc = json.loads(PREVIEW_PATH.read_text(encoding='utf-8'))
    if preview_doc.get('format') != 'online-retail-product-preview-v1':
        raise RestoreRefused('Catalog preview format is not the reviewed Online Retail source format.')
    preview = preview_doc.get('rows')
    if not isinstance(preview, list) or len(preview) != 4070:
        raise RestoreRefused('Reviewed source catalog must contain exactly 4,070 product codes.')

    book = load_workbook(io.BytesIO(workbook_bytes), read_only=True, data_only=True)
    try:
        if len(book.worksheets) != 1:
            raise RestoreRefused('Source workbook must contain one reviewed worksheet.')
        iterator = book.active.iter_rows(values_only=True)
        try:
            header = tuple(next(iterator))
        except StopIteration:
            raise RestoreRefused('Source workbook is empty.') from None
        if header != COLUMNS:
            raise RestoreRefused('Source workbook columns differ from the reviewed Online Retail schema.')

        source_rows = []
        source_customer_countries = {}
        source_catalog = {}
        source_descriptions = {}
        for row_number, raw in enumerate(iterator, start=2):
            invoice, stock, description, quantity, date, price, customer, country = raw
            stock = identifier(stock)
            customer = identifier(customer)
            if customer and customer not in source_customer_countries:
                source_customer_countries[customer] = country
            if stock:
                record = source_catalog.setdefault(stock, {'description': None, 'price': None})
                # Match frontend/tools/build_catalog_preview.py exactly:
                # first nonblank description, replaced by a nonblank
                # description on the first positive historical-price row.
                if record['description'] is None and isinstance(description, str) and description.strip():
                    record['description'] = description.strip()
                try:
                    amount = Decimal(str(price))
                    if amount.is_finite() and amount > 0 and record['price'] is None:
                        record['price'] = amount
                        record['price_row'] = row_number
                        if isinstance(description, str) and description.strip():
                            record['description'] = description.strip()
                except Exception:
                    pass
            if not isinstance(date, __import__('datetime').datetime):
                date_text = ''
            else:
                date_text = date.isoformat(sep=' ')
            source_rows.append({
                'source_row_number': row_number,
                'invoice_no': identifier(invoice),
                'stock_code': stock,
                'description': description.strip() if isinstance(description, str) else None,
                'quantity': str(quantity),
                'invoice_date': date_text,
                'unit_price': str(Decimal(str(price))) if price is not None else 'NaN',
                'customer_id': customer,
                'country': country,
            })
            source_descriptions[row_number] = description.strip() if isinstance(description, str) else None
    finally:
        book.close()

    if len(source_rows) != EXPECTED['source_rows'] or len(source_catalog) != EXPECTED['products']:
        raise RestoreRefused('Workbook row or product-code totals differ from the reviewed source audit.')
    preview_codes = set()
    description_mismatches = price_mismatches = 0
    products = []
    for entry in preview:
        if not isinstance(entry, list) or len(entry) != 4:
            raise RestoreRefused('Source catalog contains a malformed product row.')
        stock, description, price, source_row_number = entry
        if not isinstance(stock, str) or stock in preview_codes or stock not in source_catalog:
            raise RestoreRefused('Source catalog contains a repeated or unknown stock code.')
        preview_codes.add(stock)
        source = source_catalog[stock]
        expected_price = None if price is None else Decimal(str(price))
        description_mismatches += (description or None) != source['description']
        price_mismatches += expected_price != source['price'] or (
            expected_price is not None and source_row_number != source.get('price_row'))
        products.append({
            'stock_code': stock,
            'description': description,
            'historical_gbp': expected_price,
            'catalog_source_row': source_row_number,
        })
    if preview_codes != set(source_catalog):
        raise RestoreRefused('Source catalog is missing product codes from the original workbook.')
    if description_mismatches or price_mismatches:
        raise RestoreRefused(
            f'Published preview selection mismatch: {description_mismatches} descriptions, '
            f'{price_mismatches} historical prices. No database connection opened.')

    invoices, excluded, invoice_count = parse_rows(source_rows)
    summary = {
        'source_rows': len(source_rows),
        'source_invoices': invoice_count,
        'eligible_invoices': len(invoices),
        'eligible_items': sum(map(len, invoices.values())),
        'excluded_invoices': len(excluded),
        'excluded_rows': sum(value['rows'] for value in excluded.values()),
        'customers': len(source_customer_countries),
        'products': len(products),
        'signed_total': str(sum((line.quantity * line.unit_price for lines in invoices.values()
                                 for line in lines), Decimal('0.00'))),
    }
    if any(summary[key] != EXPECTED[key] for key in EXPECTED):
        mismatches = {key: {'actual': summary[key], 'expected': EXPECTED[key]}
                      for key in EXPECTED if summary[key] != EXPECTED[key]}
        raise RestoreRefused('Source whole-invoice policy totals differ: ' + json.dumps(mismatches, sort_keys=True))
    if set(excluded) != EXCLUSIONS:
        raise RestoreRefused('Excluded invoice set differs from the reviewed staging policy.')

    # Pseudonyms are stable and do not retain any source CustomerID value.
    source_ids = sorted(source_customer_countries)
    customers = [
        {'source_customer_id': f'{HISTORICAL_CUSTOMER_PREFIX}{index:05d}',
         'country': source_customer_countries[source_id]}
        for index, source_id in enumerate(source_ids, start=1)
    ]
    # The source ID -> synthetic ID map is kept only in memory for this run.
    customer_aliases = {source_id: customers[index]['source_customer_id']
                        for index, source_id in enumerate(source_ids)}
    return dict(hash=actual_hash, products=products, invoices=invoices,
                customers=customers, customer_aliases=customer_aliases,
                source_descriptions=source_descriptions, summary=summary)


def plan(path: Path = SOURCE_PATH):
    data = _parse_source(path)
    stock_total = sum(demo_quantity(item['stock_code']) for item in data['products'])
    return {
        'mode': 'read-only local source audit',
        'source_sha256': data['hash'],
        'source': data['summary'],
        'catalog_price_policy': 'first positive source-row price, historical GBP demonstration only',
        'product_descriptions': 'preview-builder policy; verified against workbook',
        'inventory_policy': INVENTORY_POLICY,
        'simulated_stock_total': stock_total,
        'simulated_stock_min': 10,
        'simulated_stock_max': 50,
        'customer_privacy': 'source customer IDs are not stored; synthetic IDs plus country only',
        'excluded_invoices': len(EXCLUSIONS),
        'database_writes': False,
    }


def _writer_connection():
    if (ROOT / 'backend').exists() is False or __import__('os').environ.get('APP_ENV') == 'production':
        raise RestoreRefused('Development restore is disabled in production.')
    neon_runtime.activate(neon_runtime.DEVELOPMENT_PROFILE)
    kwargs = dict(database_config().kwargs)
    settings = account_settings()
    password = settings.get('ACCOUNT_DB_PASSWORD')
    if not password or 'VENDOS_' in password:
        raise RestoreRefused('Protected development writer credential is unavailable.')
    # Validate the protected runtime configuration while it still contains the
    # pinned read-only identity. The shared validator intentionally rejects
    # arbitrary roles; after that endpoint/TLS/CA validation, only replace the
    # role/password with the separately protected account writer credential.
    neon_runtime.validate_connection(kwargs, neon_runtime.DEVELOPMENT_PROFILE)
    kwargs.update(user=WRITER_ROLE, password=password)
    return psycopg.connect(
        **kwargs,
        connect_timeout=8,
        row_factory=dict_row,
        options='-c statement_timeout=20min -c lock_timeout=5s -c idle_in_transaction_session_timeout=20min',
    )


def _identity(db):
    row = db.execute("""SELECT current_database() AS database,current_user AS role,
        current_setting('neon.branch_id',true) AS branch_id,
        current_setting('neon.project_id',true) AS project_id,
        current_setting('transaction_read_only') AS read_only""").fetchone()
    wanted = dict(database='neondb', role=WRITER_ROLE,
                  branch_id=neon_runtime.DEVELOPMENT_BRANCH_ID,
                  project_id='little-grass-18289362', read_only='off')
    if row != wanted:
        raise RestoreRefused('PostgreSQL identity is not the authorized writable development target.')
    if not db.pgconn.ssl_in_use or db.info.host != neon_runtime.load_runtime_config()['host']:
        raise RestoreRefused('Writer TLS or pinned endpoint verification failed.')
    security = db.execute("""SELECT r.rolsuper,r.rolcreaterole,r.rolcreatedb,r.rolreplication,
        r.rolbypassrls,r.rolinherit,
        has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS db_create,
        EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege(current_user,oid,'CREATE')) AS schema_create,
        EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) AS memberships
        FROM pg_roles r WHERE r.rolname=current_user""").fetchone()
    if not security or any(security.values()):
        raise RestoreRefused('Writer role has unexpected elevated attributes or inherited access.')
    return row


def _counts(db):
    return {
        table: db.execute(f'SELECT count({column}) AS n FROM public.{table}').fetchone()['n']
        for table, column in (('products','product_id'), ('customers','customer_id'),
                              ('invoices','invoice_id'), ('invoice_items','invoice_id'))
    }


def _ensure_writer_columns(db):
    expected = [
        ('products', 'stock_code', 'INSERT'), ('products', 'description', 'INSERT'),
        ('products', 'unit_price', 'INSERT'), ('products', 'is_active', 'INSERT'),
        ('products', 'stock_quantity', 'INSERT'), ('products', 'catalog_metadata', 'INSERT'),
        ('customers', 'source_customer_id', 'INSERT'), ('customers', 'country', 'INSERT'),
        ('customers', 'identity_data_source', 'INSERT'),
        ('invoices', 'invoice_no', 'INSERT'), ('invoices', 'invoice_date', 'INSERT'),
        ('invoices', 'customer_id', 'INSERT'), ('invoices', 'country', 'INSERT'),
        ('invoice_items', 'invoice_id', 'INSERT'), ('invoice_items', 'product_id', 'INSERT'),
        ('invoice_items', 'quantity', 'INSERT'), ('invoice_items', 'unit_price', 'INSERT'),
        ('invoice_items', 'source_row_number', 'INSERT'), ('invoice_items', 'sale_description', 'INSERT'),
    ]
    for table, column, privilege in expected:
        ok = db.execute('SELECT has_column_privilege(current_user,%s,%s,%s) AS ok',
                        (f'public.{table}', column, privilege)).fetchone()['ok']
        if not ok:
            raise RestoreRefused('Temporary least-privilege import grants are incomplete.')
    for table in ('products', 'customers', 'invoices', 'invoice_items'):
        broad = db.execute("""SELECT has_table_privilege(current_user,%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS broad""",
                           (f'public.{table}',)).fetchone()['broad']
        if broad:
            raise RestoreRefused('Import role has an unexpected table-wide privilege.')


def _insert_values(db, table, columns, rows, batch_size=250, returning=()):
    """Bounded multi-row INSERT batches with only explicitly readable columns."""
    rows = list(rows)
    returned = []
    width = len(columns)
    for offset in range(0, len(rows), batch_size):
        batch = rows[offset:offset + batch_size]
        one = '(' + ','.join(['%s'] * width) + ')'
        values_sql = ','.join([one] * len(batch))
        sql = f"INSERT INTO public.{table} ({','.join(columns)}) VALUES {values_sql}"
        if returning:
            sql += ' RETURNING ' + ','.join(returning)
        params = [value for row in batch for value in row]
        cursor = db.execute(sql, params)
        if returning:
            returned.extend(cursor.fetchall())
    return returned


def _verify_existing_complete(db, data):
    """No-op only if an earlier whole import is demonstrably exact."""
    products = db.execute("""SELECT stock_code,description,unit_price,is_active,stock_quantity,catalog_metadata
        FROM public.products ORDER BY stock_code""").fetchall()
    if len(products) != len(data['products']):
        raise RestoreRefused('Target has a partial or unrelated catalog; refusing to add duplicate records.')
    product_by_code = {row['stock_code']: row for row in products}
    for expected in data['products']:
        row = product_by_code.get(expected['stock_code'])
        price = expected['historical_gbp'] or Decimal('0.00')
        active = bool(expected['historical_gbp'] is not None and expected['stock_code'] not in {'D', 'POST'})
        if not row or row['description'] != expected['description'] or row['unit_price'] != price \
                or row['is_active'] != active or row['stock_quantity'] != demo_quantity(expected['stock_code']) \
                or row['catalog_metadata'].get('restore_id') != IMPORT_ID:
            raise RestoreRefused('Existing product catalog differs from the reviewed import; no-op refused.')

    actual_customers = db.execute("""SELECT customer_id,source_customer_id,country,identity_data_source,
        first_name,last_name,email,phone,address FROM public.customers
        WHERE source_customer_id LIKE %s ORDER BY source_customer_id""",
        (HISTORICAL_CUSTOMER_PREFIX + '%',)).fetchall()
    expected_customers = data['customers']
    if len(actual_customers) != len(expected_customers):
        raise RestoreRefused('Existing historical customer set differs from the reviewed import.')
    aliases = {}
    for row, expected in zip(actual_customers, expected_customers):
        if (row['source_customer_id'] != expected['source_customer_id'] or row['country'] != expected['country']
                or row['identity_data_source'] != 'synthetic'
                or any(row[field] is not None for field in ('first_name','last_name','email','phone','address'))):
            raise RestoreRefused('Historical customer privacy or country verification failed.')
        aliases[expected['source_customer_id']] = row['customer_id']

    headers = db.execute("""SELECT invoice_id,invoice_no,invoice_date,customer_id,country
        FROM public.invoices ORDER BY invoice_no""").fetchall()
    if len(headers) != data['summary']['eligible_invoices']:
        raise RestoreRefused('Existing invoice set is partial or unrelated.')
    expected_headers = {number: lines[0] for number, lines in data['invoices'].items()}
    header_by_no = {row['invoice_no']: row for row in headers}
    if set(header_by_no) != set(expected_headers):
        raise RestoreRefused('Existing invoice numbers differ from the reviewed source.')
    invoice_ids = {}
    for number, first in expected_headers.items():
        row = header_by_no[number]
        expected_customer = aliases.get(data['customer_aliases'].get(first.source_customer_id))
        if row['invoice_date'] != first.invoice_date or row['customer_id'] != expected_customer or row['country'] != first.country:
            raise RestoreRefused('Existing historical invoice headers differ from the reviewed source.')
        invoice_ids[number] = row['invoice_id']

    line_total = db.execute('SELECT count(*) AS n FROM public.invoice_items').fetchone()['n']
    if line_total != data['summary']['eligible_items']:
        raise RestoreRefused('Existing invoice lines are partial or unrelated.')
    actual = db.execute("""SELECT i.invoice_no,l.source_row_number,p.stock_code,l.quantity,l.unit_price,l.sale_description
        FROM public.invoice_items l JOIN public.invoices i USING(invoice_id)
        JOIN public.products p USING(product_id) ORDER BY l.source_row_number""")
    expected_lines = sorted(((number, line.source_row_number, line.stock_code, line.quantity,
                              line.unit_price, data['source_descriptions'].get(line.source_row_number))
                             for number, lines in data['invoices'].items() for line in lines), key=lambda x: x[1])
    for got, wanted in zip(actual, expected_lines):
        if tuple(got.values()) != wanted:
            raise RestoreRefused('Existing historical invoice lines differ from the reviewed source.')
    if db.execute("""SELECT count(*) AS n FROM public.invoice_items l
        LEFT JOIN public.invoices i USING(invoice_id) LEFT JOIN public.products p USING(product_id)
        WHERE i.invoice_id IS NULL OR p.product_id IS NULL OR l.source_row_number IS NULL""").fetchone()['n']:
        raise RestoreRefused('Historical data foreign-key or source-row verification failed.')
    return dict(products=len(products), historical_customers=len(actual_customers),
                invoices=len(headers), invoice_items=line_total, already_restored=True)


def apply(path: Path = SOURCE_PATH):
    data = _parse_source(path)
    db = _writer_connection()
    stage = 'identity and least-privilege preflight'
    try:
        with db.transaction():
            identity = _identity(db)
            _ensure_writer_columns(db)
            stage = 'reading target counts'
            before = _counts(db)
            expected_products = len(data['products'])
            expected_customers = len(data['customers'])
            expected_invoices = data['summary']['eligible_invoices']
            expected_lines = data['summary']['eligible_items']
            if before['products'] or before['invoices'] or before['invoice_items']:
                if (before['products'] == expected_products and before['invoices'] == expected_invoices
                        and before['invoice_items'] == expected_lines):
                    result = _verify_existing_complete(db, data)
                    return dict(status='already_restored_exactly', identity=identity, counts=before, **result)
                raise RestoreRefused('Target contains partial or unrelated retail data; no writes were made.')
            if any(row['source_customer_id'].startswith(HISTORICAL_CUSTOMER_PREFIX)
                   for row in db.execute("SELECT source_customer_id FROM public.customers WHERE source_customer_id LIKE %s",
                                         (HISTORICAL_CUSTOMER_PREFIX + '%',)).fetchall()):
                raise RestoreRefused('Historical anonymous customer IDs already exist without their complete dataset.')

            stage = 'preparing product batch'
            product_rows = []
            for item in data['products']:
                price = item['historical_gbp'] or Decimal('0.00')
                active = bool(item['historical_gbp'] is not None and item['stock_code'] not in {'D', 'POST'})
                qty = demo_quantity(item['stock_code'])
                metadata = {
                    'restore_id': IMPORT_ID,
                    'source': 'UCI Online Retail',
                    'price_currency': 'GBP',
                    'price_basis': 'historical_source_price_not_current_offer',
                    'inventory_basis': 'deterministic_development_demo_only',
                    'inventory_is_simulated': True,
                    'inventory_policy': INVENTORY_POLICY,
                    'catalog_source_row': item['catalog_source_row'],
                }
                product_rows.append((item['stock_code'],item['description'],price,active,qty,Jsonb(metadata)))
            stage = 'inserting product batches'
            product_result = _insert_values(db,'products',
                ('stock_code','description','unit_price','is_active','stock_quantity','catalog_metadata'),
                product_rows, batch_size=250,returning=('stock_code','product_id'))
            product_ids = {row['stock_code']:row['product_id'] for row in product_result}

            stage = 'inserting anonymized customer batches'
            customer_rows = [(customer['source_customer_id'],customer['country'],'synthetic')
                             for customer in data['customers']]
            customer_result = _insert_values(db,'customers',
                ('source_customer_id','country','identity_data_source'),customer_rows,batch_size=250,
                returning=('source_customer_id','customer_id'))
            customer_ids = {row['source_customer_id']:row['customer_id'] for row in customer_result}

            stage = 'inserting invoice batches'
            invoice_rows = []
            for number, lines in data['invoices'].items():
                first = lines[0]
                customer_code = data['customer_aliases'].get(first.source_customer_id)
                invoice_rows.append((number,first.invoice_date,customer_ids.get(customer_code),first.country))
            invoice_result = _insert_values(db,'invoices',
                ('invoice_no','invoice_date','customer_id','country'),invoice_rows,batch_size=250,
                returning=('invoice_no','invoice_id'))
            invoice_ids = {row['invoice_no']:row['invoice_id'] for row in invoice_result}

            stage = 'inserting historical invoice item batches'
            line_rows = [(invoice_ids[number],product_ids[line.stock_code],line.quantity,line.unit_price,
                          line.source_row_number,data['source_descriptions'].get(line.source_row_number))
                         for number,lines in data['invoices'].items() for line in lines]
            line_result = _insert_values(db,'invoice_items',
                ('invoice_id','product_id','quantity','unit_price','source_row_number','sale_description'),
                line_rows,batch_size=500)
            inserted_lines = len(line_rows)

            stage = 'verifying imported counts'
            after = _counts(db)
            expected_after = {'products': expected_products,
                              'customers': before['customers'] + expected_customers,
                              'invoices': expected_invoices, 'invoice_items': expected_lines}
            if after != expected_after or inserted_lines != expected_lines:
                raise RestoreRefused('Post-import table counts differ from the reviewed source; transaction rolled back.')
            if db.execute("""SELECT count(*) AS n FROM public.invoice_items l
                LEFT JOIN public.invoices i USING(invoice_id) LEFT JOIN public.products p USING(product_id)
                WHERE i.invoice_id IS NULL OR p.product_id IS NULL OR l.source_row_number IS NULL""").fetchone()['n']:
                raise RestoreRefused('Post-import foreign-key or source-row validation failed; transaction rolled back.')
            duplicate_rows = db.execute("""SELECT count(*) AS n FROM (SELECT source_row_number FROM public.invoice_items
                GROUP BY source_row_number HAVING count(*)<>1) duplicates""").fetchone()['n']
            if duplicate_rows:
                raise RestoreRefused('Duplicate source invoice rows found; transaction rolled back.')
        return dict(status='restored', identity=identity, before=before, after=after,
                    imported_catalog_products=expected_products,
                    historical_customers_anonymized=expected_customers,
                    historical_invoices=expected_invoices,
                    historical_invoice_items=expected_lines,
                    source_sha256=data['hash'], inventory_policy=INVENTORY_POLICY,
                    inventory_total=sum(demo_quantity(item['stock_code']) for item in data['products']),
                    historical_signed_gbp=data['summary']['signed_total'])
    except RestoreRefused:
        raise
    except Exception as exc:
        state = getattr(exc, 'sqlstate', None)
        safe_state = state if isinstance(state, str) and len(state) == 5 else 'unavailable'
        raise RestoreRefused(f'Import failed during {stage} ({type(exc).__name__}, {safe_state}); transaction rolled back.') from None
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE_PATH)
    parser.add_argument('--apply', action='store_true', help='Apply the verified import to pinned retail-development only.')
    args = parser.parse_args(argv)
    try:
        result = apply(args.source) if args.apply else plan(args.source)
    except Exception as exc:
        message = str(exc) if isinstance(exc, RestoreRefused) else 'Restore refused; inspect local sanitized diagnostics.'
        print(json.dumps({'status':'refused','error_type':type(exc).__name__,'message':message}))
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
