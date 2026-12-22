"""Offline foundation tests. No target or credentials are read from the machine."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import UndefinedColumn

from .auth import get_current_user, require_permission
from .account_database import account_connection
from .config import ConfigurationError, database_config
from .database import DatabaseAccessError, get_connection, read_only_connection
from .main import app
from .permissions import PERMISSIONS, has_permission
from .test_fixtures import FixtureDB


class ConfigurationTests(unittest.TestCase):
    def test_process_can_disable_account_writer_before_loading_settings(self):
        with patch.dict(os.environ, {'ACCOUNT_WRITES_ENABLED': 'false'}), \
             patch('backend.account_database.account_settings') as settings:
            with self.assertRaises(DatabaseAccessError), account_connection():
                self.fail('Read-only process opened an account writer connection')
        settings.assert_not_called()

    def setUp(self):
        from . import neon_runtime
        self.enterContext(patch.object(neon_runtime, '_required', False))
        self.loader = self.enterContext(patch.object(neon_runtime, 'load_runtime_config', return_value=dict(
            host='ep-fixture.us-east-2.aws.neon.tech', port=5432, dbname='neondb',
            user='retail_api_readonly', password='synthetic-password',
            sslmode='verify-full', sslrootcert='system')))
        self.enterContext(patch.object(neon_runtime, 'verify_session'))

    def local(self):
        return dict(PGDATABASE='retail_management_db', API_PGUSER='fixture_reader',
                    API_PGPASSWORD='synthetic-password')

    def neon(self):
        return dict(DB_ENV='neon_development', NEON_PGHOST='ep-fixture.us-east-2.aws.neon.tech',
                    NEON_PGDATABASE='neondb', NEON_API_PGUSER='retail_api_readonly',
                    NEON_PGSSLMODE='verify-full',
                    NEON_PGSSLROOTCERT='system')

    def test_local_defaults_and_configurable_database(self):
        env = self.local()
        config = database_config(env)
        self.assertEqual(config.profile, 'local')
        self.assertEqual(config.kwargs['host'], '127.0.0.1')
        self.assertEqual(config.kwargs['dbname'], 'retail_management_db')
        env['PGDATABASE'] = 'isolated_fixture'
        self.assertEqual(database_config(env).kwargs['dbname'], 'isolated_fixture')

    def test_local_legacy_credentials_and_no_partial_pair_fallback(self):
        env = dict(PGDATABASE='fixture', PGUSER='reader', PGPASSWORD='synthetic')
        self.assertEqual(database_config(env).kwargs['user'], 'reader')
        env['API_PGUSER'] = 'other'
        with self.assertRaises(ConfigurationError): database_config(env)

    def test_neon_settings_are_separate_and_verified(self):
        env = dict(self.local(), **self.neon())
        config = database_config(env)
        self.assertEqual(config.kwargs['dbname'], 'neondb')
        self.assertEqual(config.kwargs['sslmode'], 'verify-full')
        self.assertEqual(config.kwargs['sslrootcert'], 'system')
        self.assertEqual(config.kwargs['host'], env['NEON_PGHOST'])
        self.assertEqual(config.kwargs['user'], 'retail_api_readonly')
        self.assertNotIn('synthetic-password', repr(config))
        for key in ('NEON_PGDATABASE', 'NEON_API_PGUSER', 'NEON_PGHOST'):
            with self.subTest(key=key):
                incomplete = env.copy(); incomplete.pop(key)
                self.assertEqual(database_config(incomplete).kwargs['user'], 'retail_api_readonly')

    def test_neon_rejects_tls_downgrade_and_missing_trust(self):
        for mode in ('require', 'prefer', 'verify-ca', 'disable'):
            with self.subTest(mode=mode), self.assertRaises(ConfigurationError):
                database_config(dict(self.neon(), NEON_PGSSLMODE=mode))
        self.assertEqual(database_config(dict(self.neon(), NEON_PGSSLMODE='')).kwargs['sslmode'], 'verify-full')
        self.assertEqual(database_config(dict(self.neon(), NEON_PGSSLROOTCERT='')).kwargs['sslrootcert'], 'system')
        with self.assertRaises(ConfigurationError):
            database_config(dict(self.neon(), NEON_API_PGPASSWORD='plaintext-forbidden'))

    def test_cross_target_and_malformed_configuration_refused(self):
        for changes in ({'PGHOST':'ep-fixture.aws.neon.tech'}, {'PGHOST':'192.0.2.1'},
                        {'DB_ENV':'production'}, {'APP_ENV':'production'},
                        {'PGDATABASE':''}, {'PGDATABASE':'fixture password=secret'},
                        {'PGPORT':'0'}, {'PGPORT':'65536'}, {'PGPORT':'abc'},
                        {'PGSSLMODE':'invalid'}, {'PGSERVICE':'redirect'},
                        {'PGHOSTADDR':'192.0.2.1'}, {'PGOPTIONS':'unsafe'}):
            with self.subTest(changes=changes), self.assertRaises(ConfigurationError):
                database_config(dict(self.local(), **changes))
        for host in ('127.0.0.1', 'evil.example', 'ep-x.neon.tech.evil.example',
                     'ep-x.neon.tech,localhost', 'postgresql://ep-x.neon.tech',
                     '-invalid.neon.tech', 'invalid-.neon.tech'):
            with self.subTest(host=host), self.assertRaises(ConfigurationError):
                database_config(dict(self.neon(), NEON_PGHOST=host))

    def test_invalid_target_fails_before_driver_and_errors_are_static(self):
        env = dict(self.neon(), NEON_PGHOST='SECRET_MARKER')
        with patch.dict(os.environ, env, clear=True), patch('backend.database.psycopg.connect') as connect:
            with self.assertRaises(ConfigurationError) as error:
                next(read_only_connection())
            connect.assert_not_called()
            self.assertNotIn('SECRET_MARKER', str(error.exception))

    def test_connection_keeps_read_only_guards_for_both_profiles(self):
        for env in (self.local(), self.neon()):
            with self.subTest(profile=env.get('DB_ENV', 'local')):
                with patch.dict(os.environ, env, clear=True), patch('backend.database.psycopg.connect') as connect:
                    with contextmanager(read_only_connection)(verify_privileges=False):
                        pass
                    self.assertTrue(connect.call_args.kwargs['options'].startswith('-c default_transaction_read_only=on'))
                    if env.get('DB_ENV') == 'neon_development':
                        self.assertIn('transaction_timeout=30000', connect.call_args.kwargs['options'])
                    self.assertEqual(connect.call_args.kwargs['connect_timeout'], 5)
                    db = connect.return_value.__enter__.return_value
                    self.assertIn('READ ONLY', db.execute.call_args_list[0].args[0])


class PermissionTests(unittest.TestCase):
    def test_openapi_snapshot_matches_current_contract(self):
        snapshot = Path(__file__).resolve().parents[1] / 'docs' / 'openapi.json'
        self.assertEqual(json.loads(snapshot.read_text()), app.openapi())

    def test_readiness_checks_schema_and_reports_only_sanitized_status(self):
        connection = MagicMock()
        client = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))

        def read_only_fixture():
            yield connection

        with patch('backend.main.read_only_connection', read_only_fixture):
            response = client.get('/api/ready')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ready'})
        self.assertIn('LIMIT 0', connection.execute.call_args.args[0])

        for failure in (ConfigurationError('private config'), UndefinedColumn('private schema')):
            with self.subTest(error=type(failure).__name__):
                connection.execute.side_effect = failure
                with patch('backend.main.read_only_connection', read_only_fixture):
                    response = client.get('/api/ready')
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()['error']['code'], 'database_unavailable')
                self.assertNotIn('private', response.text)

    def test_approved_matrix_and_default_deny(self):
        for resource in ('products', 'customers', 'invoices', 'payments', 'users'):
            for action in ('read', 'create', 'update', 'delete'):
                permission = f'{resource}:{action}'
                self.assertTrue(has_permission('super_admin', permission))
                self.assertEqual(has_permission('supervisor', permission),
                                 action == 'read' and resource != 'users')
                self.assertEqual(has_permission('payment_admin', permission),
                                 resource == 'payments' or (resource == 'invoices' and action == 'read'))
        self.assertTrue(has_permission('supervisor', 'reports:read'))
        for role in ('unknown', '', 'customer'):
            self.assertFalse(has_permission(role, 'users:update'))
        self.assertFalse(has_permission('super_admin', 'unknown:write'))
        with self.assertRaises(TypeError): PERMISSIONS['supervisor'] = frozenset()

    def test_permission_dependency_rejects_unapproved_writes(self):
        for role in ('supervisor', 'payment_admin', 'customer', 'unknown'):
            for resource in ('products', 'customers', 'invoices', 'users'):
                for action in ('create', 'update', 'delete'):
                    with self.subTest(role=role, resource=resource, action=action):
                        with self.assertRaises(HTTPException) as error:
                            require_permission(f'{resource}:{action}')(user={'role':role})
                        self.assertEqual(error.exception.status_code, 403)

    def test_invoice_pii_is_not_fetched_or_returned_for_payment_admin(self):
        db = FixtureDB()
        self.addCleanup(db.close)
        user = {'role':'payment_admin'}
        app.dependency_overrides[get_current_user] = lambda: user
        probe = MagicMock(wraps=db)
        app.dependency_overrides[get_connection] = lambda: probe
        try:
            with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
                for url in ('/api/invoices', '/api/invoices/1'):
                    probe.reset_mock()
                    response = client.get(url)
                    self.assertEqual(response.status_code, 200)
                    rows = response.json()['items'] if url == '/api/invoices' else [response.json()]
                    self.assertTrue(rows)
                    self.assertTrue(all(row['customer'] is None for row in rows))
                    self.assertTrue(all('customer_id' not in row for row in rows))
                    self.assertFalse(any('FROM public.customers' in str(call.args[0])
                                         for call in probe.execute.call_args_list))
                for url in ('/api/products', '/api/products/1', '/api/customers', '/api/customers/1'):
                    self.assertEqual(client.get(url).status_code, 403)
                for role in ('super_admin', 'supervisor'):
                    user['role'] = role
                    self.assertEqual(client.get('/api/invoices/1').json()['customer']['customer_id'], 1)
                # Payment Admin keeps its existing invoice-only access.
                self.assertEqual(client.post('/api/customers', json={}).status_code, 403)
                self.assertEqual(client.patch('/api/customers/1', json={}).status_code, 403)
                for resource in ('invoices',):
                    self.assertEqual(client.post('/api/' + resource).status_code, 405)
                    for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                        self.assertEqual(client.request(method, '/api/' + resource + '/1').status_code, 405)
                self.assertEqual(client.post('/api/products', json={}).status_code, 403)
                self.assertEqual(client.patch('/api/products/1', json={}).status_code, 403)
                self.assertEqual(client.patch('/api/inventory/1', json={
                    'expected_quantity': 0, 'stock_quantity': 1,
                }).status_code, 403)
        finally:
            app.dependency_overrides.clear()
