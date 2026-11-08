"""Staging import engine. CLI callers use READ ONLY; lab execution is explicit.

FUTURE BACKUP PROCEDURE -- requires approval, not executed by this code:
Coordinate writers or use coordinated snapshots. Capture source identity, schema,
all eight table counts/fingerprints and sequence state. Use PostgreSQL 18 pg_dump
--format=custom for the FULL database, including retail_import, to a private path
outside Git. Use prompt/passfile authentication, check exit status and warnings,
and record archive size and SHA-256. pg_restore --list checks readability only.
Restore the exact archive into a newly provisioned, separate PostgreSQL cluster
with a different data directory/port and disposable credentials. Explicitly name
its test database; --exit-on-error --single-transaction --no-owner --no-privileges
may be appropriate. Do not use --create/--clean. Compare the restored schema,
table fingerprints/counts and sequence state with the backup snapshot. Capture
cluster roles/grants and external server configuration separately and privately.

FUTURE ISOLATED TEST -- requires separate approval before provisioning/restoring:
Use retail_import_test_<suffix> on the separate cluster; verify server identity.
Re-plan against its restored staging and compare immutable fingerprints with the
live dry run. Review the exact archive hash and restore evidence. Exercise whole
invoice subsets containing cancellations, non-C negative quantities, zero prices,
NULL customers and repeated lines; test exclusion, partial/conflict refusal and
failure rollback using lab fixtures only. Then run the full apply_isolated call,
verify all counts/totals/source-row mappings and protected-table fingerprints,
and rerun with zero additions. Recheck the original database READ ONLY afterwards.
No backup, restore, role creation or import runs automatically. The separate
production_import path requires reviewed preflight hashes and explicit authorization. A rollback-only
trial is not live isolation: identity sequences can advance even after rollback.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re

from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
TABLES = ('users', 'customers', 'products', 'invoices', 'invoice_items',
          'payments', 'payment_documents', 'retail_import')
PROTECTED = ('users', 'customers', 'products', 'payments', 'payment_documents', 'retail_import')
POLICY = 'staging-whole-invoice-v1'
EXCLUSIONS = frozenset('''536591 540185 541596 541631 541809 541816 541849
542217 542806 543171 543179 543182 543777 544186 544667 544926 545460 545713
546388 546986 547690 548203 549245 549524 550320 550333 550641 550645 552000
553199 553375 553556 554116 558086 561369 562128 563245 567183 571735 574076
576057 578548 C545569 550193 561226 568200 568375 A563186 A563187'''.split())
EXPECTED = dict(source_rows=541909, source_invoices=25900, eligible_invoices=25851,
    eligible_items=538438, excluded_invoices=49, excluded_rows=3471,
    customers=4372, products=4070, signed_total='9704479.02')
AUDITED_STAGING_SHA256 = '485f09ccd0cf07df09ae1e6fcc79f29f45a1d86b2404b58ee3188f4379524768'


class PlanError(ValueError):
    """Sanitized refusal; messages never include secrets or source records."""


def require(condition, message):
    if not condition:
        raise PlanError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, default=str, ensure_ascii=False,
        sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def rows_digest(rows):
    h = hashlib.sha256()
    for row in rows:
        h.update((json.dumps(row, default=str, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')) + '\n').encode())
    return h.hexdigest()


def norm(value):
    return re.sub(r'\s+', ' ', value.replace('public.', '')).strip().rstrip(';')


def constraint_signature(name, definition):
    """Recognize only the two observed renderings of three reviewed CHECKs.

    This is deliberately not a general SQL/cast simplifier. Match the complete
    definition, including column, operator, ordered values and wrappers. Any
    altered value, attribute suffix, cast or other expression remains unchanged
    and therefore fails the normal strict comparison with schema.sql.
    """
    checks = {
        'customers.customers_identity_data_source_check':
            ('identity_data_source', ('not_provided', 'verified', 'synthetic')),
        'payments.payments_payment_status_check':
            ('payment_status', ('pending', 'completed', 'failed', 'refunded')),
        'users.users_role_check':
            ('role', ('super_admin', 'supervisor', 'payment_admin', 'customer')),
    }
    if name not in checks:
        return definition
    column, values = checks[name]
    whole = ', '.join("'" + value + "'::character varying" for value in values)
    elements = ', '.join("('" + value + "'::character varying)::text" for value in values)
    original = f'CHECK ((({column})::text = ANY ((ARRAY[{whole}])::text[])))'
    restored = f'CHECK ((({column})::text = ANY (ARRAY[{elements}])))'
    return original if definition in (original, restored) else definition


def schema_contract(path=None):
    """Parse this repository's schema dump as text; never execute it."""
    text = (path or ROOT / 'database/schema.sql').read_text(encoding='utf-8-sig')
    columns, constraints = {}, {}
    for table, body in re.findall(r'CREATE TABLE public\.(\w+) \((.*?)\n\);', text, re.S):
        for line in body.splitlines():
            line = line.strip().rstrip(',')
            if not line:
                continue
            if line.startswith('CONSTRAINT '):
                _, name, definition = line.split(' ', 2)
                constraints[table + '.' + name] = norm(definition)
            else:
                name, definition = line.split(' ', 1)
                default = re.search(r' DEFAULT (.*?)(?: NOT NULL)?$', definition)
                columns[table + '.' + name] = dict(
                    type=re.split(r' DEFAULT | NOT NULL', definition)[0],
                    not_null='NOT NULL' in definition,
                    default=default.group(1) if default else None, identity='')
    for table, column in re.findall(
        r'ALTER TABLE public\.(\w+) ALTER COLUMN (\w+) ADD GENERATED ALWAYS AS IDENTITY', text):
        columns[table + '.' + column]['identity'] = 'a'
    for table, name, definition in re.findall(
        r'ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT (\w+) (.*?);', text, re.S):
        constraints[table + '.' + name] = norm(definition)
    indexes = {m[2]: norm(m[0]) for m in re.finditer(
        r'CREATE (UNIQUE )?INDEX (\w+) ON public\.\w+ .*?;', text)}
    require({k.split('.')[0] for k in columns} == set(TABLES),
            'Schema file must describe the eight audited public tables.')
    return dict(columns=columns, constraints=constraints, indexes=indexes)


