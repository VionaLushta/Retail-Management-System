"""Discover the full suite. Offline by default; --all permits SELECT-only PostgreSQL.

Bootstrap write tests stay skipped without their separate isolated harness.
No packages, credentials, roles, schema, fixtures in PostgreSQL or imports are
created by this runner. SQLite fixtures are in-memory and test-only.
"""
import argparse
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

POSTGRES_TESTS = {
    'backend.test_api.APITests.test_database_read_only_and_error_sanitization',
}
POSTGRES_MODULES = ('backend.test_schema_mapping.',)


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--offline', action='store_true', help='No live PostgreSQL connections; default.')
    mode.add_argument('--all', action='store_true', help='Include integration tests with read-only DB connections.')
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args(argv)
    # Child-process launcher checks must not create Python caches either.
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    import psycopg
    original_connect = psycopg.connect

    def guarded_connect(*positional, **kwargs):
        if not args.all:
            raise AssertionError('Offline test attempted a live PostgreSQL connection.')
        options = kwargs.get('options', '')
        if 'default_transaction_read_only=on' not in options or 'default_transaction_read_only=off' in options:
            raise AssertionError('The full suite permits only explicitly read-only PostgreSQL connections.')
        return original_connect(*positional, **kwargs)

    with patch.object(psycopg, 'connect', guarded_connect):
        discovered = unittest.defaultTestLoader.discover(str(ROOT), pattern='test_*.py', top_level_dir=str(ROOT))
        selected, excluded = [], []
        for test in cases(discovered):
            if not args.all and (test.id() in POSTGRES_TESTS or test.id().startswith(POSTGRES_MODULES)):
                excluded.append(test.id())
            else:
                selected.append(test)
        print('Mode:', 'complete suite with READ ONLY PostgreSQL integration' if args.all else 'offline; no PostgreSQL required', flush=True)
        for name in excluded:
            print('Excluded PostgreSQL integration:', name, flush=True)
        print('Bootstrap lab tests are opt-in and remain skipped in ordinary runs.', flush=True)
        result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(unittest.TestSuite(selected))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
