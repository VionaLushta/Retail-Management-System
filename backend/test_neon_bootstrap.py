"""Synthetic offline tests only. Driver is blocked before every test.

No protected artifacts are opened, no credential files are created, and no
PostgreSQL or other network connections are used by this module.
"""
from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from . import bootstrap_neon_admin as bootstrap

HOST = 'ep-offline-fixture.us-east-2.aws.neon.tech'
DB_PASSWORD = 'SYNTHETIC_DATABASE_PASSWORD_' + 'x' * 40
APP_PASSWORD = 'SYNTHETIC_APPLICATION_PASSWORD!'
ENCODED = '$argon2id$SYNTHETIC_HASH_MARKER'
CA = Path('offline-only-ca.pem').resolve()


def target():
    return dict(host=HOST, port=5432, dbname='neondb', user=bootstrap.BOOTSTRAP_ROLE,
                password=DB_PASSWORD, sslmode='verify-full', sslrootcert=str(CA), connect_timeout=5)


def schema_columns():
    definitions = [('user_id', 'bigint', None), ('first_name', 'character varying', 100),
                   ('last_name', 'character varying', 100), ('email', 'character varying', 255),
                   ('password_hash', 'text', None), ('role', 'character varying', 30),
                   ('is_active', 'boolean', None), ('created_at', 'timestamp with time zone', None)]
    return [dict(column_name=name, data_type=kind, character_maximum_length=size,
                 is_nullable='NO', column_default={'created_at': 'now()', 'is_active': 'true',
                 'role': "'customer'::character varying"}.get(name),
                 is_identity='YES' if name == 'user_id' else 'NO',
                 identity_generation='ALWAYS' if name == 'user_id' else None)
            for name, kind, size in definitions]


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class FixtureConnection:
    """SQL-dispatch fixture, not a PostgreSQL emulator or live write harness."""
    def __init__(self):
        self.pgconn = MagicMock(ssl_in_use=True)
        self.identity = dict(db='neondb', role=bootstrap.BOOTSTRAP_ROLE, login=bootstrap.BOOTSTRAP_ROLE)
        self.flags = dict.fromkeys(('rolsuper', 'rolcreatedb', 'rolcreaterole', 'rolreplication',
                                   'rolbypassrls', 'rolinherit', 'no_login', 'bad_limit', 'bad_expiry'), False)
        self.relationships = [dict(member='neondb_owner', granted_role=bootstrap.BOOTSTRAP_ROLE,
                                   admin_option=True, inherit_option=False, set_option=False)]
        self.checks = dict.fromkeys(('role_access', 'owns_objects', 'missing_connect', 'database_create',
                                    'missing_usage', 'schema_create', 'other_schema', 'sequences',
                                    'custom_functions', 'other_grants'), False)
        self.relations = [dict(nspname='public', relname='users', table_read=True, column_read=True,
                               table_write=False, column_write=True),
                          dict(nspname='public', relname='products', table_read=False, column_read=False,
                               table_write=False, column_write=False)]
        self.column_access = [dict(attname=r['column_name'], insert_allowed=r['column_name'] in bootstrap.INSERT_COLUMNS,
                                   forbidden=False) for r in schema_columns()]
        self.columns = schema_columns()
        self.unsafe = dict(relrowsecurity=False, relforcerowsecurity=False, triggers=False, rules=False,
                           missing_primary_key=False, missing_email_unique=False)
        self.grant_options = 0
        self.counts = [0, 0]
        self.records = []
        self.statements = []
        self.events = []
        self.commit_calls = 0
        self.rollback_calls = 0
        self.closed = False
        self.fail_on = None
        self.commit_error = None
        self.rollback_error = None
        self.close_error = None
        self.mutate_record = None
        self.insert_result = {'user_id': 1}

    def execute(self, query, params=None):
        self.statements.append((query, params))
        self.events.append(query.split()[0])
        if self.fail_on and self.fail_on in query:
            raise psycopg.OperationalError(DB_PASSWORD + APP_PASSWORD)
        if query.startswith(('BEGIN ', 'SET ')):
            return Rows([])
        if query.startswith('SELECT current_database()'):
            return Rows([self.identity])
        if 'NOT rolcanlogin AS no_login' in query:
            return Rows([self.flags])
        if 'pg_get_userbyid(member)' in query:
            return Rows(copy.deepcopy(self.relationships))
        if 'AS role_access' in query:
            return Rows([self.checks])
        if 'WITH objects AS MATERIALIZED' in query:
            return Rows(copy.deepcopy(self.relations))
        if 'AS insert_allowed' in query:
            return Rows(copy.deepcopy(self.column_access))
        if 'CROSS JOIN LATERAL aclexplode' in query:
            return Rows([{'n': self.grant_options}])
        if 'FROM information_schema.columns' in query:
            return Rows(copy.deepcopy(self.columns))
        if 'SELECT relrowsecurity' in query:
            return Rows([self.unsafe])
        if query == 'SELECT count(*) AS n FROM public.users':
            return Rows([{'n': self.counts.pop(0)}])
        if query.startswith('INSERT INTO public.users'):
            first, last, email, encoded, role, active = params
            record = dict(user_id=1, first_name=first, last_name=last, email=email,
                          password_hash=encoded, role=role, is_active=active)
            if self.mutate_record:
                self.mutate_record(record)
            self.records.append(record)
            return Rows([self.insert_result] if self.insert_result is not None else [])
        if 'SELECT user_id,first_name,last_name,email,password_hash,role,is_active' in query:
            return Rows(copy.deepcopy(self.records))
        raise AssertionError('Unexpected synthetic SQL dispatch.')

    def commit(self):
        self.commit_calls += 1
        self.events.append('COMMIT')
        if self.commit_error:
            raise self.commit_error

    def rollback(self):
        self.rollback_calls += 1
        self.events.append('ROLLBACK')
        if self.rollback_error:
            raise self.rollback_error
        self.records.clear()

    def close(self):
        self.closed = True
        if self.close_error:
            raise self.close_error


class OfflineCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'RETAIL_BOOTSTRAP_DIAGNOSTIC_PATH': ''}))
        # Even standalone unittest invocation cannot accidentally use the driver.
        self.driver = self.enterContext(patch.object(bootstrap.psycopg, 'connect',
            side_effect=AssertionError('Real database connections are forbidden in offline tests.')))
        self.enterContext(patch.object(bootstrap, 'ENDPOINT_SHA256', hashlib.sha256(HOST.encode()).hexdigest()))
        self.enterContext(patch.object(bootstrap, '_ca_path', return_value=CA))
        self.enterContext(patch.object(bootstrap, '_ca_sha256', return_value=bootstrap.CA_SHA256))
        self.enterContext(patch.object(bootstrap.sys.stdin, 'isatty', return_value=True))


class TargetTests(OfflineCase):
    def test_approved_target(self):
        bootstrap.validate_target(target())
        self.driver.assert_not_called()

    def test_endpoint_database_and_role_cannot_be_redirected(self):
        for key, values in {'host': ['127.0.0.1', 'localhost', 'ep-another.aws.neon.tech',
                                     'ep-offline-fixture-pooler.us-east-2.aws.neon.tech', HOST + ',localhost'],
                            'dbname': ['retail_management_db', 'postgres'],
                            'user': ['neondb_owner', 'retail_api_readonly', 'retail_admin_bootstrap']}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(bootstrap.NeonBootstrapError):
                    bootstrap.validate_target(dict(target(), **{key: value}))
        self.driver.assert_not_called()

    def test_tls_ca_password_and_limits_fail_closed(self):
        for key, values in {'port': [5433, '5432,5433'], 'sslmode': ['', 'require', 'verify-ca', 'disable'],
                            'sslrootcert': ['system', 'other-ca.pem'], 'password': ['', 'short', 'x'*40+'\x00'],
                            'connect_timeout': [0, 10, '5', True]}.items():
            for value in values:
                with self.subTest(key=key), self.assertRaises(bootstrap.NeonBootstrapError):
                    bootstrap.validate_target(dict(target(), **{key: value}))
        with patch.object(bootstrap, '_ca_sha256', return_value='changed'):
            with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.validate_target(target())

    def test_unknown_and_missing_fields_are_rejected(self):
        for key in target():
            values = target(); values.pop(key)
            with self.subTest(missing=key), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.validate_target(values)
        for key in ('service', 'hostaddr', 'options', 'passfile', 'dsn', 'autocommit'):
            with self.subTest(extra=key), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.validate_target(dict(target(), **{key: 'unsafe'}))

    def test_libpq_overrides_are_removed_only_in_process_and_restored(self):
        env = dict(PGSERVICE='redirect', PGSERVICEFILE='redirect', PGHOSTADDR='192.0.2.1',
                   PGOPTIONS='unsafe', PGPASSWORD='synthetic', UNRELATED='retained')
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                with bootstrap._without_libpq_environment():
                    self.assertFalse(any(key.startswith('PG') for key in os.environ))
                    self.assertEqual(os.environ['UNRELATED'], 'retained')
                    raise RuntimeError('fixture')
            self.assertEqual(dict(os.environ), env)


