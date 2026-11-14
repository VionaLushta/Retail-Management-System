"""Opt-in disposable-cluster integration runner. No installation/startup operations.

Imports and --check-config never connect. Normal unittest discovery never opts in.
This module never imports application configuration, bootstrap, or Neon launchers.
"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from getpass import getpass, GetPassWarning
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings

ROOT = Path(__file__).resolve().parents[1]
CONFIRMATION = 'RUN SYNTHETIC TESTS IN DISPOSABLE PG187 CLUSTER'
sys.path.insert(0, str(ROOT))


class LabRejected(RuntimeError):
    """Static errors only: never attach driver messages, SQL, hashes or inputs."""


def require(condition):
    if not condition:
        raise LabRejected('LAB_ISOLATION_REJECTED')


@dataclass(frozen=True, repr=False)
class LabConfig:
    token: str
    host: str
    port: int
    data_directory: Path
    system_identifier: str

    @property
    def database(self): return 'retail_pg187_lab_' + self.token

    @property
    def owner(self): return 'pg187_owner_' + self.token

    @property
    def cluster_name(self): return 'retail-pg187-lab-' + self.token

    @property
    def runtime(self): return 'pg187_read_' + self.token

    @property
    def bootstrap(self): return 'pg187_boot_' + self.token


def validate_config(data, *, temp_root=None):
    """Validate non-secret approval metadata; accept no libpq options/credentials."""
    require(type(data) is dict and set(data) == {
        'format', 'token', 'host', 'port', 'data_directory', 'system_identifier'})
    require(data['format'] == 'retail-pg187-disposable-v1')
    require(type(data['token']) is str and re.fullmatch('[a-f0-9]{32}', data['token']) is not None)
    require(type(data['host']) is str and data['host'] in ('127.0.0.1', '::1'))
    require(type(data['port']) is int and 49152 <= data['port'] <= 65535)
    require(type(data['system_identifier']) is str
            and re.fullmatch('[1-9][0-9]{0,19}', data['system_identifier']) is not None)
    require(type(data['data_directory']) is str)
    directory = Path(data['data_directory'])
    parent = Path(temp_root or tempfile.gettempdir()).resolve()
    expected = parent / ('retail-pg187-lab-' + data['token']) / 'data'
    require(directory.is_absolute() and directory == expected)
    # Resolve and inspect every path component; reject junction/symlink redirection.
    for item in (directory, directory.parent):
        require(not item.is_symlink())
        if item.exists():
            require(not (getattr(item.lstat(), 'st_file_attributes', 0) & 0x400))
    require(directory.resolve() == expected and not directory.is_relative_to(ROOT))
    return LabConfig(data['token'], data['host'], data['port'], directory,
                     data['system_identifier'])


def load_config(path):
    """Read only an externally prepared manifest; never create an approval marker."""
    try:
        path = Path(path)
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 8192)
        def unique(pairs):
            result = {}
            for key, value in pairs:
                require(key not in result)
                result[key] = value
            return result
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)
        config = validate_config(data)
        require(path.resolve() == config.data_directory.parent / 'approval.json')
        require((config.data_directory / 'PG_VERSION').read_text().strip() == '18')
        # Never infer readiness or start a cluster; an operator must already have done so.
        pid = (config.data_directory / 'postmaster.pid').read_text().splitlines()
        require(len(pid) >= 6 and pid[0].isdigit() and int(pid[0]) > 0)
        require(Path(pid[1]).resolve() == config.data_directory and pid[3] == str(config.port))
        require(pid[5] in ('127.0.0.1', '::1', '127.0.0.1,::1', '::1,127.0.0.1'))
        return config
    except Exception:
        raise LabRejected('LAB_CONFIG_UNAVAILABLE_OR_REJECTED') from None


@contextmanager
def connect_lab(config, password):
    """Only call after explicit execution approval; first transaction is READ ONLY."""
    import psycopg
    from psycopg.rows import dict_row
    db = None
    try:
        # Revalidate immutable configuration, including path redirection, on every connection.
        checked = load_config(config.data_directory.parent / 'approval.json')
        require(checked == config)
        require(type(password) is str and bool(password))
        clean = {k:v for k,v in os.environ.items() if not k.startswith('PG')}
        with patch.dict(os.environ, clean, clear=True):
            db = psycopg.connect(host=config.host, hostaddr=config.host, port=config.port,
                dbname=config.database, user=config.owner, password=password,
                passfile=str(config.data_directory.parent / 'unused-passfile'),
                service='', sslmode='disable', gssencmode='disable', connect_timeout=5,
                options='-c default_transaction_read_only=on -c statement_timeout=10000 '
                        '-c lock_timeout=3000 -c transaction_timeout=30000 '
                        '-c idle_in_transaction_session_timeout=15000',
                autocommit=True, row_factory=dict_row)
        db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        identity = db.execute("""SELECT current_database() AS db, current_user AS role,
            session_user AS login, current_setting('server_version_num') AS version,
            current_setting('data_directory') AS directory,
            current_setting('cluster_name') AS cluster,
            current_setting('transaction_read_only') AS readonly,
            inet_server_addr()::text AS address, inet_server_port() AS port,
            (SELECT system_identifier::text FROM pg_control_system()) AS system_id""").fetchone()
        require(identity is not None and identity['db'] == config.database
                and identity['role'] == config.owner and identity['login'] == config.owner
                and identity['version'] == '180007' and identity['cluster'] == config.cluster_name
                and Path(identity['directory']).resolve() == config.data_directory
                and identity['readonly'] == 'on' and identity['address'] == config.host
                and identity['port'] == config.port and identity['system_id'] == config.system_identifier)
        db.rollback()
        yield db
    except LabRejected:
        raise
    except Exception:
        raise LabRejected('LAB_OPERATION_FAILED') from None
    finally:
        if db is not None:
            db.close()


def verify_fresh_cluster(db, config):
    """Reject an existing application cluster BEFORE schema/role/fixture writes."""
    require({r['datname'] for r in db.execute('SELECT datname FROM pg_database').fetchall()}
            == {'postgres', 'template0', 'template1', config.database})
    require({r['rolname'] for r in db.execute(
        "SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'").fetchall()} == {config.owner})
    require(db.execute("SELECT count(*) AS n FROM pg_class WHERE relnamespace='public'::regnamespace").fetchone()['n'] == 0)
    require(db.execute("SELECT count(*) AS n FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname NOT IN ('public','information_schema')").fetchone()['n'] == 0)
    require(db.execute("SELECT count(*) AS n FROM pg_extension WHERE extname<>'plpgsql'").fetchone()['n'] == 0)
    require(db.execute('SELECT count(*) AS n FROM pg_foreign_server').fetchone()['n'] == 0)
    require(db.execute('SELECT count(*) AS n FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND datname IS NOT NULL').fetchone()['n'] == 0)


class SanitizedResult(unittest.TextTestResult):
    def addError(self, test, err):
        super().addError(test, (LabRejected, LabRejected('LAB_TEST_ERROR'), None))

    def addFailure(self, test, err):
        super().addFailure(test, (LabRejected, LabRejected('LAB_TEST_FAILED'), None))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check-config', action='store_true')
    mode.add_argument('--execute', action='store_true')
    args = parser.parse_args(argv)
    if args.manifest is None:
        print('LAB_SKIPPED_NO_APPROVED_ENVIRONMENT')
        return 0 if args.check_config else 1
    try:
        config = load_config(args.manifest)
        if args.check_config:
            print('LAB_LOCAL_CONFIG_VALIDATED_NO_CONNECTION')
            return 0
        require(sys.stdin.isatty() and sys.stdout.isatty())
        require(input('Type '+CONFIRMATION+' to approve this isolated test run: ') == CONFIRMATION)
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            password = getpass('Disposable cluster owner password (hidden): ')
        from backend.test_pg187_integration import PG187IntegrationTests
        # Set only in this process; never .env, global production configuration or credentials.
        PG187IntegrationTests.lab = (config, password)
        try:
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(PG187IntegrationTests)
            result = unittest.TextTestRunner(resultclass=SanitizedResult, failfast=True).run(suite)
            return 0 if result.wasSuccessful() else 1
        finally:
            PG187IntegrationTests.lab = None
    except (Exception, KeyboardInterrupt):
        print('LAB_STOPPED_NO_RETRY')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
