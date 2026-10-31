"""Explicitly authorized bounded import; immutable source plan, atomic batches.

Resume with the same command. Database content, not a checkpoint alone, proves
completion. No updates/deletes/DDL or full-import mode in the trial importer.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
import psycopg
from psycopg import sql

from import_data import ROOT, TABLES, COLUMNS, source_bytes, identifier, inspect_database

BACKUPS = Path('C:/Users/Lenovo/RetailManagementBackups')
REPORT = ROOT / 'database/full_import_execution_report.json'
INITIAL = dict(users=0, customers=3, products=61, invoices=5,
               invoice_items=69, payments=0, payment_documents=0)
FINAL = dict(users=0, customers=4369, products=4070, invoices=25851,
             invoice_items=538438, payments=0, payment_documents=0)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, default=str, separators=(',', ':')).encode()).hexdigest()


def save(report):
    report['updated_at'] = datetime.now(ZoneInfo('Europe/Warsaw')).isoformat()
    temp = REPORT.with_suffix('.json.tmp')
    temp.write_text(json.dumps(report, indent=2, default=str), encoding='utf-8')
    temp.replace(REPORT)


def snapshot(c):
    return {t: c.execute(sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(t))).fetchall() for t in TABLES}


def schema_check(expected):
    actual = inspect_database()
    require(not actual['missing_or_inaccessible_tables'] and actual['schema'] == 'public', 'Seven public tables required.')
    for k in ('columns', 'constraints', 'indexes', 'triggers', 'policies'):
        require(json.loads(json.dumps(actual[k])) == expected[k], 'Schema mismatch: ' + k)


def parse_source(data, plan):
    invoices, descriptions, prices, countries = defaultdict(list), {}, {}, defaultdict(set)
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False)
    try:
        rows = workbook.active.iter_rows(values_only=True)
        require(tuple(next(rows)) == COLUMNS, 'Unexpected source columns.')
        for rowno, row in enumerate(rows, 2):
            inv, stock, desc, qty, date, price, customer, country = row
            inv, stock, customer = map(identifier, (inv, stock, customer))
            price = Decimal(str(price))
            invoices[inv].append((stock, qty, price, date, customer, country, rowno))
            if customer:
                countries[customer].add(country)
            order = (date, rowno)
            if isinstance(desc, str) and desc.strip() and order > descriptions.get(stock, (datetime.min, 0))[:2]:
                descriptions[stock] = (*order, desc)
            if price.is_finite() and price >= 0 and order > prices.get(stock, (datetime.min, 0))[:2]:
                prices[stock] = (*order, price)
    finally:
        workbook.close()
    excluded = set(plan['problematic_invoices'])
    safe = {i: ls for i, ls in invoices.items() if i not in excluded}
    require(len(invoices) == 25900 and sum(map(len, invoices.values())) == 541909, 'Source totals mismatch.')
    require(len(safe) == 25851 and sum(map(len, safe.values())) == 538438, 'Safe subset mismatch.')
    for inv, ls in safe.items():
        require(len(inv) <= 20 and len({(r[3], r[4], r[5]) for r in ls}) == 1, 'Conflicting invoice header: ' + inv)
        for stock, qty, price, date, customer, country, _ in ls:
            require(stock and len(stock) <= 50 and isinstance(qty, int) and not isinstance(qty, bool)
                    and -2147483648 <= qty <= 2147483647 and isinstance(date, datetime)
                    and date.tzinfo is None and price.is_finite() and 0 <= price < Decimal('10000000000')
                    and price == price.quantize(Decimal('.01')) and isinstance(country, str) and len(country) <= 100
                    and (customer is None or (customer.isdigit() and int(customer) <= 2147483647)), 'Invalid safe source row.')
    customer_plan = {customer: (next(iter(countries[customer])) if len(countries[customer]) == 1 else None)
                     for ls in safe.values() for r in ls if (customer := r[4])}
    product_plan = {}
    for stock in {r[0] for ls in safe.values() for r in ls}:
        require(stock in prices, 'Missing catalog price: ' + stock)
        price = Decimal('0.00') if stock == 'PADS' else prices[stock][2]
        require(0 <= price < Decimal('10000000000') and price == price.quantize(Decimal('.01')), 'Unsupported catalog price: ' + stock)
        product_plan[stock] = (descriptions.get(stock, (None, None, None))[2], price, False)
    require(len(customer_plan) == 4369 and len(product_plan) == 4070, 'Catalog/customer totals mismatch.')
    require({k for k, v in customer_plan.items() if v is None} == set(plan['customers_with_multiple_countries']), 'Country policy mismatch.')
    return safe, customer_plan, product_plan


def line_counter(lines):
    return Counter((r[0], r[1], r[2]) for r in lines)


def inspect_content(c, safe, customers, products):
    customer_ids, product_ids = {}, {}
    for cid, original, country, uid, first, last, email, phone in c.execute('''SELECT customer_id,original_customer_id,country,user_id,first_name,last_name,email,phone FROM public.customers'''):
        key = identifier(original)
        require(key in customers and country == customers[key] and all(x is None for x in (uid, first, last, email, phone)), 'Existing customer conflict.')
        customer_ids[key] = cid
    for pid, stock, desc, price, active in c.execute('SELECT product_id,stock_code,description,current_price,is_active FROM public.products'):
        require(stock in products and (desc, price, active) == products[stock], 'Existing product conflict: ' + stock)
        product_ids[stock] = pid
    headers = {}
    for iid, inv, date, customer in c.execute('''SELECT i.invoice_id,i.invoice_no,i.invoice_date,c.original_customer_id FROM public.invoices i LEFT JOIN public.customers c ON c.customer_id=i.customer_id'''):
        require(inv in safe and date == safe[inv][0][3] and identifier(customer) == safe[inv][0][4], 'Existing invoice header conflict: ' + inv)
        headers[inv] = iid
    actual = defaultdict(Counter)
    for inv, stock, qty, price in c.execute('''SELECT i.invoice_no,p.stock_code,l.quantity,l.unit_price FROM public.invoice_items l JOIN public.invoices i ON i.invoice_id=l.invoice_id JOIN public.products p ON p.product_id=l.product_id'''):
        actual[inv][stock, qty, price] += 1
    for inv in headers:
        require(actual[inv] == line_counter(safe[inv]), 'Partial or conflicting invoice: ' + inv)
    require(not any(c.execute(sql.SQL('SELECT EXISTS(SELECT 1 FROM public.{})').format(sql.Identifier(t))).fetchone()[0] for t in ('users', 'payments', 'payment_documents')), 'Untouched tables are not empty.')
    return customer_ids, product_ids, headers


def verify_batch(c, ids, safe):
    actual = defaultdict(Counter)
    for iid, stock, qty, price in c.execute('''SELECT l.invoice_id,p.stock_code,l.quantity,l.unit_price FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id WHERE l.invoice_id=ANY(%s)''', (list(ids.values()),)):
        actual[iid][stock, qty, price] += 1
    for inv, iid in ids.items():
        expected = line_counter(safe[inv])
        require(actual[iid] == expected, 'Batch line multiplicity/content mismatch: ' + inv)
        require(sum(q*p*n for (_, q, p), n in actual[iid].items()) == sum(r[1]*r[2] for r in safe[inv]), 'Signed total mismatch: ' + inv)


def verify_original_rows(c, original):
    for table, evidence in original.items():
        rows = c.execute(sql.SQL('SELECT * FROM public.{} WHERE {}=ANY(%s) ORDER BY 1').format(sql.Identifier(table), sql.Identifier(evidence['pk'])), (evidence['ids'],)).fetchall()
        require(digest(rows) == evidence['sha256'], 'Original trial data changed: ' + table)


def run(source):
    plan_path = ROOT / 'database/full_import_plan_report.json'
    pending_path = ROOT / 'database/PENDING_DATA_ISSUES.md'
    plan = json.loads(plan_path.read_text())
    baseline_schema = json.loads((ROOT / 'database/schema_report.json').read_text())
    base = json.loads((BACKUPS / 'retail_management_db_pre_import_20261027_235810.report.json').read_text())
    restore = json.loads((BACKUPS / 'retail_management_restore_final_20261028_002026.report.json').read_text())
    require(restore['status'] == 'passed_all_requested_read_only_checks', 'Verified restore report required.')
    backup = Path(base['backup_path'])
    require(backup.is_file() and hashlib.sha256(backup.read_bytes()).hexdigest() == base['sha256'], 'Backup hash mismatch.')
    listing = subprocess.run(['C:/Program Files/PostgreSQL/18/bin/pg_restore.exe', '--list', str(backup)], capture_output=True, text=True)
    require(listing.returncode == 0 and all(' TABLE DATA public ' + t + ' ' in listing.stdout for t in TABLES), 'Backup is not readable.')
    pending_hash = hashlib.sha256(pending_path.read_bytes()).hexdigest()
    pending_ids = {line.split('|')[1].strip().strip('`') for line in pending_path.read_text().splitlines() if '| PENDING |' in line}
    require(len(pending_ids) == 49 and pending_ids == set(plan['problematic_invoices']), 'PENDING registry mismatch.')
    require(sum(v['total_invoice_lines'] for v in plan['problematic_invoices'].values()) == 3471, 'PENDING row total mismatch.')
    data = source_bytes(source)
    require(hashlib.sha256(data).hexdigest() == plan['xlsx_sha256'] == '43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d', 'Source hash mismatch.')
    schema_check(baseline_schema)
    safe, customers, products = parse_source(data, plan)
    batches = plan['batches']
    flat = [i for b in batches for i in b['invoices']]
    trial = set(plan['verified_existing_invoices'])
    require(len(flat) == len(set(flat)) == plan['new_invoices'] == 25846, 'Batch invoice total mismatch.')
    require(set(flat) == set(safe)-trial and not set(flat) & pending_ids, 'Batch partition mismatch.')
    require(sum(len(safe[i]) for i in flat) == plan['new_invoice_items'] == 538369, 'Batch item total mismatch.')
    require(len(batches) == 52 and all(0 < len(b['invoices']) == b['invoice_count'] <= 500
            and sum(len(safe[i]) for i in b['invoices']) == b['line_count'] <= 20000 for b in batches), 'Batch bounds mismatch.')
    report = json.loads(REPORT.read_text()) if REPORT.exists() else dict(status='preflight', completed_batches=[], original_rows={})
    if report['original_rows']:
        require(report['source_sha256'] == plan['xlsx_sha256'] and report['plan_sha256'] == hashlib.sha256(plan_path.read_bytes()).hexdigest(), 'Resume plan changed.')
    kwargs = dict(connect_timeout=10, options='-c default_transaction_read_only=on')
    with psycopg.connect(**kwargs) as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        require(c.execute('SELECT current_database()').fetchone()[0] == 'retail_management_db', 'Wrong database.')
        before = snapshot(c)
        if not report['original_rows']:
            require({t: len(v) for t, v in before.items()} == INITIAL, 'Initial counts differ from backup.')
            require(all(digest(v) == base['after_data_fingerprints'][t]['sha256'] for t, v in before.items()), 'Initial data differs from backup.')
            for t, rows in before.items():
                pk = c.execute('''SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=ANY(i.indkey) WHERE i.indrelid=%s::regclass AND i.indisprimary''', ('public.'+t,)).fetchall()
                require(len(pk) == 1, 'Single-column primary key required.')
                report['original_rows'][t] = dict(pk=pk[0][0], ids=[r[0] for r in rows], sha256=digest(rows))
        verify_original_rows(c, report['original_rows'])
        _, _, existing = inspect_content(c, safe, customers, products)
        require(trial <= set(existing), 'Five trial invoices missing.')
        completed = []
        for batch in batches:
            matches = set(batch['invoices']) & set(existing)
            require(not matches or matches == set(batch['invoices']), 'Partial batch detected; no writes attempted.')
            if matches:
                completed.append(batch['batch'])
        require(set(report['completed_batches']) <= set(completed), 'Checkpoint/database conflict.')
    report.update(status='preflight_passed', source_sha256=plan['xlsx_sha256'],
                  plan_sha256=hashlib.sha256(plan_path.read_bytes()).hexdigest(), pending_document_sha256=pending_hash,
                  completed_batches=completed, preflight_original_matches_backup=True,
                  planned_new_invoices=25846, planned_new_items=538369, batch_results=report.get('batch_results', []))
    save(report)
    print('Preflight passed. Exact source/backup/schema, PENDING exclusions and approved batch totals verified.', flush=True)
    try:
        for batch in batches:
            number = batch['batch']
            if number in report['completed_batches']:
                continue
            report['current_batch'] = number
            save(report)
            with psycopg.connect(connect_timeout=10, options='-c default_transaction_read_only=off') as c:
                c.execute("SET LOCAL lock_timeout='10s'")
                c.execute("SET LOCAL statement_timeout='60s'")
                require(c.execute('SELECT current_database()').fetchone()[0] == 'retail_management_db', 'Wrong write target.')
                c.execute('''LOCK TABLE public.users,public.customers,public.products,public.invoices,
                    public.invoice_items,public.payments,public.payment_documents IN SHARE ROW EXCLUSIVE MODE''')
                # Reinspect after locks: commit, timeout, interruption and concurrent
                # writes can never turn a stale checkpoint into permission to append.
                cids, pids, existing = inspect_content(c, safe, customers, products)
                verify_original_rows(c, report['original_rows'])
                matches = set(batch['invoices']) & set(existing)
                require(not matches or matches == set(batch['invoices']), 'Partial batch conflict.')
                additions = dict(customers=0, products=0, invoices=0, invoice_items=0)
                ids = {}
                if not matches:
                    customer_keys = {r[4] for i in batch['invoices'] for r in safe[i] if r[4]}
                    stocks = {r[0] for i in batch['invoices'] for r in safe[i]}
                    for key in sorted(customer_keys):
                        if key not in cids:
                            cids[key] = c.execute('INSERT INTO public.customers(original_customer_id,country) VALUES (%s,%s) RETURNING customer_id', (int(key), customers[key])).fetchone()[0]
                            additions['customers'] += 1
                    for stock in sorted(stocks):
                        if stock not in pids:
                            pids[stock] = c.execute('''INSERT INTO public.products(stock_code,description,current_price,is_active)
                                VALUES (%s,%s,%s,%s) RETURNING product_id''', (stock, *products[stock])).fetchone()[0]
                            additions['products'] += 1
                    for inv in batch['invoices']:
                        first = safe[inv][0]
                        iid = c.execute('INSERT INTO public.invoices(invoice_no,invoice_date,customer_id) VALUES (%s,%s,%s) RETURNING invoice_id', (inv, first[3], cids.get(first[4]))).fetchone()[0]
                        ids[inv] = iid
                        with c.cursor() as cur:
                            cur.executemany('''INSERT INTO public.invoice_items(invoice_id,product_id,quantity,unit_price)
                                VALUES (%s,%s,%s,%s)''', [(iid, pids[r[0]], r[1], r[2]) for r in safe[inv]])
                        additions['invoices'] += 1
                        additions['invoice_items'] += len(safe[inv])
                    require(additions['invoices'] == batch['invoice_count'] and additions['invoice_items'] == batch['line_count'], 'Batch additions mismatch.')
                else:
                    ids = {i: existing[i] for i in batch['invoices']}
                verify_batch(c, ids, safe)
                verify_original_rows(c, report['original_rows'])
                actual_count = c.execute('SELECT count(*) FROM public.invoices').fetchone()[0]
                require(actual_count == len(existing) + additions['invoices'], 'Unexpected invoice count.')
                actual_items = c.execute('SELECT count(*) FROM public.invoice_items').fetchone()[0]
                require(actual_items == sum(len(safe[i]) for i in existing) + additions['invoice_items'], 'Unexpected item count.')
                require(c.execute('SELECT count(*) FROM public.invoices WHERE invoice_no=ANY(%s)', (list(pending_ids),)).fetchone()[0] == 0, 'PENDING invoice detected.')
                require(hashlib.sha256(pending_path.read_bytes()).hexdigest() == pending_hash, 'PENDING document changed.')
                # FK/CHECK/UNIQUE are enforced immediately; verify live constraints
                # were not replaced before this batch acquired its table locks.
                schema_check(baseline_schema)
            # Exiting the connection context successfully commits this batch.
            report['completed_batches'].append(number)
            report['batch_results'].append(dict(batch=number, committed=True, additions=additions,
                                                invoices_verified=batch['invoice_count'], items_verified=batch['line_count']))
            report['status'] = 'importing'
            save(report)
            print(f"Batch {number}/52 committed: {batch['invoice_count']} invoices, {batch['line_count']} lines.", flush=True)
        report['status'] = 'verifying'
        save(report)
        with psycopg.connect(**kwargs) as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            _, _, headers = inspect_content(c, safe, customers, products)
            require(set(headers) == set(safe), 'Final invoice set mismatch.')
            verify_original_rows(c, report['original_rows'])
            counts = {t: c.execute(sql.SQL('SELECT count(*) FROM public.{}').format(sql.Identifier(t))).fetchone()[0] for t in TABLES}
            require(counts == FINAL, 'Final table count mismatch.')
            orphans = c.execute('''SELECT count(*) FROM public.invoice_items l LEFT JOIN public.invoices i ON i.invoice_id=l.invoice_id
                LEFT JOIN public.products p ON p.product_id=l.product_id WHERE i.invoice_id IS NULL OR p.product_id IS NULL''').fetchone()[0]
            customer_orphans = c.execute('''SELECT count(*) FROM public.invoices i LEFT JOIN public.customers c ON c.customer_id=i.customer_id
                WHERE i.customer_id IS NOT NULL AND c.customer_id IS NULL''').fetchone()[0]
            require(orphans == customer_orphans == 0, 'Final orphan check failed.')
            require(c.execute('SELECT count(*) FROM public.products WHERE is_active').fetchone()[0] == 0, 'Active imported products detected.')
            require(c.execute('SELECT count(*) FROM public.invoices WHERE invoice_no=ANY(%s)', (list(pending_ids),)).fetchone()[0] == 0, 'Final PENDING exclusion failed.')
            require(c.execute('SELECT current_price FROM public.products WHERE stock_code=%s', ('PADS',)).fetchone()[0] == Decimal(0), 'PADS policy failed.')
            repeated = sum(sum(n-1 for n in line_counter(ls).values()) for ls in safe.values())
            edge = c.execute('''SELECT count(*) FILTER(WHERE quantity<0), count(*) FILTER(WHERE unit_price=0),sum(quantity*unit_price) FROM public.invoice_items''').fetchone()
            expected_edge = (sum(r[1]<0 for ls in safe.values() for r in ls), sum(r[2]==0 for ls in safe.values() for r in ls),sum(r[1]*r[2] for ls in safe.values() for r in ls))
            require(edge == expected_edge, 'Final signed quantities/prices/totals mismatch.')
        schema_check(baseline_schema)
        require(hashlib.sha256(pending_path.read_bytes()).hexdigest() == pending_hash, 'PENDING document modified.')
        report.update(status='completed_verified', current_batch=None, final_counts=counts,
                      new_invoices=25846, new_invoice_items=538369, all_source_line_counters_match=True,
                      identical_repeated_occurrences_preserved=repeated, original_trial_unchanged=True,
                      fk_orphans=0, pending_invoices_not_imported=49, pending_rows_not_imported=3471,
                      pending_status_unchanged=True, signed_total=edge[2], negative_quantity_lines=edge[0], zero_price_lines=edge[1],
                      untouched_tables_empty=True, all_new_products_inactive=True,
                      resume_policy='Recheck exact existing whole invoices and complete batch membership; skip committed batches. Abort any partial/conflicting invoice or batch.')
        save(report)
        print(json.dumps({k: report[k] for k in ('status','final_counts','new_invoices','new_invoice_items','identical_repeated_occurrences_preserved','pending_invoices_not_imported')}, indent=2), flush=True)
    except Exception as exc:
        report['status'] = 'stopped_on_error'
        report['error_type'] = type(exc).__name__
        report['failed_or_uncertain_batch'] = report.get('current_batch')
        report['note'] = 'Failing transaction rolls back; after connection loss, re-inspect database to distinguish committed from rolled-back batch.'
        save(report)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.source)
    except Exception as exc:
        # Do not expose connection strings, credentials or customer records.
        print('STOPPED:', type(exc).__name__, str(exc) if isinstance(exc, ValueError) else 'Inspect local execution report; credentials suppressed.', flush=True)
        raise SystemExit(1)