class ProfileTests(OfflineCase):
    def profile_fixture(self):
        path = MagicMock()
        path.is_symlink.return_value = False
        path.parent.is_symlink.return_value = False
        path.lstat.return_value.st_file_attributes = 0
        path.parent.lstat.return_value.st_file_attributes = 0
        path.resolve.return_value.is_relative_to.return_value = False
        path.stat.return_value.st_size = 1000
        connection = target(); connection.pop('password')
        self.data = dict(format=bootstrap.PROFILE_FORMAT, connection=connection, password_dpapi='SYNTHETIC_CIPHER')
        path.read_text.side_effect = lambda **kw: json.dumps(self.data)
        self.enterContext(patch.object(bootstrap, '_profile_path', return_value=path))
        self.acl = self.enterContext(patch.object(bootstrap, '_verify_ntfs'))
        self.decrypt = self.enterContext(patch.object(bootstrap, '_decrypt_password', return_value=DB_PASSWORD))
        return path

    def test_profile_is_read_only_and_decrypted_after_acl_check(self):
        path = self.profile_fixture()
        result = bootstrap.load_profile()
        self.assertEqual(result, target())
        self.acl.assert_called_once()
        self.decrypt.assert_called_once_with('SYNTHETIC_CIPHER')
        path.write_text.assert_not_called(); path.mkdir.assert_not_called()
        self.driver.assert_not_called()

    def test_missing_linked_oversized_and_invalid_profiles(self):
        for scenario in ('missing', 'link', 'parent_link', 'junction', 'repository', 'oversized', 'bad_json'):
            with self.subTest(scenario=scenario):
                path = self.profile_fixture()
                if scenario == 'missing': path.stat.side_effect = FileNotFoundError(APP_PASSWORD)
                if scenario == 'link': path.is_symlink.return_value = True
                if scenario == 'parent_link': path.parent.is_symlink.return_value = True
                if scenario == 'junction': path.parent.lstat.return_value.st_file_attributes = bootstrap.stat.FILE_ATTRIBUTE_REPARSE_POINT
                if scenario == 'repository': path.resolve.return_value.is_relative_to.return_value = True
                if scenario == 'oversized': path.stat.return_value.st_size = 65537
                if scenario == 'bad_json': path.read_text.side_effect = ValueError(APP_PASSWORD)
                with self.assertRaises(bootstrap.NeonBootstrapError) as error: bootstrap.load_profile()
                self.assertNotIn(APP_PASSWORD, str(error.exception))
        self.driver.assert_not_called()

    def test_unsafe_profile_content_or_decryption_never_connects(self):
        for scenario in ('format', 'extra', 'plaintext', 'decrypt', 'acl'):
            with self.subTest(scenario=scenario):
                self.profile_fixture()
                if scenario == 'format': self.data['format'] = 'retail-runtime-dpapi-v1'
                if scenario == 'extra': self.data['password'] = DB_PASSWORD
                if scenario == 'plaintext': self.data['connection']['password'] = DB_PASSWORD
                if scenario == 'decrypt': self.decrypt.side_effect = ValueError(DB_PASSWORD)
                if scenario == 'acl': self.acl.side_effect = PermissionError(DB_PASSWORD)
                with self.assertRaises(bootstrap.NeonBootstrapError) as error: bootstrap.load_profile()
                self.assertNotIn(DB_PASSWORD, str(error.exception))
        self.driver.assert_not_called()

    def test_duplicate_json_fields_are_rejected_before_decryption(self):
        path = self.profile_fixture()
        path.read_text.side_effect = None
        path.read_text.return_value = '{"format":"first","format":"second"}'
        with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.load_profile()
        self.decrypt.assert_not_called(); self.driver.assert_not_called()

    def metadata(self):
        rule = dict(sid='operator', type='Allow', rights=2032127)
        return dict(sid='operator', protected=True,
                    directory=dict(owner='operator', rules=[rule.copy()]),
                    file=dict(owner='operator', rules=[rule.copy()]))

    def test_restricted_ntfs_metadata(self):
        with patch.object(bootstrap, '_ntfs_metadata', return_value=self.metadata()): bootstrap._verify_ntfs()

    def test_broad_owner_inheritance_or_access_rules_are_rejected(self):
        for scenario in ('inheritance', 'owner', 'broad', 'deny', 'unreadable'):
            data = self.metadata()
            if scenario == 'inheritance': data['protected'] = False
            if scenario == 'owner': data['file']['owner'] = 'someone_else'
            if scenario == 'broad': data['file']['rules'].append(dict(sid='Everyone', type='Allow', rights=1))
            if scenario == 'deny': data['directory']['rules'][0]['type'] = 'Deny'
            if scenario == 'unreadable': data['file']['rules'][0]['rights'] = 0
            with self.subTest(scenario=scenario), patch.object(bootstrap, '_ntfs_metadata', return_value=data):
                with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap._verify_ntfs()


