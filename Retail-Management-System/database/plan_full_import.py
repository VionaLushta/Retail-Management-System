"""Read-only full-dataset planning. No database mutations are implemented here."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook
import psycopg
from psycopg import sql

from import_data import ROOT, COLUMNS, TABLES, source_bytes, identifier, inspect_database


def build_plan(source):
    schema = inspect_database()
    baseline = json.loads((ROOT / 'database/schema_report.json').read_text())
    for k in ('columns', 'constraints', 'indexes', 'triggers', 'policies'):
        if json.loads(json.dumps(schema[k])) != baseline[k]:
            raise ValueError('Schema changed; review required.')
    data = source_bytes(source)
    w = load_workbook(BytesIO(data), read_only=True, data_only=False)
    invoices = defaultdict(list)
    countries, descriptions, latest_price = defaultdict(set), {}, {}
    nontext = []
    try:
        rows = w.active.iter_rows(values_only=True)
        if tuple(next(rows)) != COLUMNS:
            raise ValueError('Unexpected source columns.')
        for n, row in enumerate(rows, 2):
            inv, stock, desc, qty, date, price, customer, country = row
            inv, stock, customer = map(identifier, (inv, stock, customer))
            p = Decimal(str(price))
            invoices[inv].append((n, stock, qty, date, p, customer, country))
            if customer:
                countries[customer].add(country)
            if desc is not None and not isinstance(desc, str):
                nontext.append(dict(invoice_no=inv, source_row=n, stock_code=stock, value=desc))
            order = (date, n)
            if isinstance(desc, str) and desc.strip() and order > descriptions.get(stock, (datetime.min, 0))[:2]:
                descriptions[stock] = (*order, desc)
            if p.is_finite() and p >= 0 and order > latest_price.get(stock, (datetime.min, 0))[:2]:
                latest_price[stock] = (*order, p)
    finally:
        w.close()
    sets = {k: set() for k in ('negative_price', 'unsupported_price_precision', 'conflicting_datetime', 'other_constraint_issue')}
    details, direct = {}, Counter()
    for inv, ls in invoices.items():
        reasons = []
        negative = [dict(source_row=r[0], price=r[4]) for r in ls if r[4] < 0]
        precision = [dict(source_row=r[0], price=r[4]) for r in ls if r[4] != r[4].quantize(Decimal('.01'))]
        dates = sorted({r[3] for r in ls})
        headers = {(r[5], r[6]) for r in ls}
        other = (not inv or len(inv)>20 or len(headers)>1 or
                 any(not r[1] or len(r[1])>50 or not isinstance(r[2], int)
                     or not -2147483648<=r[2]<=2147483647
                     or not isinstance(r[3], datetime)
                     or abs(r[4])>=Decimal('10000000000')
                     or (r[5] is not None and (not r[5].isdigit() or int(r[5])>2147483647))
                     or not isinstance(r[6], str) or len(r[6])>100 for r in ls))
        for name, bad in [('negative_price',bool(negative)), ('unsupported_price_precision',bool(precision)),
                          ('conflicting_datetime',len(dates)>1), ('other_constraint_issue',other)]:
            if bad:
                sets[name].add(inv); reasons.append(name)
        direct['negative_price_rows'] += len(negative)
        direct['unsupported_precision_rows'] += len(precision)
        if reasons:
            details[inv] = dict(reasons=reasons, total_invoice_lines=len(ls),
                                dates=dates, negative_prices=negative, unsupported_prices=precision,
                                source_rows=[r[0] for r in ls])
    excluded = set().union(*sets.values())
    safe = [i for i in invoices if i not in excluded]
    safe_rows = sum(len(invoices[i]) for i in safe)
    held_rows = sum(len(invoices[i]) for i in excluded)
    overlaps = []
    for inv in sorted(excluded):
        reasons = details[inv]['reasons']
        if len(reasons)>1:
            overlaps.append(dict(invoice_no=inv, reasons=reasons))
    trial = json.loads((ROOT / 'database/dry_run_report.json').read_text())
    existing = {}
    with psycopg.connect(connect_timeout=5, options='-c default_transaction_read_only=on') as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        c.execute("SET LOCAL statement_timeout='30s'")
        counts = {t:c.execute(sql.SQL('SELECT count(*) FROM public.{}').format(sql.Identifier(t))).fetchone()[0] for t in TABLES}
        for iid, inv, date, customer in c.execute('''SELECT i.invoice_id,i.invoice_no,i.invoice_date,c.original_customer_id
                FROM public.invoices i LEFT JOIN public.customers c ON c.customer_id=i.customer_id'''):
            if inv not in safe:
                raise ValueError('Existing invoice outside compatible source set.')
            ls = invoices[inv]
            actual = Counter(c.execute('''SELECT p.stock_code,l.quantity,l.unit_price FROM public.invoice_items l
                JOIN public.products p ON p.product_id=l.product_id WHERE l.invoice_id=%s''',(iid,)).fetchall())
            expected = Counter((r[1],r[2],r[4]) for r in ls)
            if actual != expected or date != ls[0][3] or identifier(customer)!=ls[0][5]:
                raise ValueError('Existing invoice conflicts with complete source content.')
            existing[inv] = len(ls)
        if set(existing) != {i['invoice_no'] for i in trial['invoices']} or sum(existing.values())!=69:
            raise ValueError('Existing approved trial differs from expected five invoices.')
        for p in trial['planned_products']:
            actual=c.execute('SELECT description,current_price,is_active FROM public.products WHERE stock_code=%s', (p['stock_code'],)).fetchone()
            if actual!=(p['description'],Decimal(p['current_price']),False):
                raise ValueError('Existing trial product changed.')
        for customer in trial['planned_customers']:
            actual=c.execute('SELECT country,user_id,first_name,last_name,email,phone FROM public.customers WHERE original_customer_id=%s',(customer['original_customer_id'],)).fetchone()
            if actual!=(customer['country'],None,None,None,None,None):
                raise ValueError('Existing trial customer changed.')
        if counts != dict(users=0, customers=3, products=61, invoices=5, invoice_items=69, payments=0, payment_documents=0):
            raise ValueError('Unexpected database row counts.')
        readonly = c.execute("SELECT current_setting('transaction_read_only')").fetchone()[0]
    safe_stocks = {r[1] for i in safe for r in invoices[i]}
    safe_customers = {r[5] for i in safe for r in invoices[i] if r[5]}
    catalog_issues = [dict(stock_code=s, price=latest_price[s][2], source_row=latest_price[s][1])
                      for s in sorted(safe_stocks) if s in latest_price and
                      (latest_price[s][2] != latest_price[s][2].quantize(Decimal('.01'))
                       or latest_price[s][2]>=Decimal('10000000000'))]
    missing_catalog_price = sorted(s for s in safe_stocks if s not in latest_price)
    blocked_stocks = {p['stock_code'] for p in catalog_issues} | set(missing_catalog_price)
    catalog_affected = [i for i in safe if any(r[1] in blocked_stocks for r in invoices[i])]
    catalog_resolution = {s: dict(
        affected_safe_invoices=[i for i in catalog_affected if any(r[1]==s for r in invoices[i])],
        representable_source_prices=sorted({r[4] for ls in invoices.values() for r in ls
                                           if r[1]==s and 0<=r[4]<Decimal('10000000000')
                                           and r[4]==r[4].quantize(Decimal('.01'))})) for s in blocked_stocks}
    pending = [i for i in safe if i not in existing]
    batches, current, nrows = [], [], 0
    for inv in pending:
        n = len(invoices[inv])
        if current and (len(current)>=500 or nrows+n>20000):
            batches.append(dict(batch=len(batches)+1, invoices=current, invoice_count=len(current), line_count=nrows))
            current,nrows=[],0
        current.append(inv); nrows+=n
    if current:
        batches.append(dict(batch=len(batches)+1,invoices=current,invoice_count=len(current),line_count=nrows))
    assert safe_rows+held_rows==sum(len(ls) for ls in invoices.values())
    assert len(safe)+len(excluded)==len(invoices)
    assert sum(b['line_count'] for b in batches)+sum(existing.values())==safe_rows
    assert sum(b['invoice_count'] for b in batches)+len(existing)==len(safe)
    return dict(mode='read_only_planning',read_only=readonly,xlsx_sha256=hashlib.sha256(data).hexdigest(),
                total_invoices=len(invoices),total_rows=safe_rows+held_rows,
                safe_invoices=len(safe),problem_invoices=len(excluded),importable_rows=safe_rows,review_rows=held_rows,
                category_counts={k:dict(invoices=len(v),whole_invoice_rows=sum(len(invoices[i]) for i in v)) for k,v in sets.items()},
                direct_problem_rows=dict(direct),overlaps=overlaps,
                problematic_invoices=details, category_invoice_ids={k:sorted(v) for k,v in sets.items()},
                existing_counts=counts,verified_existing_invoices=existing,
                new_invoices=len(pending),new_invoice_items=safe_rows-sum(existing.values()),
                safe_unique_products=len(safe_stocks),safe_unique_customers=len(safe_customers),
                catalog_price_issues=catalog_issues,missing_catalog_prices=missing_catalog_price,
                ready_for_import=False,
                catalog_resolution=catalog_resolution,
                if_also_excluding_catalog_affected=dict(
                    additional_invoices=len(catalog_affected),
                    additional_rows=sum(len(invoices[i]) for i in catalog_affected),
                    remaining_invoices=len(safe)-len(catalog_affected),
                    remaining_rows=safe_rows-sum(len(invoices[i]) for i in catalog_affected)),
                customers_with_multiple_countries={k:sorted(v) for k,v in countries.items() if k in safe_customers and len(v)>1},
                nontext_descriptions=nontext,
                missing_safe_product_descriptions=sorted(s for s in safe_stocks if s not in descriptions),
                batches=batches,
                batch_policy='Source first-occurrence order; at most 500 whole invoices and 20000 lines per transaction, except one oversized invoice remains whole. Each batch: lock/recheck, customers -> products -> invoices -> invoice_items; rollback entire batch on conflict.',
                controls=['Pin XLSX hash and schema; read-only preflight before approved execution.',
                          'Match unique source customer/stock/invoice keys. Existing invoice must match exact date/customer and complete Counter(stock,quantity,Decimal price); preserve multiplicity. Skip only exact complete matches; abort partial/conflicting matches.',
                          'Compare expected batch counts, per-invoice line counts and signed totals, FK orphan counts and complete line Counters before COMMIT. Serialize writers and recheck under locks.',
                          'Reconcile final invoice/line counts against safe set including 5 existing invoices/69 lines; verify excluded invoice IDs absent. Retain excluded complete invoices in source and report.',
                          'No updates to existing customers/products. Require exact match or explicit conflict review. users/payments/payment_documents remain unchanged. All newly created products inactive.',
                          'After each batch, database contents determine resume; report files alone are not proof of commit. Rerun must add zero rows for completed invoices.'],
                unresolved=['Approve exclusion of complete problematic invoices; never round or choose a timestamp silently.',
                            'Decide country policy for customers with multiple source countries; propose NULL without overwriting existing data.',
                            'Decide treatment of non-text description; propose omit from catalog-description candidates and retain source value in report.',
                            'Approve global historical catalog initializer policy for full import; catalog precision/missing prices must be resolved without rounding.',
                            'Schema cannot store all per-line dates/descriptions/countries or explicit cancellation relationships. Source archive remains authoritative.'])


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True,type=Path)
    args=p.parse_args()
    try:
        report=build_plan(args.source)
        target=ROOT/'database/full_import_plan_report.json'
        target.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
        print(json.dumps({k:v for k,v in report.items() if k not in
                          ('problematic_invoices','batches','controls','unresolved')},indent=2,default=str))
        print('Batches:',len(report['batches']))
    except psycopg.Error:
        p.exit(1,'Read-only PostgreSQL check failed; credentials are not displayed.\n')