def inspect_schema(db):
    columns = {}
    for r in db.execute('''SELECT c.relname AS table_name,a.attname AS column_name,
        format_type(a.atttypid,a.atttypmod) AS type,a.attnotnull AS not_null,
        pg_get_expr(d.adbin,d.adrelid) AS default,a.attidentity AS identity
        FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
        LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
        AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum''').fetchall():
        columns[r['table_name'] + '.' + r['column_name']] = {
            k: r[k] for k in ('type', 'not_null', 'default', 'identity')}
    constraints = {r['key']: norm(r['definition']) for r in db.execute('''
        SELECT c.relname||'.'||k.conname AS key,pg_get_constraintdef(k.oid) AS definition
        FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
        WHERE c.relnamespace='public'::regnamespace AND k.contype IN ('p','f','u','c')''').fetchall()}
    indexes = {r['indexname']: norm(r['indexdef']) for r in db.execute('''
        SELECT indexname,indexdef FROM pg_indexes i WHERE schemaname='public'
        AND NOT EXISTS(SELECT 1 FROM pg_constraint c
            WHERE c.conindid=to_regclass('public.'||quote_ident(i.indexname)))''').fetchall()}
    extra = db.execute('''SELECT
        EXISTS(SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal) AS triggers,
        EXISTS(SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace
            AND relkind='r' AND (relrowsecurity OR relforcerowsecurity)) AS rls,
        EXISTS(SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
            WHERE c.relnamespace='public'::regnamespace
            AND (NOT i.indisvalid OR NOT i.indisready)) AS invalid_indexes,
        EXISTS(SELECT 1 FROM pg_constraint WHERE connamespace='public'::regnamespace
            AND NOT convalidated) AS unvalidated_constraints''').fetchone()
    require(not any(extra.values()), 'Unreviewed triggers, RLS or invalid schema objects.')
    return dict(columns=columns, constraints=constraints, indexes=indexes)


def validate_schema(actual, expected=None):
    expected = expected or schema_contract()
    canonical = dict(actual)
    for key in ('columns', 'constraints', 'indexes'):
        observed, wanted = actual[key], expected[key]
        if key == 'constraints':
            observed = {name: constraint_signature(name, definition) for name, definition in observed.items()}
            wanted = {name: constraint_signature(name, definition) for name, definition in wanted.items()}
        require(observed == wanted, 'Live schema differs from schema.sql: ' + key)
        canonical[key] = observed
    # Equivalent source/restore definitions must also produce the same plan hash.
    # Keep inspect_schema's raw definitions intact for precise diagnostics.
    return digest(canonical)


