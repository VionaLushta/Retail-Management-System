"""Explicit production import gate, separate from the unchanged read-only CLI.

Default invocation is SELECT-only preflight. A FUTURE authorized execution needs
--execute-production, the exact confirmation phrase, and the three SHA-256 values
from a reviewed preflight. This development step does not authorize execution.
No credentials are accepted in arguments or emitted in reports. Evidence files
remain outside Git. No report files, backups, roles or schema are created here.

Required evidence: existing backup, original baseline report, successful restore
preparation report, and successful isolated import/idempotency report. Preflight
binds their contents, current importer code, and the database plan to approval.
Execution rechecks all guards under locks before the first INSERT and verifies
all results before a single atomic COMMIT. On error rows roll back; PostgreSQL
sequence advances may survive rollback. After connection loss, inspect state
read-only rather than blindly retrying. Existing invoice data always refuses.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from dotenv import load_dotenv
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

try:
    from . import staging_import as imp
except ImportError:
    import staging_import as imp

TARGET = dict(database='retail_management_db', address='127.0.0.1/32', port=5432,
    system_identifier='7702970324373010900', data_directory='C:/Program Files/PostgreSQL/18/data')
BACKUP_SHA256 = 'ff331bf6c143de12a47e7765b8981ed48d06118372683df8665fe8a8c454effd'
CONFIRMATION = 'IMPORT APPROVED RETAIL DATASET INTO retail_management_db'
PG_RESTORE = Path('C:/Program Files/PostgreSQL/18/bin/pg_restore.exe')
BASELINE_COUNTS = dict(users=0, customers=4372, products=4070, invoices=0,
    invoice_items=0, payments=0, payment_documents=0, retail_import=541909)
FINAL_COUNTS = dict(BASELINE_COUNTS, invoices=25851, invoice_items=538438)
BASELINE_FIELDS = ('schema_sha256', 'counts', 'fingerprints', 'sequences', 'database_properties')


@dataclass(frozen=True)
class EvidencePaths:
    backup: Path
    baseline_report: Path
    restore_report: Path
    isolated_report: Path


@dataclass(frozen=True)
class Authorization:
    confirmation: str
    plan_sha256: str
    code_sha256: str
    evidence_sha256: str

    def validate(self):
        imp.require(self.confirmation == CONFIRMATION, 'Explicit production confirmation is required.')
        imp.require(all(isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v)
            for v in (self.plan_sha256, self.code_sha256, self.evidence_sha256)),
            'Reviewed plan, code and evidence SHA-256 values are required.')


def file_sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def code_sha256():
    # Includes the INSERT implementation, both entry points and schema contract.
    names = ('staging_import.py', 'production_import.py', 'full_import.py', 'schema.sql')
    return imp.digest({name: file_sha256(imp.ROOT/'database'/name) for name in names})


def load_evidence(paths):
    archive = Path(paths.backup).resolve(strict=True)
    imp.require(not archive.is_relative_to(imp.ROOT.resolve()), 'Backup must be outside the repository.')
    imp.require(archive.is_file() and file_sha256(archive) == BACKUP_SHA256, 'Verified backup hash mismatch.')
    report_paths = (paths.baseline_report, paths.restore_report, paths.isolated_report)
    contents = [Path(p).read_bytes() for p in report_paths]
    baseline_report, restore, isolated = [json.loads(data) for data in contents]
    baseline = baseline_report['stages']['source_baseline_verified']['baseline']
    original = baseline_report['stages']['source_baseline_verified']['identity']
    for key, value in TARGET.items():
        imp.require(original[key] == value, 'Baseline evidence names a different production target.')
    backup = baseline_report['stages']['backup_created_and_archive_verified']
    imp.require(backup['sha256'] == BACKUP_SHA256 and Path(backup['path']).resolve() == archive,
                'Backup is not the archive bound to the verified baseline.')
    imp.require(set(baseline) == set(BASELINE_FIELDS) and baseline['counts'] == BASELINE_COUNTS,
                'Verified baseline is incomplete or has unexpected counts.')
    imp.require(set(baseline['fingerprints']) == set(imp.TABLES) and
                set(baseline['sequences']) == {t+'_'+('document_id' if t=='payment_documents' else
                    'source_row_number' if t=='retail_import' else t[:-1]+'_id')+'_seq' for t in imp.TABLES},
                'Baseline must cover all eight tables and identity sequences.')
    imp.require(baseline['schema_sha256'] == imp.digest(imp.schema_contract()), 'Baseline schema differs from schema.sql.')
    imp.require(restore['status'] == 'passed_restore_and_readonly_planning' and
                restore['stages']['restore_verified']['restored'] == baseline,
                'Successful matching restore evidence is required.')
    restored_backup = restore['stages']['existing_backup_preserved']
    imp.require(restored_backup['sha256'] == BACKUP_SHA256, 'Restore evidence refers to another backup.')
    imp.require(isolated['status'] == 'passed_representative_full_import_and_idempotency' and
                isolated['authorized_database'].startswith('retail_import_test_') and
                isolated['authorized_port'] != TARGET['port'] and
                isolated['authorized_system_identifier'] != TARGET['system_identifier'],
                'Successful separate isolated-import evidence is required.')
    full = isolated['stages']['full_import_passed']
    verification = full['verification']
    imp.require(verification['counts'] == FINAL_COUNTS and
        all(verification[k] == 0 for k in ('source_field_mismatches', 'missing_source_rows',
                                         'per_invoice_total_mismatches', 'fk_orphans')) and
        verification['exclusions'] == dict(invoices=49, rows=3471, imported=0) and
        verification['protected_table_fingerprints_unchanged'] is True and
        str(verification['line_checks']['signed_total']) == '9704479.02' and
        full['result']['verified_backup_sha256'] == BACKUP_SHA256,
        'Isolated reconciliation evidence is incomplete or failed.')
    rerun = isolated['stages']['idempotency_passed']
    imp.require(rerun['result']['inserted_invoices'] == rerun['result']['inserted_invoice_items'] == 0 and
        rerun['result']['verified_backup_sha256'] == BACKUP_SHA256 and
        rerun['all_eight_data_fingerprints_unchanged'] is True and
        rerun['all_sequence_states_unchanged'] is True and rerun['schema_unchanged'] is True,
        'Successful zero-addition idempotency evidence is required.')
    # Readability check only; restore trust comes from the matching restore report.
    clean_env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('PG','API_PG','BOOTSTRAP_PG'))}
    listing = subprocess.run([str(PG_RESTORE), '--list', str(archive)],
        capture_output=True, text=True, timeout=30, env=clean_env)
    imp.require(listing.returncode == 0 and all(' TABLE DATA public '+t+' ' in listing.stdout for t in imp.TABLES)
        and ' SEQUENCE SET public ' in listing.stdout, 'Backup archive is unreadable or incomplete.')
    evidence_hash = imp.digest(dict(backup_sha256=BACKUP_SHA256,
        report_sha256=[hashlib.sha256(data).hexdigest() for data in contents]))
    return dict(baseline=baseline, sha256=evidence_hash)


def verify_target(db):
    imp.require(db.info.host == '127.0.0.1' and db.info.port == 5432, 'Production connection endpoint mismatch.')
    found = dict(db.execute('''SELECT current_database() AS database,inet_server_addr()::text AS address,
        inet_server_port() AS port,(SELECT system_identifier::text FROM pg_control_system()) AS system_identifier,
        current_setting('data_directory') AS data_directory,
        current_setting('session_replication_role') AS replication_role,
        NOT EXISTS(SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            WHERE c.relnamespace='public'::regnamespace AND t.tgenabled NOT IN ('O','A')) AS triggers_enabled''').fetchone())
    imp.require(found.pop('replication_role') == 'origin' and found.pop('triggers_enabled') is True,
                'Production integrity triggers must be enabled with session_replication_role=origin.')
    for key, expected in TARGET.items():
        equal = Path(found[key]).is_absolute() and Path(found[key]).resolve() == Path(expected).resolve() \
            if key == 'data_directory' else found[key] == expected
        imp.require(equal, 'Production target identity mismatch: '+key)
    return found


def capture_state(db):
    schema_hash = imp.validate_schema(imp.inspect_schema(db))
    counts, fingerprints, sequences = {}, {}, {}
    for table in imp.TABLES:
        rows = db.execute(sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(table))).fetchall()
        counts[table] = len(rows)
        fingerprints[table] = imp.rows_digest(rows)
    for row in db.execute("SELECT sequencename FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename").fetchall():
        sequences[row['sequencename']] = dict(db.execute(sql.SQL('SELECT last_value,is_called FROM public.{}').format(
            sql.Identifier(row['sequencename']))).fetchone())
    properties = dict(db.execute('''SELECT pg_encoding_to_char(encoding) AS encoding,datlocprovider,
        datcollate,datctype,datlocale FROM pg_database WHERE datname=current_database()''').fetchone())
    attributes = db.execute('''SELECT c.relname,k.conname,k.contype,k.conkey,k.confkey,k.convalidated,
        k.conenforced,k.condeferrable,k.condeferred,k.confupdtype,k.confdeltype,k.confmatchtype,
        k.conislocal,k.coninhcount,k.connoinherit FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
        WHERE c.relnamespace='public'::regnamespace ORDER BY c.relname,k.conname''').fetchall()
    parameters = db.execute('''SELECT sequencename,start_value,min_value,max_value,increment_by,cycle,cache_size
        FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename''').fetchall()
    return dict(schema_sha256=schema_hash, counts=counts, fingerprints=fingerprints,
        sequences=sequences, database_properties=properties, constraint_attributes=attributes,
        sequence_parameters=parameters)


def check_baseline(state, evidence):
    imp.require(all(state[k] == evidence['baseline'][k] for k in BASELINE_FIELDS),
                'Production baseline changed; counts, schema, fingerprints and sequences must match.')
    imp.require(state['counts']['invoices'] == state['counts']['invoice_items'] == 0,
                'Production execution requires empty invoice tables; use read-only reconciliation on retries.')


def check_plan(plan):
    imp.require(plan.audited and plan.summary['existing_complete_invoices'] == 0 and
        plan.summary['would_create_invoices'] == 25851 and plan.summary['would_create_invoice_items'] == 538438 and
        plan.summary['would_create_customers'] == plan.summary['would_create_products'] == 0,
        'Production plan differs from the complete approved eligible dataset.')


def preflight(db, paths):
    imp.require(db.autocommit, 'An autocommit connection is required for explicit atomic transactions.')
    evidence = load_evidence(paths)
    with db.transaction():
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        target = verify_target(db)
        state = capture_state(db)
        check_baseline(state, evidence)
        plan = imp.read_plan(db)
        check_plan(plan)
    return dict(target=target, state=state, plan=plan, evidence=evidence,
                code_sha256=code_sha256())


def verify_post_import(db, before, plan):
    final_plan = imp.read_plan(db)  # Complete header/line/provenance Counters, not counts alone.
    imp.require(final_plan.plan_hash == plan.plan_hash and final_plan.summary['would_create_invoices'] ==
        final_plan.summary['would_create_invoice_items'] == 0, 'Final complete-source reconciliation failed.')
    after = capture_state(db)
    imp.require(after['counts'] == FINAL_COUNTS and after['schema_sha256'] == before['schema_sha256'] and
        after['constraint_attributes'] == before['constraint_attributes'] and
        after['sequence_parameters'] == before['sequence_parameters'], 'Final counts or schema attributes changed unexpectedly.')
    imp.require(all(after['fingerprints'][t] == before['fingerprints'][t] for t in imp.PROTECTED),
                'Protected table records changed.')
    writable_sequences = {'invoices_invoice_id_seq', 'invoice_items_invoice_item_id_seq'}
    imp.require(all(after['sequences'][name] == value for name,value in before['sequences'].items()
                    if name not in writable_sequences), 'Protected sequence state changed.')
    result = db.execute('''SELECT count(*) AS lines,sum(quantity*unit_price) AS total,
        count(*)-count(DISTINCT source_row_number) AS repeated_sources FROM public.invoice_items''').fetchone()
    imp.require(result['lines'] == 538438 and str(result['total']) == '9704479.02' and
        result['repeated_sources'] == 0, 'Final signed total or source-row uniqueness mismatch.')
    return dict(final_counts=after['counts'], signed_total=str(result['total']),
                complete_source_reconciliation=True, protected_fingerprints_unchanged=True)


def apply_production(db, paths, authorization):
    """Future explicitly approved execution only. Never invoked by dry-run CLI."""
    imp.require(isinstance(authorization, Authorization), 'Explicit production authorization is required.')
    authorization.validate()  # Refuse before any SQL when authorization is absent.
    checked = preflight(db, paths)
    def approval_matches(candidate):
        imp.require(authorization.plan_sha256 == candidate['plan'].plan_hash and
            authorization.code_sha256 == candidate['code_sha256'] and
            authorization.evidence_sha256 == candidate['evidence']['sha256'],
            'Reviewed production authorization does not match current plan, code or evidence.')
    approval_matches(checked)
    with db.transaction():
        # Only this transaction becomes writable; the connection default stays READ ONLY.
        db.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE, READ WRITE')
        db.execute("SET LOCAL statement_timeout='30min'")
        db.execute("SET LOCAL lock_timeout='5s'")
        # Acquire all locks before the first SELECT establishes the serializable
        # snapshot. Preflight already verified this physical connection's target.
        db.execute('''LOCK TABLE public.users,public.customers,public.products,public.payments,
            public.payment_documents,public.retail_import IN SHARE MODE''')
        db.execute('LOCK TABLE public.invoices,public.invoice_items IN SHARE ROW EXCLUSIVE MODE')
        verify_target(db)
        evidence = load_evidence(paths)
        before = capture_state(db)
        check_baseline(before, evidence)
        plan = imp.read_plan(db)
        check_plan(plan)
        approval_matches(dict(plan=plan, code_sha256=code_sha256(), evidence=evidence))
        result = imp._insert_invoices(db, plan, list(plan.invoices))
        imp.require(result == dict(inserted_invoices=25851, inserted_invoice_items=538438), 'INSERT counts differ from approval.')
        verification = verify_post_import(db, before, plan)
        # Refuse code/evidence changes before committing; source DB checks ran under locks.
        imp.require(code_sha256() == authorization.code_sha256 and
            load_evidence(paths)['sha256'] == authorization.evidence_sha256,
            'Code or evidence changed during execution.')
        return dict(**result, **verification, plan_sha256=plan.plan_hash,
            code_sha256=authorization.code_sha256, evidence_sha256=authorization.evidence_sha256)


def connect_readonly():
    load_dotenv(imp.ROOT/'.env', override=False)
    imp.require(os.getenv('PGHOST') == '127.0.0.1' and os.getenv('PGPORT') == '5432' and
        os.getenv('PGDATABASE') == TARGET['database'] and bool(os.getenv('PGUSER')),
        'Explicit production operator connection settings are required.')
    return psycopg.connect(host='127.0.0.1', port=5432, dbname=TARGET['database'],
        user=os.environ['PGUSER'], password=os.getenv('PGPASSWORD'), row_factory=dict_row,
        autocommit=True, connect_timeout=5, options='-c default_transaction_read_only=on')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('backup', 'baseline-report', 'restore-report', 'isolated-report'):
        parser.add_argument('--'+flag, required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--preflight', action='store_true', help='Read-only, also the default.')
    mode.add_argument('--execute-production', action='store_true')
    parser.add_argument('--confirm')
    for name in ('plan', 'code', 'evidence'):
        parser.add_argument('--approved-'+name+'-sha256')
    args = parser.parse_args(argv)
    try:
        auth = Authorization(args.confirm, args.approved_plan_sha256, args.approved_code_sha256, args.approved_evidence_sha256)
        if args.execute_production:
            auth.validate()  # No connection is opened for malformed authorization.
        else:
            imp.require(not any((args.confirm, args.approved_plan_sha256, args.approved_code_sha256,
                                 args.approved_evidence_sha256)), 'Execution approval arguments require --execute-production.')
        paths = EvidencePaths(args.backup, args.baseline_report, args.restore_report, args.isolated_report)
        with connect_readonly() as db:
            if args.execute_production:
                report = apply_production(db, paths, auth)
            else:
                checked = preflight(db, paths)
                report = dict(mode='read-only production preflight', target=checked['target'],
                    plan_sha256=checked['plan'].plan_hash, code_sha256=checked['code_sha256'],
                    evidence_sha256=checked['evidence']['sha256'], plan=checked['plan'].report(),
                    production_execution_authorized=False)
        print(json.dumps(report, indent=2, default=str))
        return 0
    except Exception as exc:
        print(json.dumps(dict(status='refused', error_type=type(exc).__name__,
            message=str(exc) if isinstance(exc, imp.PlanError) else 'Production verification failed; raw exception suppressed.')))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
