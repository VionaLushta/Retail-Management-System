"""Plan the staging transaction import with SELECT only; no write CLI exists.

Usage: python -B -m database.full_import --dry-run
       python -B database/full_import.py --dry-run
Optional --source verifies the old reference archive hash, but transactions come
only from retail_import. Output goes to stdout, never to old report/checkpoint
files. See staging_import.py's module documentation for the proposed backup and
isolated restore/import procedures. Those procedures require separate approval.
The original XLSX audit and bounded trial tools remain in import_data.py; their
historical reports/baselines are not compatible inputs to this staging workflow.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

try:
    from .staging_import import ROOT, PlanError, read_plan, require
except ImportError:
    from staging_import import ROOT, PlanError, read_plan, require


@contextmanager
def readonly_database():
    load_dotenv(ROOT / '.env', override=False)
    require(os.getenv('PGDATABASE') == 'retail_management_db', 'Unexpected configured database.')
    kwargs = {k: os.getenv(v) for k, v in (
        ('host', 'PGHOST'), ('port', 'PGPORT'), ('dbname', 'PGDATABASE'),
        ('user', 'PGUSER'), ('password', 'PGPASSWORD'), ('sslmode', 'PGSSLMODE')) if os.getenv(v)}
    if os.getenv('API_PGUSER'):
        # Never pair an operator password with a different API role.
        require(bool(os.getenv('API_PGPASSWORD')), 'API password configuration is incomplete.')
        kwargs.update(user=os.environ['API_PGUSER'], password=os.environ['API_PGPASSWORD'])
    require(all(kwargs.get(k) for k in ('host', 'port', 'dbname', 'user')),
            'Explicit database host, port, name and role are required.')
    with psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row,
                        options='-c default_transaction_read_only=on') as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        db.execute("SET LOCAL statement_timeout='60s'")
        db.execute("SET LOCAL lock_timeout='3s'")
        require(db.execute("SELECT current_setting('transaction_read_only') AS mode").fetchone()['mode'] == 'on',
                'Read-only transaction required.')
        yield db


def run(source=None):
    """SELECT-only compatibility entry point; no import or report writes."""
    if source is not None:
        try:
            from .import_data import source_bytes
        except ImportError:
            from import_data import source_bytes
        require(hashlib.sha256(source_bytes(Path(source))).hexdigest() ==
            '43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d',
            'Reference workbook differs from the audited archive.')
    with readonly_database() as db:
        return read_plan(db)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true', help='SELECT-only planning (also the default).')
    parser.add_argument('--source', type=Path, help='Optional archive hash check; transactions still come from staging.')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args.source).report(), indent=2, default=str))
    except Exception as exc:
        message = str(exc) if isinstance(exc, PlanError) else 'Read-only planning failed; inspect local prerequisites.'
        print(json.dumps(dict(status='refused', error_type=type(exc).__name__, message=message)))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