@dataclass(frozen=True)
class Line:
    source_row_number: int
    stock_code: str
    quantity: int
    invoice_date: datetime
    unit_price: Decimal
    source_customer_id: str | None
    country: str


@dataclass
class Plan:
    invoices: dict
    customer_ids: dict
    product_ids: dict
    excluded: dict
    summary: dict
    fingerprints: dict
    schema_hash: str
    target: dict
    audited: bool

    @property
    def plan_hash(self):
        # Completed transaction rows change during execution; immutable source,
        # lookup records, schema and policy define the resume-independent plan.
        return digest(dict(policy=POLICY, schema=self.schema_hash,
            fingerprints=self.fingerprints, target=self.target, exclusions=self.excluded))

    def report(self):
        return dict(mode='SELECT-only dry run', policy=POLICY, schema_compatible=True,
            audited_dataset_verified=self.audited, target=self.target,
            plan_sha256=self.plan_hash, baseline_fingerprints=self.fingerprints,
            **self.summary, execution_enabled_in_cli=False,
            backup_and_isolated_restore_verified=False, ready_for_live_import=False)


def source_key(value):
    # Preserve opaque text, case and leading zeros. Blank source IDs mean NULL.
    return None if value is None or not value.strip() else value.strip()


def parse_rows(rows):
    groups, failures, seen = defaultdict(list), defaultdict(set), set()
    for raw in rows:
        inv, n = source_key(raw['invoice_no']), raw['source_row_number']
        require(isinstance(n, int) and not isinstance(n, bool) and n > 0 and n not in seen,
                'Staging source-row identifiers must be unique positive integers.')
        seen.add(n)
        try:
            q, p = Decimal(raw['quantity']), Decimal(raw['unit_price'])
            date = raw['invoice_date']
            require(isinstance(date, str) and re.fullmatch(
                r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?', date),
                'Staging invoice date must be an ISO timestamp without timezone.')
            dt = datetime.fromisoformat(date)
            require(q.is_finite() and q == q.to_integral_value() and
                    -2147483648 <= q <= 2147483647 and p.is_finite(),
                    'Invalid staging quantity or price.')
            unsupported_precision = p != p.quantize(Decimal('.01'))
        except (InvalidOperation, TypeError, ValueError, OverflowError):
            raise PlanError('Malformed staging quantity, price or timestamp.') from None
        stock, customer, country = source_key(raw['stock_code']), source_key(raw['customer_id']), raw['country']
        if p < 0:
            failures[inv].add('negative_price')
        if unsupported_precision:
            failures[inv].add('unsupported_price_precision')
        # Reviewed historical policy remains stricter than varchar(50/60/40).
        # Broadening eligibility requires a new policy version and review.
        if (not inv or len(inv) > 20 or not stock or len(stock) > 50 or
            abs(p) >= Decimal('10000000000') or
            (customer is not None and (not customer.isdigit() or len(customer) > 40 or int(customer) > 2147483647)) or
            not isinstance(country, str) or not country.strip() or len(country) > 100):
            failures[inv].add('other_constraint_issue')
        groups[inv].append(Line(n, stock, int(q), dt, p, customer, country))
    for inv, lines in groups.items():
        if len({r.invoice_date for r in lines}) > 1:
            failures[inv].add('conflicting_datetime')
        if len({(r.source_customer_id, r.country) for r in lines}) > 1:
            failures[inv].add('other_constraint_issue')
    excluded = {i: dict(reasons=sorted(rs), rows=len(groups[i])) for i, rs in failures.items() if rs}
    eligible = {i: sorted(ls, key=lambda r: r.source_row_number)
                for i, ls in groups.items() if i not in excluded}
    return eligible, excluded, len(groups)


def unique_mapping(rows, source, primary):
    mapping = {}
    for row in rows:
        key = row[source]
        if key is None:
            continue
        require(isinstance(key, str) and key == key.strip() and key != '' and key not in mapping,
                'Ambiguous or noncanonical customer/product source key.')
        mapping[key] = row[primary]
    return mapping


def signature(line, plan):
    return (line.source_row_number, plan.product_ids[line.stock_code], line.quantity, line.unit_price)


def reconcile(plan, headers, items):
    """Skip only whole exact invoices; reject partial, extra or conflicting data."""
    by_invoice, seen_sources = defaultdict(list), set()
    header_ids = {r['invoice_id'] for r in headers}
    require(len(header_ids) == len(headers), 'Repeated existing invoice primary key.')
    for r in items:
        require(r['invoice_id'] in header_ids, 'Orphan existing invoice item.')
        require(r['source_row_number'] is not None and r['source_row_number'] not in seen_sources,
                'Missing or duplicate existing source-row provenance.')
        seen_sources.add(r['source_row_number'])
        by_invoice[r['invoice_id']].append((r['source_row_number'], r['product_id'], r['quantity'], r['unit_price']))
    existing = set()
    for row in headers:
        inv = row['invoice_no']
        require(inv in plan.invoices and inv not in existing,
                'Existing invoice is duplicate, excluded or outside the plan.')
        first = plan.invoices[inv][0]
        require((row['invoice_date'], row['customer_id'], row['country']) ==
                (first.invoice_date, plan.customer_ids.get(first.source_customer_id), first.country),
                'Existing invoice header conflicts with staging.')
        require(Counter(by_invoice[row['invoice_id']]) == Counter(signature(r, plan) for r in plan.invoices[inv]),
                'Existing invoice is partial or its lines conflict with staging.')
        existing.add(inv)
    return [i for i in plan.invoices if i not in existing]


def prepare_plan(staging, customers, products, headers, items, *, fingerprints=None,
                 schema_hash='', target=None, audited=True):
    invoices, excluded, source_invoices = parse_rows(staging)
    cids = unique_mapping(customers, 'source_customer_id', 'customer_id')
    pids = unique_mapping(products, 'stock_code', 'product_id')
    require(all(r.source_customer_id is None or r.source_customer_id in cids
                for ls in invoices.values() for r in ls), 'Missing existing customer mapping.')
    require(all(r.stock_code in pids for ls in invoices.values() for r in ls), 'Missing existing product mapping.')
    lines = [r for ls in invoices.values() for r in ls]
    summary = dict(source_rows=len(staging), source_invoices=source_invoices,
        eligible_invoices=len(invoices), eligible_items=len(lines),
        excluded_invoices=len(excluded), excluded_rows=sum(e['rows'] for e in excluded.values()),
        customers=len(customers), products=len(products),
        signed_total=str(sum((r.quantity*r.unit_price for r in lines), Decimal('0.00'))),
        negative_quantity_lines=sum(r.quantity < 0 for r in lines), zero_price_lines=sum(r.unit_price == 0 for r in lines),
        cancelled_invoices=sum(i.upper().startswith('C') for i in invoices),
        missing_customer_invoices=sum(ls[0].source_customer_id is None for ls in invoices.values()),
        repeated_business_line_occurrences=sum(n-1 for n in Counter(
            (i, r.stock_code, r.quantity, r.unit_price) for i, ls in invoices.items() for r in ls).values()),
        would_create_customers=0, would_create_products=0,
        category_counts={reason: dict(invoices=sum(reason in e['reasons'] for e in excluded.values()),
            whole_invoice_rows=sum(e['rows'] for e in excluded.values() if reason in e['reasons']))
            for reason in sorted({x for e in excluded.values() for x in e['reasons']})}, excluded_invoice_details=excluded)
    require(summary['source_rows'] == summary['eligible_items'] + summary['excluded_rows'], 'Source partition mismatch.')
    if audited:
        require(all(summary[k] == v for k, v in EXPECTED.items()), 'Dataset counts or total differ from audited policy.')
        require(set(excluded) == EXCLUSIONS, 'Exclusions differ from reviewed policy.')
    plan = Plan(invoices, cids, pids, excluded, summary, fingerprints or {}, schema_hash, target or {}, audited)
    missing = reconcile(plan, headers, items)
    summary.update(existing_complete_invoices=len(headers), would_create_invoices=len(missing),
        would_create_invoice_items=sum(len(invoices[i]) for i in missing))
    return plan


def identity(db):
    return dict(db.execute('''SELECT current_database() AS database,inet_server_addr()::text AS address,
        inet_server_port() AS port,current_user AS role''').fetchone())


def read_plan(db, *, audited=True):
    schema_hash = validate_schema(inspect_schema(db))
    data, fingerprints = {}, {}
    for table in TABLES:
        data[table] = db.execute(sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(table))).fetchall()
        if table in PROTECTED:
            fingerprints[table] = rows_digest(data[table])
    if audited:
        require(fingerprints['retail_import'] == AUDITED_STAGING_SHA256,
                'Staging content differs from the audited source fingerprint.')
    plan = prepare_plan(data['retail_import'], data['customers'], data['products'], data['invoices'],
        data['invoice_items'], fingerprints=fingerprints, schema_hash=schema_hash, target=identity(db), audited=audited)
    plan.summary['unchanged_table_counts'] = {t: len(data[t]) for t in PROTECTED}
    return plan