class PrivilegeTests(OfflineCase):
    def test_exact_privileges_and_schema_pass(self):
        connection = FixtureConnection()
        bootstrap.audit_target(connection); bootstrap.audit_privileges(connection); bootstrap.audit_schema(connection)
        self.assertFalse(any(q.startswith('INSERT') for q, _ in connection.statements))

    def test_tls_and_server_identity_failures(self):
        connection = FixtureConnection(); connection.pgconn.ssl_in_use = False
        with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_target(connection)
        for key in ('db', 'role', 'login'):
            connection = FixtureConnection(); connection.identity[key] = 'unapproved'
            with self.subTest(key=key), self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_target(connection)

    def test_every_elevated_flag_and_activation_failure(self):
        for flag in FixtureConnection().flags:
            connection = FixtureConnection(); connection.flags[flag] = True
            with self.subTest(flag=flag), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)

    def test_creator_membership_is_exact_and_directional(self):
        for scenario in ('missing', 'extra', 'reverse', 'inherit', 'set', 'admin', 'member'):
            connection = FixtureConnection()
            if scenario == 'missing': connection.relationships = []
            if scenario == 'extra': connection.relationships *= 2
            if scenario == 'reverse':
                row = connection.relationships[0]; row['member'], row['granted_role'] = row['granted_role'], row['member']
            if scenario in ('inherit', 'set'): connection.relationships[0][scenario + '_option'] = True
            if scenario == 'admin': connection.relationships[0]['admin_option'] = False
            if scenario == 'member': connection.relationships[0]['member'] = 'other'
            with self.subTest(scenario=scenario), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)

    def test_each_effective_privilege_conflict_is_rejected(self):
        for check in FixtureConnection().checks:
            connection = FixtureConnection(); connection.checks[check] = True
            with self.subTest(check=check), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)

    def test_table_writes_and_unrelated_relation_access_are_rejected(self):
        for key in ('table_read', 'column_read', 'table_write', 'column_write'):
            connection = FixtureConnection(); connection.relations[1][key] = True
            with self.subTest(key=key), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)
        for key, value in (('table_read', False), ('table_write', True)):
            connection = FixtureConnection(); connection.relations[0][key] = value
            with self.subTest(key=key), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)

    def test_exact_insert_columns_and_no_column_update_or_grant_options(self):
        for name in ('user_id', 'created_at', 'first_name'):
            connection = FixtureConnection()
            row = next(x for x in connection.column_access if x['attname'] == name)
            row['insert_allowed'] = not row['insert_allowed']
            with self.subTest(name=name), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_privileges(connection)
        connection = FixtureConnection(); connection.column_access[1]['forbidden'] = True
        with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_privileges(connection)
        connection = FixtureConnection(); connection.grant_options = 1
        with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_privileges(connection)

    def test_schema_drift_identity_defaults_types_nullability_and_side_effects(self):
        mutations = [('user_id', 'identity_generation', 'BY DEFAULT'), ('user_id', 'is_identity', 'NO'),
                     ('created_at', 'column_default', 'unapproved_function()'),
                     ('email', 'character_maximum_length', 100), ('password_hash', 'data_type', 'bytea'),
                     ('first_name', 'is_nullable', 'YES')]
        for name, key, value in mutations:
            connection = FixtureConnection(); next(r for r in connection.columns if r['column_name'] == name)[key] = value
            with self.subTest(name=name, key=key), self.assertRaises(bootstrap.NeonBootstrapError):
                bootstrap.audit_schema(connection)
        connection = FixtureConnection(); connection.columns.pop()
        with self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_schema(connection)
        for key in FixtureConnection().unsafe:
            connection = FixtureConnection(); connection.unsafe[key] = True
            with self.subTest(key=key), self.assertRaises(bootstrap.NeonBootstrapError): bootstrap.audit_schema(connection)

    def test_object_type_checks_are_guarded_in_sql(self):
        connection = FixtureConnection(); bootstrap.audit_privileges(connection)
        checks = next(q for q, _ in connection.statements if 'AS role_access' in q)
        self.assertIn("CASE WHEN relkind='S'", checks)
        self.assertIn('ELSE false END', checks)
        self.assertTrue(any('WITH objects AS MATERIALIZED' in q for q, _ in connection.statements))


class TransactionTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.connection = FixtureConnection()
        self.driver.side_effect = None; self.driver.return_value = self.connection
        self.enterContext(patch.object(bootstrap, 'hash_password', return_value=ENCODED))
        self.verifier = self.enterContext(patch.object(bootstrap, 'verify_password', return_value=True))

    def create(self, **changes):
        args = dict(kwargs=target(), first_name='Synthetic', last_name='Operator', email='synthetic@example.test',
                    password=APP_PASSWORD, confirmation=APP_PASSWORD, execute=True,
                    operation_confirmation=bootstrap.CONFIRMATION)
        args.update(changes)
        return bootstrap.create_first_admin(**args)

    def test_one_bound_insert_after_both_preflights_and_explicit_commit(self):
        self.assertEqual(self.create(), 1)
        inserts = [(q, p) for q, p in self.connection.statements if q.startswith('INSERT')]
        self.assertEqual(len(inserts), 1)
        query, params = inserts[0]
        self.assertEqual(query.count('%s'), 6)
        self.assertNotIn(APP_PASSWORD, query); self.assertNotIn(ENCODED, query)
        self.assertEqual(params[-2:], ('super_admin', True))
        self.assertEqual(self.connection.commit_calls, 1); self.assertTrue(self.connection.closed)
        begins = [q for q, _ in self.connection.statements if q.startswith('BEGIN')]
        self.assertEqual(begins, ['BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY',
                                  'BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE'])
        self.assertEqual(sum(q.startswith('SELECT current_database') for q, _ in self.connection.statements), 2)
        self.assertEqual(sum("SET LOCAL transaction_timeout='30s'" == q for q, _ in self.connection.statements), 2)
        self.assertTrue(self.driver.call_args.kwargs['autocommit'])
        self.assertIn('default_transaction_read_only=on', self.driver.call_args.kwargs['options'])
        self.assertEqual(self.driver.call_args.kwargs['gssencmode'], 'disable')

    def test_execution_confirmation_and_terminal_gates_precede_connection(self):
        for changes in ({'execute':False}, {'execute':1}, {'operation_confirmation':'wrong'},
                        {'kwargs':dict(target(), user='retail_api_readonly')}):
            with self.subTest(changes=list(changes)), self.assertRaises(bootstrap.NeonBootstrapError): self.create(**changes)
        with patch.object(bootstrap.sys.stdin, 'isatty', return_value=False):
            with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.driver.assert_not_called()

    def test_existing_input_policy_and_password_separation_precede_connection(self):
        cases = [{'first_name':''}, {'last_name':' trailing '}, {'email':'bad'},
                 {'password':'short','confirmation':'short'}, {'confirmation':'different'},
                 {'password':'x'*129,'confirmation':'x'*129}, {'password':'x'*12+'\n','confirmation':'x'*12+'\n'},
                 {'password':DB_PASSWORD,'confirmation':DB_PASSWORD}]
        for changes in cases:
            with self.subTest(changes=list(changes)), self.assertRaises(bootstrap.NeonBootstrapError): self.create(**changes)
        self.driver.assert_not_called()

    def test_hash_failure_never_connects(self):
        for outcome in ('wrong-prefix', None):
            with patch.object(bootstrap, 'hash_password', return_value=outcome):
                with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.driver.assert_not_called()

    def test_nonempty_users_at_either_check_prevents_insert(self):
        for counts in ([1], [0, 1]):
            self.connection = FixtureConnection(); self.driver.return_value = self.connection
            self.connection.counts = counts
            with self.subTest(counts=counts), self.assertRaises(bootstrap.NeonBootstrapError): self.create()
            self.assertFalse(any(q.startswith('INSERT') for q, _ in self.connection.statements))
            self.assertEqual(self.connection.commit_calls, 0)

    def test_failed_privilege_audit_does_not_insert(self):
        self.connection.checks['sequences'] = True
        with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.assertFalse(any(q.startswith('INSERT') for q, _ in self.connection.statements))

    def test_privilege_drift_after_readonly_preflight_prevents_insert(self):
        original = self.connection.execute
        def execute(query, params=None):
            result = original(query, params)
            if query == 'BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE':
                self.connection.checks['schema_create'] = True
            return result
        self.connection.execute = execute
        with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.assertFalse(any(q.startswith('INSERT') for q, _ in self.connection.statements))
        self.assertEqual(self.connection.commit_calls, 0)

    def test_insert_failure_is_rolled_back_and_redacted(self):
        self.connection.fail_on = 'INSERT INTO'
        with self.assertRaises(bootstrap.NeonBootstrapError) as error: self.create()
        self.assertNotIn(DB_PASSWORD, str(error.exception)); self.assertNotIn(APP_PASSWORD, str(error.exception))
        self.assertTrue(error.exception.__suppress_context__)
        self.assertEqual(self.connection.commit_calls, 0); self.assertEqual(self.connection.records, [])

    def test_postinsert_field_and_hash_verification_failures_roll_back(self):
        for field, value in [('role','supervisor'), ('is_active',False), ('email','other@example.test'),
                             ('first_name','Other'), ('password_hash','wrong')]:
            self.connection = FixtureConnection(); self.driver.return_value = self.connection
            self.connection.mutate_record = lambda row, key=field, value=value: row.update({key:value})
            with self.subTest(field=field), self.assertRaises(bootstrap.NeonBootstrapError): self.create()
            self.assertEqual(self.connection.commit_calls, 0); self.assertEqual(self.connection.records, [])
        self.connection = FixtureConnection(); self.driver.return_value = self.connection
        self.verifier.return_value = False
        with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.assertEqual(self.connection.commit_calls, 0)

    def test_missing_or_invalid_returned_identity_rolls_back(self):
        for result in (None, {'user_id':0}, {'user_id':'1'}, {'user_id':True}, {'user_id':2}):
            self.connection = FixtureConnection(); self.driver.return_value = self.connection
            self.connection.insert_result = result
            with self.subTest(result=result), self.assertRaises(bootstrap.NeonBootstrapError): self.create()
            self.assertEqual(self.connection.commit_calls, 0)

    def test_more_than_one_stored_row_prevents_commit(self):
        original = self.connection.execute
        def execute(query, params=None):
            result = original(query, params)
            if query.startswith('INSERT'):
                self.connection.records.append(dict(self.connection.records[0], user_id=2))
            return result
        self.connection.execute = execute
        with self.assertRaises(bootstrap.NeonBootstrapError): self.create()
        self.assertEqual(self.connection.commit_calls, 0)
        self.assertEqual(self.connection.records, [])

    def test_uncertain_commit_is_not_retried_or_destructively_reconciled(self):
        self.connection.commit_error = psycopg.OperationalError(DB_PASSWORD)
        with self.assertRaises(bootstrap.CommitOutcomeUnknown) as error: self.create()
        self.assertNotIn(DB_PASSWORD, str(error.exception))
        self.assertEqual(self.connection.commit_calls, 1)
        self.assertEqual(sum(q.startswith('INSERT') for q, _ in self.connection.statements), 1)
        self.assertFalse(any(q.startswith(('DELETE','UPDATE','ALTER','GRANT','REVOKE')) for q, _ in self.connection.statements))
        self.assertTrue(self.connection.closed)

    def test_connection_cleanup_failure_does_not_mask_confirmed_commit(self):
        self.connection.close_error = RuntimeError(DB_PASSWORD)
        self.assertEqual(self.create(), 1)
        self.assertEqual(self.connection.commit_calls, 1)

    def test_connection_and_rollback_failures_are_static(self):
        self.driver.side_effect = psycopg.OperationalError(DB_PASSWORD)
        with self.assertRaises(bootstrap.NeonBootstrapError) as error: self.create()
        self.assertNotIn(DB_PASSWORD, str(error.exception))
        self.driver.side_effect = None
        self.connection.fail_on = 'SELECT current_database'
        self.connection.rollback_error = RuntimeError(DB_PASSWORD)
        with self.assertRaises(bootstrap.NeonBootstrapError) as error: self.create()
        self.assertNotIn(DB_PASSWORD, str(error.exception)); self.assertTrue(self.connection.closed)

    def test_serialization_failure_and_interrupt_never_retry(self):
        for error in (psycopg.errors.SerializationFailure(DB_PASSWORD), KeyboardInterrupt()):
            self.connection = FixtureConnection(); self.driver.return_value = self.connection
            original = self.connection.execute
            def execute(query, params=None):
                if query.startswith('INSERT'): raise error
                return original(query, params)
            self.connection.execute = execute
            with self.subTest(kind=type(error).__name__), self.assertRaises(bootstrap.NeonBootstrapError): self.create()
            self.assertEqual(self.connection.commit_calls, 0)


