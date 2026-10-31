"""Source audit, read-only PostgreSQL inspection and five-invoice dry run.

Usage: .venv/Scripts/python database/import_data.py --source path/to/online+retail.zip
       .venv/Scripts/python database/import_data.py --check-db
       .venv/Scripts/python database/import_data.py --dry-run --source path/to/archive.zip

Audit and dry-run modes never write to PostgreSQL. The explicit
--approved-trial mode imports only the five reviewed and approved invoices;
there is no full-dataset import mode and no schema modification.

Import plan after schema inspection and explicit approval:
1. Map source IDs to existing unique keys; inspect existing matching records.
   Missing source-key/line-identity support blocks import; do not infer IDs.
2. Customers: retain CustomerID and country only where supported. No invented
   names/email/address. Missing CustomerID requires a nullable FK or exclusion
   of the entire affected invoice, subject to review.
3. Products: key by StockCode. Review changing/missing descriptions and special
   non-merchandise codes; never overwrite existing descriptions/prices silently.
4. Invoices: preserve original InvoiceNo (including C prefix) and naive source
   datetime. Conflicting headers, mandatory user FK, timezone/currency requirements
   and unsupported cancellation states must be resolved before import.
5. Lines: preserve signed quantities and Decimal(str(UnitPrice)) historical
   prices. Check numeric precision/scale; never silently round or use catalog
   price. Zero/negative prices and duplicate-looking lines require review.
6. Idempotency uses the unique invoice source key and complete invoice content.
   Line-level resume is unavailable without a source line key. Identical lines are
   not automatically duplicates. Compare complete invoice contents on reruns;
   skip exact matches, abort on partial/conflicting matches. Do not use a local
   marker file or ON CONFLICT DO NOTHING as proof of successful prior import.
7. Leave users/payments/payment_documents untouched. Payment state is unknown;
   a default that falsely asserts payment/unpaid status is a compatibility issue.
8. Phase 2: parameterized queries, serialized import lock and one transaction;
   select a small set of whole invoices, reconcile FKs, row counts, source IDs,
   signed line totals, and rerun idempotency. Roll back on any mismatch. Review
   results before preparing a full import. No DDL, updates or bulk deletion.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from io import BytesIO
import os
from pathlib import Path
import zipfile
import hashlib

from dotenv import load_dotenv
from openpyxl import load_workbook
import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = ('InvoiceNo', 'StockCode', 'Description', 'Quantity', 'InvoiceDate',
           'UnitPrice', 'CustomerID', 'Country')
TABLES = ('users', 'customers', 'products', 'invoices', 'invoice_items',
          'payments', 'payment_documents')


def identifier(value):
    if value is None or str(value).strip() == '':
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = Decimal(str(value))
        if number.is_finite() and number == number.to_integral_value():
            return str(int(number))
    return str(value).strip()


def audit_workbook(stream):
    workbook = load_workbook(stream, read_only=True, data_only=False)
    try:
        if len(workbook.worksheets) != 1:
            raise ValueError('Expected one worksheet; select/review source sheets first.')
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        header = tuple(next(rows))
        if header != COLUMNS:
            raise ValueError(f'Unexpected columns: {header!r}; expected {COLUMNS!r}')
        nulls, types, problems = Counter(), defaultdict(Counter), Counter()
        examples = defaultdict(list)
        products, customers, invoices = set(), set(), set()
        descriptions, prices = defaultdict(set), defaultdict(set)
        invoice_headers, customer_countries = defaultdict(set), defaultdict(set)
        seen = set()
        count = 0
        def flag(name, row_number):
            problems[name] += 1
            if len(examples[name]) < 10:
                examples[name].append(row_number)
        for row_number, row in enumerate(rows, 2):
            count += 1
            for name, value in zip(COLUMNS, row):
                types[name][type(value).__name__] += 1
                if value is None or (isinstance(value, str) and not value.strip()):
                    nulls[name] += 1
                if isinstance(value, str) and value.startswith('='):
                    flag('formula_cells', row_number)
            inv, stock, desc, qty, date, price, customer, country = row
            inv, stock, customer = map(identifier, (inv, stock, customer))
            if inv:
                invoices.add(inv)
                invoice_headers[inv].add((customer, date, country))
                if inv.upper().startswith('C'):
                    flag('cancelled_rows', row_number)
            if stock:
                products.add(stock)
                if desc is not None and str(desc).strip():
                    descriptions[stock].add(str(desc))
            if customer:
                customers.add(customer)
                customer_countries[customer].add(country)
            else:
                flag('missing_customer', row_number)
            if not inv or not stock:
                flag('missing_invoice_or_stock', row_number)
            if not isinstance(date, datetime):
                flag('invalid_invoice_date', row_number)
            if isinstance(qty, bool) or not isinstance(qty, (int, float)):
                flag('invalid_quantity', row_number)
            else:
                if not Decimal(str(qty)).is_finite() or qty != int(qty):
                    flag('invalid_quantity', row_number)
                elif qty <= 0:
                    flag('negative_quantity' if qty < 0 else 'zero_quantity', row_number)
                    if qty < 0 and inv and not inv.upper().startswith('C'):
                        flag('negative_without_cancellation_prefix', row_number)
            try:
                if isinstance(price, bool) or not isinstance(price, (int, float, Decimal)):
                    raise ValueError()
                amount = Decimal(str(price))
                if not amount.is_finite():
                    raise ValueError()
                if stock:
                    prices[stock].add(amount)
                if amount <= 0:
                    flag('negative_price' if amount < 0 else 'zero_price', row_number)
            except (InvalidOperation, ValueError):
                flag('invalid_price', row_number)
            key = tuple(row)
            if key in seen:
                flag('identical_repeated_rows_review_required', row_number)
            seen.add(key)
        return dict(rows=count, unique_products=len(products),
                    unique_customers=len(customers), unique_invoices=len(invoices),
                    nulls={c: nulls[c] for c in COLUMNS}, types=dict(types),
                    problems=dict(problems), example_excel_rows=dict(examples),
                    products_with_multiple_descriptions=sum(len(v) > 1 for v in descriptions.values()),
                    products_with_multiple_prices=sum(len(v) > 1 for v in prices.values()),
                    invoices_with_conflicting_headers=sum(len(v) > 1 for v in invoice_headers.values()),
                    customers_with_multiple_countries=sum(len(v) > 1 for v in customer_countries.values()),
                    note='Counts describe source identifiers, not approved importable records.')
    finally:
        workbook.close()


def audit_source(path):
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            matches = [n for n in archive.namelist() if Path(n).name == 'Online Retail.xlsx']
            if len(matches) != 1:
                raise ValueError('Archive must contain exactly one Online Retail.xlsx.')
            # XLSX is itself a ZIP: a seekable memory buffer avoids repeated
            # decompression of the outer ZIP during openpyxl's internal seeks.
            with BytesIO(archive.read(matches[0])) as stream:
                return audit_workbook(stream)
    return audit_workbook(path)


def source_bytes(path):
    """Read XLSX, including the supplied ZIP inside ZIP, without extraction."""
    data = path.read_bytes()
    for _ in range(3):
        with zipfile.ZipFile(BytesIO(data)) as archive:
            if '[Content_Types].xml' in archive.namelist():
                return data
            names = [n for n in archive.namelist()
                     if not n.endswith('/') and Path(n).suffix.lower() in ('.xlsx', '.zip')]
            if len(names) != 1:
                raise ValueError('Ambiguous archive contents.')
            data = archive.read(names[0])
    raise ValueError('Too many nested archives.')


def dry_run(path):
    """Build a reviewable plan using SELECT only; never allocate database IDs."""
    previous = json.loads((ROOT / 'database/schema_report.json').read_text())
    schema = inspect_database()
    for key in ('columns', 'constraints', 'indexes', 'triggers', 'policies'):
        if json.loads(json.dumps(schema[key])) != previous[key]:
            raise ValueError('Schema changed; review before preparing dry run.')
    if schema['schema'] != 'public' or schema['missing_or_inaccessible_tables']:
        raise ValueError('Expected all seven verified public tables.')
    data = source_bytes(path)
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False)
    invoices, catalog, countries = defaultdict(list), {}, defaultdict(set)
    bad = set()
    try:
        rows = workbook.active.iter_rows(values_only=True)
        if tuple(next(rows)) != COLUMNS:
            raise ValueError('Unexpected source columns.')
        for rowno, row in enumerate(rows, 2):
            inv, stock, desc, qty, date, price, customer, country = row
            inv, stock, customer = map(identifier, (inv, stock, customer))
            try:
                amount = Decimal(str(price))
                valid = (inv and len(inv) <= 20 and stock and len(stock) <= 50
                         and isinstance(date, datetime) and date.tzinfo is None
                         and isinstance(qty, int) and not isinstance(qty, bool)
                         and -2147483648 <= qty <= 2147483647
                         and isinstance(price, (int, float, Decimal)) and not isinstance(price, bool)
                         and amount.is_finite() and 0 <= amount < Decimal('10000000000')
                         and amount == amount.quantize(Decimal('0.01'))
                         and (customer is None or (customer.isdigit() and int(customer) <= 2147483647))
                         and isinstance(country, str) and len(country) <= 100
                         and (desc is None or isinstance(desc, str)))
                if not valid:
                    bad.add(inv)
            except (InvalidOperation, ValueError):
                bad.add(inv)
                continue
            invoices[inv].append(dict(source_row=rowno, stock_code=stock,
                                      quantity=qty, unit_price=amount,
                                      date=date, customer=customer, country=country))
            if customer:
                countries[customer].add(country)
            if stock and isinstance(date, datetime):
                item = catalog.setdefault(stock, {})
                order = (date, rowno)
                if isinstance(desc, str) and desc.strip() and order > item.get('description_order', (datetime.min, 0)):
                    item.update(description=desc, description_order=order)
                if amount.is_finite() and amount >= 0 and order > item.get('price_order', (datetime.min, 0)):
                    item.update(current_price=amount, price_order=order)
    finally:
        workbook.close()
    eligible = []
    for inv, lines in invoices.items():
        headers = {(r['date'], r['customer'], r['country']) for r in lines}
        if inv in bad or len(headers) != 1:
            continue
        if any(r['customer'] and len(countries[r['customer']]) != 1 for r in lines):
            continue
        if any('current_price' not in catalog[r['stock_code']]
               or catalog[r['stock_code']]['current_price'] >= Decimal('10000000000')
               or catalog[r['stock_code']]['current_price'] != catalog[r['stock_code']]['current_price'].quantize(Decimal('0.01'))
               for r in lines):
            continue
        eligible.append(inv)
    def line_counter(lines):
        return Counter((r['stock_code'], r['quantity'], r['unit_price']) for r in lines)
    selected = []
    # Include representative cancellations, zero prices and repeated lines.
    for predicate in (lambda ls: any(r['quantity'] < 0 for r in ls),
                      lambda ls: any(r['unit_price'] == 0 for r in ls),
                      lambda ls: any(n > 1 for n in line_counter(ls).values()),
                      lambda ls: True, lambda ls: True):
        inv = next((i for i in eligible if i not in selected and predicate(invoices[i])), None)
        if inv is None:
            raise ValueError('Cannot select five representative compatible invoices.')
        selected.append(inv)
    lines = [r for i in selected for r in invoices[i]]
    customers = {r['customer'] for r in lines if r['customer']}
    stocks = {r['stock_code'] for r in lines}
    counts = dict.fromkeys(TABLES, 0)
    conflicts, summaries = [], []
    with psycopg.connect(connect_timeout=5, options='-c default_transaction_read_only=on') as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        conn.execute("SET LOCAL statement_timeout = '15s'")
        for customer in sorted(customers):
            existing = conn.execute('SELECT country FROM public.customers WHERE original_customer_id=%s', (int(customer),)).fetchone()
            country = next(iter(countries[customer]))
            if existing is None:
                counts['customers'] += 1
            elif existing[0] != country:
                conflicts.append('Customer country differs: ' + customer)
        for stock in sorted(stocks):
            item = catalog[stock]
            existing = conn.execute('SELECT description,current_price,is_active FROM public.products WHERE stock_code=%s', (stock,)).fetchone()
            if existing is None:
                counts['products'] += 1
            elif existing != (item.get('description'), item['current_price'], False):
                conflicts.append('Catalog differs: ' + stock)
        for inv in selected:
            ls = invoices[inv]
            first = ls[0]
            existing = conn.execute('''SELECT i.invoice_id,i.invoice_date,c.original_customer_id
                FROM public.invoices i LEFT JOIN public.customers c ON c.customer_id=i.customer_id
                WHERE i.invoice_no=%s''', (inv,)).fetchone()
            if existing is None:
                counts['invoices'] += 1
                counts['invoice_items'] += len(ls)
            else:
                actual = Counter(conn.execute('''SELECT p.stock_code,l.quantity,l.unit_price
                    FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
                    WHERE l.invoice_id=%s''', (existing[0],)).fetchall())
                if (existing[1] != first['date'] or identifier(existing[2]) != first['customer']
                        or actual != line_counter(ls)):
                    conflicts.append('Partial or conflicting invoice: ' + inv)
            summaries.append(dict(invoice_no=inv, date=first['date'], original_customer_id=first['customer'],
                                  lines=len(ls), negative_quantity_lines=sum(r['quantity'] < 0 for r in ls),
                                  zero_price_lines=sum(r['unit_price'] == 0 for r in ls),
                                  repeated_line_occurrences=sum(n-1 for n in line_counter(ls).values()),
                                  signed_total=sum((r['quantity']*r['unit_price'] for r in ls), Decimal(0))))
        readonly = conn.execute("SELECT current_setting('transaction_read_only')").fetchone()[0]
    report = dict(mode='SELECT-only dry run; no database writes', read_only=readonly,
                  xlsx_sha256=hashlib.sha256(data).hexdigest(), invoices=summaries,
                  unique_customers=len(customers), unique_products=len(stocks),
                  would_create=counts, conflicts=conflicts, ready_for_approval=not conflicts,
                  catalog_policy='Latest by source timestamp, source row breaks ties; description independently last nonblank. Price is historical technical initializer; is_active=false.',
                  planned_customers=[dict(original_customer_id=int(c), country=next(iter(countries[c])) ) for c in sorted(customers)],
                  planned_products=[dict(stock_code=s, description=catalog[s].get('description'),
                                         current_price=catalog[s]['current_price'], is_active=False,
                                         price_source_row=catalog[s]['price_order'][1],
                                         description_source_row=catalog[s].get('description_order', (None,None))[1]) for s in sorted(stocks)],
                  planned_lines={i: invoices[i] for i in selected},
                  rerun_policy='Atomic whole-invoice transaction, coordinate writers and lock before checking. Match unique source customer/stock/invoice keys and full line Counter including multiplicities; skip exact complete invoices; abort partial/conflicting data. No line-level deduplication.',
                  rerun_verification='Read-only matching logic prepared; real second-run zero-addition test requires approved write trial. No write trial executed.',
                  limitations=['Historical descriptions/countries are preserved in source and report, not all representable in database.', 'Catalog initialization uses full historical dataset, not only five invoices.', 'Database state and source hash must be revalidated at approved execution.'])
    return report


def inspect_database():
    load_dotenv(ROOT / '.env', override=False)
    if os.getenv('PGDATABASE') != 'retail_management_db':
        raise ValueError('PGDATABASE must be retail_management_db.')
    if not os.getenv('PGUSER'):
        raise ValueError('Set PGUSER and local authentication in .env; do not send passwords in chat.')
    schema = os.getenv('PGSCHEMA', 'public')
    with psycopg.connect(connect_timeout=5, options='-c default_transaction_read_only=on') as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute("SET LOCAL statement_timeout = '15s'")
            version, database, readonly = conn.execute(
                "SELECT version(), current_database(), current_setting('transaction_read_only')").fetchone()
            columns = conn.execute('''SELECT table_name, column_name, data_type, udt_name,
                is_nullable, column_default, character_maximum_length, numeric_precision,
                numeric_scale, is_identity, is_generated FROM information_schema.columns
                WHERE table_schema = %s AND table_name = ANY(%s)
                ORDER BY table_name, ordinal_position''', (schema, list(TABLES))).fetchall()
            constraints = conn.execute('''SELECT t.relname, c.conname, c.contype,
                pg_get_constraintdef(c.oid) FROM pg_constraint c
                JOIN pg_class t ON t.oid=c.conrelid
                JOIN pg_namespace n ON n.oid=t.relnamespace
                WHERE n.nspname=%s AND t.relname=ANY(%s) ORDER BY t.relname, c.conname''',
                (schema, list(TABLES))).fetchall()
            indexes = conn.execute('''SELECT tablename, indexname, indexdef FROM pg_indexes
                WHERE schemaname=%s AND tablename=ANY(%s)''', (schema, list(TABLES))).fetchall()
            triggers = conn.execute('''SELECT t.relname, pg_get_triggerdef(g.oid)
                FROM pg_trigger g JOIN pg_class t ON t.oid=g.tgrelid
                JOIN pg_namespace n ON n.oid=t.relnamespace
                WHERE n.nspname=%s AND t.relname=ANY(%s) AND NOT g.tgisinternal''',
                (schema, list(TABLES))).fetchall()
            policies = conn.execute('''SELECT tablename, policyname, cmd, qual, with_check
                FROM pg_policies WHERE schemaname=%s AND tablename=ANY(%s)''',
                (schema, list(TABLES))).fetchall()
            present = {r[0] for r in columns}
            return dict(version=version, database=database, read_only=readonly,
                        schema=schema, missing_or_inaccessible_tables=sorted(set(TABLES)-present),
                        columns=columns, constraints=constraints, indexes=indexes,
                        triggers=triggers, policies=policies,
                        compatibility='Pending explicit mapping, existing-data conflict checks and approval.')


APPROVED_INVOICES = {'C536379', '536414', '536409', '536365', '536366'}
TRIAL_COUNTS = dict(users=0, customers=3, products=61, invoices=5,
                    invoice_items=69, payments=0, payment_documents=0)


def trial_transaction(plan):
    """Commit only this approved, bounded batch; any failure rolls back it all."""
    created = dict.fromkeys(TABLES, 0)
    # Explicitly disallow inheriting a read-only connection option for the
    # approved trial. The connection context commits only on successful exit.
    with psycopg.connect(connect_timeout=5, options='-c default_transaction_read_only=off') as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        if conn.execute('SELECT current_database()').fetchone()[0] != 'retail_management_db':
            raise ValueError('Wrong database; transaction aborted.')
        # Fixed lock order serializes this batch and excludes other writers/DDL
        # between inspection, insertion and verification; reads remain available.
        conn.execute('''LOCK TABLE public.users, public.customers, public.products,
            public.invoices, public.invoice_items, public.payments,
            public.payment_documents IN SHARE ROW EXCLUSIVE MODE''')
        baseline = json.loads((ROOT / 'database/schema_report.json').read_text())
        live = inspect_database()
        for key in ('columns', 'constraints', 'indexes', 'triggers', 'policies'):
            if json.loads(json.dumps(live[key])) != baseline[key]:
                raise ValueError('Schema changed; transaction aborted.')
        def snapshot():
            return {t: conn.execute(sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(t))).fetchall() for t in TABLES}
        before = snapshot()
        before_counts = {t: len(v) for t, v in before.items()}
        empty = all(n == 0 for n in before_counts.values())
        if not empty and before_counts != TRIAL_COUNTS:
            raise ValueError('Unexpected table counts; transaction aborted before insertion.')
        customer_ids, product_ids = {}, {}
        for c in plan['planned_customers']:
            source_id = c['original_customer_id']
            row = conn.execute('''SELECT customer_id,country,user_id,first_name,last_name,email,phone
                FROM public.customers WHERE original_customer_id=%s''', (source_id,)).fetchone()
            if row is None:
                if not empty:
                    raise ValueError('Missing expected customer on rerun.')
                row = conn.execute('''INSERT INTO public.customers (original_customer_id,country)
                    VALUES (%s,%s) RETURNING customer_id''', (source_id, c['country'])).fetchone()
                created['customers'] += 1
            elif row[1:] != (c['country'], None, None, None, None, None):
                raise ValueError('Existing customer conflicts; no changes applied.')
            customer_ids[str(source_id)] = row[0]
        for p in plan['planned_products']:
            desired = (p.get('description'), Decimal(p['current_price']), False)
            row = conn.execute('''SELECT product_id,description,current_price,is_active
                FROM public.products WHERE stock_code=%s''', (p['stock_code'],)).fetchone()
            if row is None:
                if not empty:
                    raise ValueError('Missing expected product on rerun.')
                row = conn.execute('''INSERT INTO public.products
                    (stock_code,description,current_price,is_active) VALUES (%s,%s,%s,%s)
                    RETURNING product_id''', (p['stock_code'], *desired)).fetchone()
                created['products'] += 1
            elif row[1:] != desired:
                raise ValueError('Existing product conflicts; no changes applied.')
            product_ids[p['stock_code']] = row[0]
        def verify_invoice(summary, row):
            inv = summary['invoice_no']
            customer_id = customer_ids.get(summary['original_customer_id'])
            if row[1:] != (datetime.fromisoformat(summary['date']), customer_id):
                raise ValueError('Invoice header mismatch: ' + inv)
            actual = conn.execute('''SELECT p.stock_code,l.quantity,l.unit_price
                FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
                WHERE l.invoice_id=%s''', (row[0],)).fetchall()
            expected = [(r['stock_code'], r['quantity'], Decimal(r['unit_price']))
                        for r in plan['planned_lines'][inv]]
            if Counter(actual) != Counter(expected):
                raise ValueError('Invoice line multiplicity/content mismatch: ' + inv)
            if sum((q*price for _, q, price in actual), Decimal(0)) != Decimal(summary['signed_total']):
                raise ValueError('Invoice total mismatch: ' + inv)
        for summary in plan['invoices']:
            inv = summary['invoice_no']
            row = conn.execute('''SELECT invoice_id,invoice_date,customer_id
                FROM public.invoices WHERE invoice_no=%s''', (inv,)).fetchone()
            if row is None:
                if not empty:
                    raise ValueError('Missing expected invoice on rerun.')
                row = conn.execute('''INSERT INTO public.invoices (invoice_no,invoice_date,customer_id)
                    VALUES (%s,%s,%s) RETURNING invoice_id,invoice_date,customer_id''',
                    (inv, datetime.fromisoformat(summary['date']), customer_ids.get(summary['original_customer_id']))).fetchone()
                created['invoices'] += 1
                for line in plan['planned_lines'][inv]:
                    conn.execute('''INSERT INTO public.invoice_items
                        (invoice_id,product_id,quantity,unit_price) VALUES (%s,%s,%s,%s)''',
                        (row[0], product_ids[line['stock_code']], line['quantity'], Decimal(line['unit_price'])))
                    created['invoice_items'] += 1
            verify_invoice(summary, row)
        orphans = conn.execute('''SELECT
            (SELECT count(*) FROM public.customers c LEFT JOIN public.users u ON u.user_id=c.user_id
             WHERE c.user_id IS NOT NULL AND u.user_id IS NULL),
            (SELECT count(*) FROM public.invoices i LEFT JOIN public.customers c ON c.customer_id=i.customer_id
             WHERE i.customer_id IS NOT NULL AND c.customer_id IS NULL),
            (SELECT count(*) FROM public.invoice_items l LEFT JOIN public.invoices i ON i.invoice_id=l.invoice_id
             LEFT JOIN public.products p ON p.product_id=l.product_id
             WHERE i.invoice_id IS NULL OR p.product_id IS NULL)''').fetchone()
        if any(orphans):
            raise ValueError('Foreign key verification failed.')
        after = snapshot()
        counts = {t: len(v) for t, v in after.items()}
        if counts != TRIAL_COUNTS or (empty and created != TRIAL_COUNTS):
            raise ValueError('Counts do not match approved dry run; rolling back.')
        if not empty and (any(created.values()) or after != before):
            raise ValueError('Rerun changed data; rolling back.')
        result = dict(before_counts=before_counts, after_counts=counts, created=created,
                      fk_orphans=list(orphans), exact_line_multiplicity_and_totals=True,
                      existing_data_unchanged=(empty or after == before))
    return result


def approved_trial(path):
    """Rebuild source plan, then run approved batch twice; never full dataset."""
    approved = json.loads((ROOT / 'database/dry_run_report.json').read_text())
    fresh = dry_run(path)
    for key in ('xlsx_sha256', 'invoices', 'planned_customers', 'planned_products', 'planned_lines'):
        if json.loads(json.dumps(fresh[key], default=str)) != approved[key]:
            raise ValueError('Source or approved plan changed; no trial executed.')
    if ({i['invoice_no'] for i in approved['invoices']} != APPROVED_INVOICES
            or approved['would_create'] != TRIAL_COUNTS or not approved['ready_for_approval']
            or fresh['conflicts']):
        raise ValueError('Approval boundary or conflict check failed.')
    target = ROOT / 'database/trial_import_report.json'
    report = dict(status='preflight_complete', approved_invoices=sorted(APPROVED_INVOICES))
    try:
        report['first_run'] = trial_transaction(approved)
        report['status'] = 'first_transaction_committed'
        target.write_text(json.dumps(report, indent=2), encoding='utf-8')
        report['rerun'] = trial_transaction(approved)
        report['status'] = 'committed_and_rerun_verified'
        report['full_import_executed'] = False
    except Exception as exc:
        # psycopg's connection context rolls back the failing transaction.
        report['failed_transaction'] = 'rolled_back'
        report['error_type'] = type(exc).__name__
        target.write_text(json.dumps(report, indent=2), encoding='utf-8')
        raise
    target.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--check-db', action='store_true')
    parser.add_argument('--approved-trial', action='store_true', help='Execute only the five explicitly approved invoices, then verify rerun.')
    parser.add_argument('--dry-run', action='store_true', help='Plan five complete invoices using SELECT only; requires --source.')
    args = parser.parse_args()
    if args.approved_trial:
        if not args.source or args.dry_run or args.check_db:
            parser.error('--approved-trial requires --source and no other mode.')
        try:
            approved_trial(args.source)
        except Exception as exc:
            parser.exit(1, f'Trial stopped ({type(exc).__name__}); failing transaction rolls back. Check local trial report.\n')
        return
    if args.dry_run:
        if not args.source:
            parser.error('--dry-run requires --source')
        try:
            report = dry_run(args.source)
        except psycopg.Error:
            parser.exit(1, 'Read-only database check failed; inspect local configuration.\n')
        target = ROOT / 'database/dry_run_report.json'
        target.write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
        print(json.dumps({k: report[k] for k in ('invoices','unique_customers','unique_products','would_create','conflicts','ready_for_approval')}, indent=2, default=str))
        return
    if not args.source and not args.check_db:
        parser.error('Specify --source and/or --check-db. Import is disabled in phase 1.')
    failed = False
    for name, action in [('dataset', lambda: audit_source(args.source)),
                         ('schema', inspect_database)]:
        if (name == 'dataset' and not args.source) or (name == 'schema' and not args.check_db):
            continue
        try:
            report = action()
            target = ROOT / 'database' / f'{name}_report.json'
            target.write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
            print(f'{name}: {target}')
        except Exception as exc:
            failed = True
            # Connection exceptions may contain local credentials; do not echo them.
            print(f'{name}: failed ({type(exc).__name__}). ' +
                  ('Check local .env, access and PostgreSQL service.' if name == 'schema' else str(exc)))
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()