def _insert_invoices(db, plan, invoice_numbers):
    """Shared INSERT logic; callers must enforce their target/evidence guards."""
    for inv in invoice_numbers:
        lines, first = plan.invoices[inv], plan.invoices[inv][0]
        iid = db.execute('''INSERT INTO public.invoices
            (invoice_no,invoice_date,customer_id,country) VALUES (%s,%s,%s,%s) RETURNING invoice_id''',
            (inv, first.invoice_date, plan.customer_ids.get(first.source_customer_id), first.country)).fetchone()['invoice_id']
        with db.cursor() as cursor:
            cursor.executemany('''INSERT INTO public.invoice_items
                (invoice_id,product_id,quantity,unit_price,source_row_number) VALUES (%s,%s,%s,%s,%s)''',
                [(iid, plan.product_ids[r.stock_code], r.quantity, r.unit_price, r.source_row_number) for r in lines])
    return dict(inserted_invoices=len(invoice_numbers),
                inserted_invoice_items=sum(len(plan.invoices[i]) for i in invoice_numbers))


def apply_isolated(db, approved_plan, *, approved_target, original_target,
                   verified_backup_sha256, invoice_numbers=None):
    """Prepared, library-only atomic import. No writable connection is opened here.

    Caller must separately obtain approval, provision/restore an isolated target,
    and supply an autocommit dict-row connection. The SHA binds externally reviewed
    backup evidence; this function does not certify backup validity. CLI cannot
    call this function. Live database names are deliberately refused. An optional
    explicitly reviewed invoice subset supports the small whole-invoice lab trial;
    it never changes the approved full plan or its exclusions. Each call is atomic.
    """
    require(db.autocommit, 'An autocommit connection is required for the atomic transaction.')
    require(approved_plan.audited, 'A fully audited dataset plan is required.')
    require(re.fullmatch(r'[0-9a-f]{64}', verified_backup_sha256 or '') is not None, 'Verified backup SHA-256 required.')
    require(approved_target == approved_plan.target and re.fullmatch(
        r'retail_import_test_[a-zA-Z0-9_]+', approved_target.get('database', '')) is not None,
        'Only approved isolated test databases are supported; live execution is disabled.')
    require(original_target.get('database') == 'retail_management_db' and
        all(t.get('address') and t.get('port') for t in (original_target, approved_target)) and
        (approved_target['address'], approved_target['port']) !=
        (original_target['address'], original_target['port']),
        'Isolated target must use a server endpoint distinct from the original database.')
    selected = set(approved_plan.invoices) if invoice_numbers is None else set(invoice_numbers)
    require(bool(selected) and selected <= set(approved_plan.invoices),
            'Test subset must contain only complete eligible invoices from the approved plan.')
    with db.transaction():
        db.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE')
        db.execute("SET LOCAL statement_timeout='30min'")
        db.execute("SET LOCAL lock_timeout='5s'")
        require(identity(db) == approved_target, 'Connection differs from approved isolated target.')
        db.execute('''LOCK TABLE public.users,public.customers,public.products,public.payments,
            public.payment_documents,public.retail_import IN SHARE MODE''')
        db.execute('LOCK TABLE public.invoices,public.invoice_items IN SHARE ROW EXCLUSIVE MODE')
        fresh = read_plan(db)
        require(fresh.plan_hash == approved_plan.plan_hash, 'Source, catalog, schema or target changed.')
        # read_plan already reconciles every existing invoice and item.
        headers = db.execute('SELECT * FROM public.invoices ORDER BY invoice_id').fetchall()
        items = db.execute('SELECT * FROM public.invoice_items ORDER BY invoice_item_id').fetchall()
        missing = reconcile(fresh, headers, items)
        missing = [inv for inv in missing if inv in selected]
        _insert_invoices(db, fresh, missing)
        final = read_plan(db)
        require(final.plan_hash == fresh.plan_hash, 'Protected staging or lookup records changed.')
        final_headers = db.execute('SELECT * FROM public.invoices ORDER BY invoice_id').fetchall()
        require(selected <= {r['invoice_no'] for r in final_headers}, 'Final whole-invoice verification failed.')
        result = dict(inserted_invoices=len(missing), inserted_invoice_items=sum(len(fresh.invoices[i]) for i in missing),
                      verified_backup_sha256=verified_backup_sha256, plan_sha256=final.plan_hash)
    return result