class CLITests(OfflineCase):
    def test_no_execute_help_and_unrecognized_arguments_do_not_load_profile(self):
        with patch.object(bootstrap, 'load_profile') as profile, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(bootstrap.run_cli([]), 1)
            self.assertEqual(bootstrap.run_cli(['--password', APP_PASSWORD]), 1)
            with self.assertRaises(SystemExit) as error: bootstrap.main(['--help'])
            self.assertEqual(error.exception.code, 0)
        self.assertNotIn(APP_PASSWORD, output.getvalue()); profile.assert_not_called(); self.driver.assert_not_called()

    def test_noninteractive_execution_is_refused(self):
        with patch.object(bootstrap.sys.stdin, 'isatty', return_value=False), patch.object(bootstrap, 'load_profile') as profile:
            with redirect_stdout(io.StringIO()): self.assertEqual(bootstrap.run_cli(['--execute']), 1)
        profile.assert_not_called(); self.driver.assert_not_called()

    def cli_context(self, outcome=1):
        self.enterContext(patch.object(bootstrap, 'load_profile', return_value=target()))
        self.enterContext(patch('builtins.input', side_effect=['Synthetic','Operator','synthetic@example.test',bootstrap.CONFIRMATION]))
        self.hidden = self.enterContext(patch.object(bootstrap, 'getpass', side_effect=[APP_PASSWORD,APP_PASSWORD]))
        def success(*args, diagnostics, **kwargs):
            diagnostics.connection_attempted = diagnostics.insert_attempted = diagnostics.commit_attempted = True
            diagnostics.commit_acknowledged = True
            diagnostics.succeeded()
            return outcome
        self.creator = self.enterContext(patch.object(bootstrap, 'create_first_admin', side_effect=success))

    def test_hidden_passwords_and_named_confirmation_are_forwarded_without_output(self):
        self.cli_context()
        with redirect_stdout(io.StringIO()) as output, patch.object(bootstrap.sys.stdout, 'isatty', return_value=True):
            self.assertEqual(bootstrap.run_cli(['--execute']), 0)
        self.assertEqual(self.hidden.call_count, 2)
        self.assertTrue(self.creator.call_args.kwargs['execute'])
        self.assertEqual(self.creator.call_args.kwargs['operation_confirmation'], bootstrap.CONFIRMATION)
        self.assertEqual(self.creator.call_args.kwargs['diagnostics'].record()['code'], 'BOOTSTRAP_SUCCEEDED')
        for secret in (APP_PASSWORD,DB_PASSWORD,ENCODED): self.assertNotIn(secret, output.getvalue())
        self.driver.assert_not_called()

    def test_getpass_fallback_is_fatal_and_redacted(self):
        self.cli_context(); self.hidden.side_effect = bootstrap.GetPassWarning(APP_PASSWORD)
        with redirect_stdout(io.StringIO()) as output, patch.object(bootstrap.sys.stdout, 'isatty', return_value=True):
            self.assertEqual(bootstrap.run_cli(['--execute']), 1)
        self.creator.assert_not_called(); self.assertNotIn(APP_PASSWORD, output.getvalue())

    def test_unknown_commit_exit_status_and_redaction(self):
        self.cli_context(); self.creator.side_effect = bootstrap.CommitOutcomeUnknown(DB_PASSWORD)
        with redirect_stdout(io.StringIO()) as output, patch.object(bootstrap.sys.stdout, 'isatty', return_value=True):
            self.assertEqual(bootstrap.run_cli(['--execute']), 2)
        self.assertIn('Reconcile read-only', output.getvalue()); self.assertNotIn(DB_PASSWORD, output.getvalue())

    def test_original_argon2id_and_input_policy_are_reused(self):
        bootstrap.validate_inputs('Synthetic','Operator','synthetic@example.test',APP_PASSWORD,APP_PASSWORD)
        encoded = bootstrap.hash_password(APP_PASSWORD)
        self.assertTrue(encoded.startswith('$argon2id$'))
        self.assertTrue(bootstrap.verify_password(encoded,APP_PASSWORD))
        self.assertFalse(bootstrap.verify_password(encoded,'wrong'))
        self.driver.assert_not_called()


if __name__ == '__main__':
    unittest.main()
