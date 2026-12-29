"""Transactional in-memory account tests; no Neon artifacts, SMTP or live DB."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3
from threading import RLock
import unittest
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation

from . import auth, accounts, email_service, neon_runtime
from .main import app


class Rows:
    def __init__(self, cursor): self.cursor = cursor
    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row else None
    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]


class MemoryAccounts:
    def __init__(self, encoded):
        self.connection = sqlite3.connect(':memory:', check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = RLock()
        self.connection.executescript('''
            CREATE TABLE users(user_id INTEGER PRIMARY KEY,first_name TEXT,last_name TEXT,
                email TEXT UNIQUE,password_hash TEXT,role TEXT,is_active BOOLEAN,
                credential_version INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE password_reset_tokens(token_hash TEXT PRIMARY KEY,user_id INTEGER,
                credential_version INTEGER,created_at TEXT,expires_at TEXT,consumed_at TEXT);
        ''')
        for uid, role in enumerate(('super_admin','supervisor','payment_admin','customer','logistics_manager','courier'), 100):
            self.connection.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (uid,'Synthetic','User',role+'@example.test',encoded,role,True,0))
        self.connection.commit()

    def execute(self, sql, params=()):
        sql = sql if isinstance(sql, str) else sql.as_string()
        if 'pg_advisory_xact_lock' in sql:
            return None
        if 'set_config(' in sql:
            return None
        sql = sql.replace('"public".', '').replace('public.', '').replace(' ILIKE ', ' LIKE ')
        sql = sql.replace(' FOR UPDATE', '').replace('%s','?')
        params = tuple(p.isoformat() if isinstance(p, datetime) else p for p in params)
        try:
            return Rows(self.connection.execute(sql, params))
        except sqlite3.IntegrityError:
            raise UniqueViolation('synthetic unique constraint') from None

    @contextmanager
    def transaction(self):
        with self.lock:
            try:
                yield self
                self.connection.commit()
            except BaseException:
                self.connection.rollback()
                raise


class AccountTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = 'Synthetic-Current-Password!'
        cls.new_password = 'Synthetic-New-Password!'
        cls.encoded = auth.hash_password(cls.password)

    def setUp(self):
        self.db = MemoryAccounts(self.encoded)
        self.addCleanup(self.db.connection.close)
        self.enterContext(patch.object(neon_runtime, '_required', False))
        self.enterContext(patch.dict('os.environ', {'DB_ENV':'local', 'APP_ENV':'test'}))
        self.enterContext(patch.object(accounts, 'account_connection', self.db.transaction))
        self.enterContext(patch.object(accounts, 'account_settings', return_value={'FRONTEND_URL':'http://127.0.0.1:5173'}))
        self.enterContext(patch.object(auth, 'user_by_email', side_effect=lambda email:
            self.db.execute('SELECT * FROM users WHERE email=%s',(email,)).fetchone()))
        self.enterContext(patch.object(auth, 'user_by_id', side_effect=lambda uid:
            self.db.execute('SELECT * FROM users WHERE user_id=%s',(uid,)).fetchone()))
        self.mail = Mock(side_effect=self.assert_committed)
        self.enterContext(patch.object(accounts, 'notify_account_event', self.mail))
        self.enterContext(patch.object(auth, 'notify_account_event', self.mail))
        self.reset_mail = self.enterContext(patch.object(accounts, 'notify_reset_link', side_effect=self.assert_committed))
        # Catch accidental external side effects, including future test regressions.
        self.enterContext(patch.object(email_service.smtplib, 'SMTP', side_effect=AssertionError('Real SMTP forbidden')))
        self.enterContext(patch('psycopg.connect', side_effect=AssertionError('Real database forbidden')))
        with auth.lock:
            auth.sessions.clear(); auth.session_versions.clear(); auth.attempts.clear()
        with accounts.rate_lock:
            accounts.account_attempts.clear()
        self.client = self.enterContext(TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50101)))

    def assert_committed(self, *args, **kwargs):
        self.assertFalse(self.db.connection.in_transaction, 'Email must be scheduled after commit')
        return True

    def login(self, role='customer', password=None):
        return self.client.post('/api/auth/login',json={
            'email':role+'@example.test', 'password':password or self.password})

    def request_reset(self, email='customer@example.test'):
        response = self.client.post('/api/auth/forgot-password',json={'email':email})
        self.assertEqual(response.status_code,202)
        return self.reset_mail.call_args.args[1].split('#token=',1)[1]

    def reset(self, token, password=None):
        return self.client.post('/api/auth/reset-password',json={
            'token':token,'new_password':password or self.new_password})

    def test_team_read_and_write_require_administrator_and_persist(self):
        from .database import get_connection
        collection = '/api/auth/accounts'
        target = f'{collection}/101'
        updated = dict(first_name='Updated', last_name='User', email='supervisor@example.test',
                       role='payment_admin', is_active=True)
        with patch.dict(app.dependency_overrides, {get_connection: lambda: self.db}), \
             patch.object(accounts, 'require_team_grants'):
            self.assertEqual(self.client.get(collection).status_code, 401)
            self.assertEqual(self.login('supervisor').status_code, 200)
            self.assertEqual(self.client.get(collection).status_code, 403)
            self.assertEqual(self.client.patch(target, json=updated).status_code, 403)
            self.assertEqual(self.client.delete(target).status_code, 403)
            self.assertEqual(self.login('super_admin').status_code, 200)
            query = dict(sort='email', direction='desc', page_size=1)
            first_response = self.client.get(collection, params=query)
            second_response = self.client.get(collection, params={**query, 'page':2})
            self.assertEqual(first_response.status_code, 200, first_response.text)
            self.assertEqual(second_response.status_code, 200, second_response.text)
            first, second = first_response.json(), second_response.json()
            self.assertEqual(first['total'], 6)
            self.assertEqual([first['items'][0]['user_id'], second['items'][0]['user_id']], [101, 100])
            self.assertNotIn('password_hash', first['items'][0])
            self.assertEqual(self.client.get(collection, params={'sort':'password_hash'}).status_code, 422)
            self.assertEqual(self.client.delete(f'{collection}/100').status_code, 409)
            self.assertEqual(self.client.patch(target, json=updated).status_code, 200)
            self.assertEqual(self.client.delete(target).status_code, 204)
            inactive = self.client.get(collection, params={'status':'inactive', 'search':'supervisor'}).json()
            self.assertEqual(inactive['items'][0]['role'], 'payment_admin')
            self.assertFalse(inactive['items'][0]['is_active'])
            self.assertEqual(self.client.patch(target, json=updated).status_code, 200)

    def test_registration_commits_customer_and_one_welcome(self):
        body=dict(first_name='Test',last_name='New',email='new@example.test',password=self.password)
        response=self.client.post('/api/auth/register',json=body)
        self.assertEqual(response.status_code,201,response.text)
        self.assertEqual(response.json()['role'],'customer')
        self.assertNotIn('password', response.text)
        user=self.db.execute('SELECT * FROM users WHERE email=%s',(body['email'],)).fetchone()
        self.assertTrue(auth.verify_password(user['password_hash'],self.password))
        self.mail.assert_called_once_with({'email':body['email'],'role':'customer'},'registered')
        self.assertEqual(self.client.post('/api/auth/register',json=body).status_code,409)
        self.assertEqual(self.mail.call_count,1)

    def test_public_registration_rejects_all_staff_roles(self):
        for role in ('super_admin', 'supervisor', 'payment_admin', 'logistics_manager', 'courier'):
            with self.subTest(role=role):
                body = dict(first_name='Test', last_name='New', email='public@example.test',
                            password=self.password, role=role)
                self.assertEqual(self.client.post('/api/auth/register', json=body).status_code, 422)
        self.assertIsNone(self.db.execute('SELECT * FROM users WHERE email=%s',
                                          ('public@example.test',)).fetchone())
        self.mail.assert_not_called()

    def test_staff_creation_requires_superadmin_and_notifies_each_assignable_role(self):
        body=dict(first_name='Test',last_name='New',email='staff@example.test',password=self.password,role='supervisor')
        self.assertEqual(self.client.post('/api/auth/accounts',json=body).status_code,401)
        self.assertEqual(self.login('supervisor').status_code,200)
        self.assertEqual(self.client.post('/api/auth/accounts',json=body).status_code,403)
        self.assertEqual(self.login('super_admin').status_code,200)
        self.mail.reset_mock()
        self.assertEqual(self.client.post('/api/auth/accounts', json=dict(body, role='payment_admin')).status_code, 422)
        for role in ('super_admin', 'supervisor', 'customer'):
            body.update(email='new-'+role+'@example.test',role=role)
            response=self.client.post('/api/auth/accounts',json=body)
            self.assertEqual(response.status_code,201,response.text)
            self.assertEqual(self.mail.call_args.args,({'email':body['email'],'role':role},'registered'))
        self.assertEqual(self.mail.call_count,3)

    def test_all_roles_get_exactly_one_email_per_credential_login(self):
        if 'expense_manager' in auth.ROLES:
            self.db.connection.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',
                (999, 'Synthetic', 'User', 'expense_manager@example.test', self.encoded,
                 'expense_manager', True, 0))
            self.db.connection.commit()
        for role in auth.ROLES:
            self.assertEqual(self.login(role).status_code,200)
            self.assertEqual(self.mail.call_args.args,({'email':role+'@example.test','role':role},'login'))
            self.assertEqual(self.client.get('/api/auth/me').status_code,200)
            self.assertEqual(self.login(role,password='wrong').status_code,401)
        self.assertEqual(self.mail.call_count, len(email_service.ENABLED_ROLES))

    def test_credential_login_uses_gmail_template_and_survives_smtp_failure(self):
        with patch.object(auth, 'notify_account_event', email_service.notify_account_event), \
                patch.object(email_service, 'dotenv_values', return_value={
                    'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
                    'SMTP_APP_PASSWORD': 'synthetic-password',
                }), patch.object(email_service.smtplib, 'SMTP') as smtp:
            send = smtp.return_value.__enter__.return_value.send_message
            send.return_value = {}
            for index, (role, title) in enumerate([
                ('super_admin', 'Super Admin'), ('supervisor', 'Read-Only Admin'), ('customer', 'Customer'),
            ], start=1):
                self.assertEqual(self.login(role).json()['role'], role)
                message = send.call_args.args[0]
                self.assertEqual(message['To'], f'{role}@example.test')
                self.assertEqual(message['Subject'], f'Retail Studio | {title} sign-in')
                self.assertRegex(message.get_body(preferencelist=('plain',)).get_content(), r'Sign-in time: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC')
                self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
                self.assertEqual(self.login(role, password='wrong').status_code, 401)
                self.assertEqual(send.call_count, index)
            smtp.side_effect = OSError('synthetic-password')
            with self.assertLogs(email_service.logger, level='WARNING') as logs:
                self.assertEqual(self.login().status_code, 200)
            self.assertIn('error_type=OSError', logs.output[0])
            self.assertNotIn('synthetic-password', logs.output[0])

    def test_account_lookup_is_scoped_and_only_returns_profile_fields(self):
        path = '/api/auth/accounts/lookup'
        payload = {'email': 'customer@example.test'}
        self.assertEqual(self.login('supervisor').status_code, 200)
        self.assertEqual(self.client.post(path, json=payload).status_code, 403)
        self.assertEqual(self.login('customer').status_code, 200)
        self.assertEqual(self.client.post(path, json=payload).status_code, 403)
        self.assertEqual(self.login('super_admin').status_code, 200)
        result = self.client.post(path, json=payload)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['role'], 'customer')
        self.assertEqual(set(result.json()), {'user_id', 'first_name', 'last_name', 'email', 'role', 'is_active'})
        self.assertEqual(self.client.post(path, json={'email': 'missing@example.test'}).status_code, 404)

    def test_role_change_requires_super_admin_and_replaces_target_session(self):
        path = '/api/auth/accounts/role'
        body = {'email': 'customer@example.test', 'role': 'supervisor'}
        self.assertEqual(self.client.patch(path, json=body).status_code, 401)
        self.assertEqual(self.login().status_code, 200)
        old_session = self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.client.patch(path, json=body).status_code, 403)
        self.assertEqual(self.login('super_admin').status_code, 200)
        self.mail.reset_mock()
        self.assertEqual(self.client.patch(path, json=dict(body, email='super_admin@example.test')).status_code, 403)
        self.assertEqual(self.client.patch(path, json=dict(body, role='expense_demo')).status_code, 422)
        self.assertEqual(self.client.patch(path, json=dict(body, role='payment_admin')).status_code, 422)
        self.assertEqual(self.client.patch(path, json=dict(body, email='missing@example.test')).status_code, 404)
        changed = self.client.patch(path, json=body)
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()['role'], 'supervisor')
        self.assertEqual(self.client.get('/api/auth/me').json()['role'], 'super_admin')
        self.assertEqual(self.client.patch(path, json=body).status_code, 200)
        self.assertEqual(self.db.execute('SELECT credential_version FROM users WHERE email=%s',
                                        (body['email'],)).fetchone()['credential_version'], 1)
        self.mail.assert_not_called()
        self.client.cookies.clear()
        self.client.cookies.set(auth.COOKIE, old_session)
        self.assertEqual(self.client.get('/api/auth/me').status_code, 401)
        self.assertEqual(self.login().json()['role'], 'supervisor')
        self.mail.assert_called_once()

    def test_change_requires_current_password_and_revokes_sessions(self):
        self.assertEqual(self.login().status_code,200)
        self.mail.reset_mock()
        body=dict(current_password='wrong',new_password=self.new_password)
        self.assertEqual(self.client.post('/api/auth/change-password',json=body).status_code,400)
        self.mail.assert_not_called()
        body['current_password']=self.password
        self.assertEqual(self.client.post('/api/auth/change-password',json=body).status_code,200)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.assertFalse(any(v[0]==103 for v in auth.sessions.values()))
        self.mail.assert_called_once_with({'email':'customer@example.test','role':'customer'},'password_changed')
        self.assertEqual(self.login(password=self.password).status_code,401)
        self.assertEqual(self.login(password=self.new_password).status_code,200)

    def test_forgot_generic_for_known_unknown_inactive_and_storage_failure(self):
        known=self.client.post('/api/auth/forgot-password',json={'email':'customer@example.test'})
        for email in ('missing@example.test','supervisor@example.test'):
            self.db.execute('UPDATE users SET is_active=false WHERE email=%s',(email,))
            self.db.connection.commit()
            response=self.client.post('/api/auth/forgot-password',json={'email':email})
            self.assertEqual((response.status_code,response.json()),(known.status_code,known.json()))
        self.assertEqual(self.reset_mail.call_count,1)
        with patch.object(accounts,'account_connection',side_effect=RuntimeError('synthetic-private-data')):
            response=self.client.post('/api/auth/forgot-password',json={'email':'customer@example.test'})
        self.assertEqual(response.json(),known.json())

    def test_reset_stores_only_hash_consumes_once_and_revokes_old_sessions(self):
        self.assertEqual(self.login().status_code,200)
        before = datetime.now(timezone.utc)
        token=self.request_reset()
        rows=self.db.connection.execute('SELECT * FROM password_reset_tokens').fetchall()
        self.assertEqual(rows[0]['token_hash'],sha256(token.encode()).hexdigest())
        created_at = rows[0]['created_at'] if isinstance(rows[0]['created_at'], datetime) else datetime.fromisoformat(rows[0]['created_at'])
        expires_at = rows[0]['expires_at'] if isinstance(rows[0]['expires_at'], datetime) else datetime.fromisoformat(rows[0]['expires_at'])
        self.assertGreaterEqual((expires_at - created_at).total_seconds(), 30 * 60 - 1)
        self.assertLessEqual((expires_at - created_at).total_seconds(), 30 * 60 + 1)
        self.assertGreaterEqual(created_at, before - timedelta(seconds=1))
        self.assertNotIn(token,str([dict(r) for r in rows]))
        self.mail.reset_mock()
        self.assertEqual(self.reset(token).status_code,200)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.mail.assert_called_once_with({'email':'customer@example.test','role':'customer'},'password_reset')
        self.assertEqual(self.reset(token).status_code,400)
        self.assertEqual(self.mail.call_count,1)
        # Even a stale concurrent login that creates a session after revocation is rejected.
        stale=auth.create_session(103,credential_version=0)
        self.client.cookies.set(auth.COOKIE,stale)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.client.cookies.clear()
        self.assertEqual(self.login(password=self.new_password).status_code,200)

    def test_failed_resend_does_not_invalidate_previously_issued_reset_link(self):
        old_token = self.request_reset()
        with patch.object(accounts, 'notify_reset_link', return_value=False):
            response = self.client.post('/api/auth/forgot-password', json={'email':'customer@example.test'})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.reset(old_token).status_code, 200)

    def test_expired_wrong_superseded_tokens_and_password_validation(self):
        expired=self.request_reset()
        self.db.execute('UPDATE password_reset_tokens SET expires_at=%s',
                        (datetime.now(timezone.utc)-timedelta(seconds=1),))
        self.db.connection.commit()
        self.assertEqual(self.reset(expired).status_code,400)
        self.assertEqual(self.reset('a'*43).status_code,400)
        old=self.request_reset()
        current=self.request_reset()
        self.assertEqual(self.reset(old).status_code,400)
        self.assertEqual(self.reset(current,password='short').status_code,422)
        self.assertEqual(self.reset(current).status_code,200)

    def test_password_change_invalidates_pending_reset_link(self):
        token=self.request_reset()
        self.login()
        self.assertEqual(self.client.post('/api/auth/change-password',json={
            'current_password':self.password,'new_password':self.new_password}).status_code,200)
        self.assertEqual(self.reset(token).status_code,400)

    def test_rate_limits_and_foreign_origin_do_not_issue_tokens(self):
        for _ in range(5):
            self.assertEqual(self.client.post('/api/auth/forgot-password',json={'email':'missing@example.test'}).status_code,202)
        self.assertEqual(self.client.post('/api/auth/forgot-password',json={'email':'missing@example.test'}).status_code,429)
        self.assertEqual(self.client.post('/api/auth/forgot-password',headers={'Origin':'https://foreign.invalid'},
            json={'email':'customer@example.test'}).status_code,403)
        self.reset_mail.assert_not_called()

    def test_malformed_email_is_validation_error_not_server_failure(self):
        for email in ('a,b@example.test', 'a@example..test', '(x)@example.test', 'a@example.test\r\nBcc:x@example.test'):
            response=self.client.post('/api/auth/forgot-password',json={'email':email})
            self.assertEqual(response.status_code,422)
        self.reset_mail.assert_not_called()

    def test_smtp_failure_does_not_rollback_registration_change_or_reset(self):
        with patch.object(accounts,'notify_account_event',side_effect=email_service.notify_account_event), patch.object(
                accounts,'notify_reset_link',side_effect=email_service.notify_reset_link), patch.object(
                email_service,'send_email',return_value=False):
            response=self.client.post('/api/auth/register',json=dict(first_name='New',last_name='User',
                email='created@example.test',password=self.password))
            self.assertEqual(response.status_code,201)
            self.login()
            self.assertEqual(self.client.post('/api/auth/change-password',json={
                'current_password':self.password,'new_password':self.new_password}).status_code,200)
            # Use a different role with an unchanged password for reset verification.
            with patch.object(accounts,'notify_reset_link') as captured:
                self.client.post('/api/auth/forgot-password',json={'email':'supervisor@example.test'})
                token=captured.call_args.args[1].split('#token=')[1]
            self.assertEqual(self.reset(token).status_code,200)

    def test_untrusted_frontend_url_never_sends_reset_link(self):
        for url in ('https://user:secret@example.test','http://external.test','https://example.test/?x=1'):
            with patch.object(accounts,'account_settings',return_value={'FRONTEND_URL':url}):
                response=self.client.post('/api/auth/forgot-password',json={'email':'customer@example.test'})
            self.assertEqual(response.status_code,202)
        self.reset_mail.assert_not_called()

    def test_failed_commit_never_schedules_welcome_or_persists_account(self):
        @contextmanager
        def failing_commit():
            try:
                yield self.db
                raise RuntimeError('synthetic transaction commit failure')
            finally:
                self.db.connection.rollback()
        with patch.object(accounts, 'account_connection', failing_commit):
            response = self.client.post('/api/auth/register',json=dict(first_name='Test',last_name='Rollback',
                email='rollback@example.test',password=self.password))
        self.assertEqual(response.status_code,500)
        self.mail.assert_not_called()
        self.assertIsNone(self.db.execute('SELECT * FROM users WHERE email=%s',('rollback@example.test',)).fetchone())

    def test_concurrent_reset_only_one_transaction_can_succeed(self):
        from concurrent.futures import ThreadPoolExecutor
        from fastapi import HTTPException
        token = self.request_reset()
        def attempt():
            try:
                accounts.reset_password(token, self.new_password)
                return 200
            except HTTPException as error:
                return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sorted(outcomes), [200,400])


class WriterPolicyTests(unittest.TestCase):
    def setUp(self):
        from . import account_database
        self.module = account_database
        self.settings = self.enterContext(patch.object(account_database,'account_settings',return_value={
            'ACCOUNT_WRITES_ENABLED':'true','ACCOUNT_DB_PASSWORD':'synthetic-writer-password'}))
        self.profile = self.enterContext(patch.object(neon_runtime,'load_runtime_config',return_value={
            'host':'approved.example.test','port':5432,'dbname':'neondb','user':'retail_api_readonly',
            'password':'synthetic-readonly-password','sslmode':'verify-full','sslrootcert':'approved-ca.pem'}))
        self.enterContext(patch.object(neon_runtime, 'required', return_value=True))
        self.enterContext(patch.object(neon_runtime, 'activate', self.profile))
        self.enterContext(patch.object(neon_runtime, 'active_profile', return_value=neon_runtime.DEVELOPMENT_PROFILE))
        self.connect = self.enterContext(patch.object(account_database.psycopg,'connect'))

    def test_local_profile_cannot_open_the_neon_writer(self):
        from . import neon_runtime
        from .database import DatabaseAccessError
        with patch.object(neon_runtime, 'required', return_value=False):
            with self.assertRaises(DatabaseAccessError), self.module.account_connection():
                pass
        self.settings.assert_not_called()
        self.profile.assert_not_called()
        self.connect.assert_not_called()

    def test_disabled_writer_does_not_load_profile_or_connect(self):
        self.settings.return_value = {}
        from .database import DatabaseAccessError
        with self.assertRaises(DatabaseAccessError), self.module.account_connection():
            pass
        self.profile.assert_not_called(); self.connect.assert_not_called()

    def test_separate_writer_uses_same_pinned_target_tls_and_verifies_before_work(self):
        with patch.object(self.module,'verify_writer') as verify:
            with self.module.account_connection() as db:
                verify.assert_called_once()
                self.assertIs(db,self.connect.return_value.__enter__.return_value)
        kwargs = self.connect.call_args.kwargs
        self.assertEqual(kwargs['user'],'retail_account_writer')
        self.assertEqual(kwargs['password'],'synthetic-writer-password')
        self.assertEqual(kwargs['host'],'approved.example.test')
        self.assertEqual(kwargs['sslmode'],'verify-full')
        self.assertEqual(kwargs['sslrootcert'],'approved-ca.pem')

    def test_writer_identity_and_extra_privileges_fail_closed(self):
        from unittest.mock import MagicMock
        from .database import DatabaseAccessError
        db = MagicMock(); db.pgconn.ssl_in_use=True; db.info.host='approved.example.test'; db.info.port=5432
        kwargs={'host':'approved.example.test'}
        db.execute.return_value.fetchone.return_value={'db':'neondb','role':'neondb_owner','login':'neondb_owner'}
        with self.assertRaises(DatabaseAccessError): self.module.verify_writer(db,kwargs)
        db.execute.return_value.fetchone.side_effect=[
            {'db':'neondb','role':'retail_account_writer','login':'retail_account_writer'},
            {'id':neon_runtime.DEVELOPMENT_BRANCH_ID},
            {'rolsuper':False,'rolcreaterole':False,'rolcreatedb':False,'rolreplication':False,
             'rolbypassrls':False,'rolinherit':False},
            {'unrelated_writes':True},
        ]
        with self.assertRaises(DatabaseAccessError): self.module.verify_writer(db,kwargs)

    def test_development_writer_requires_exact_branch_identity(self):
        from unittest.mock import MagicMock
        from . import neon_runtime
        from .database import DatabaseAccessError
        db=MagicMock();db.pgconn.ssl_in_use=True;db.info.host='approved.example.test';db.info.port=5432
        db.execute.return_value.fetchone.side_effect=[
            {'db':'neondb','role':'retail_account_writer','login':'retail_account_writer'},
            {'id':'br-production-should-never-be-used'},
        ]
        with patch.object(neon_runtime,'active_profile',return_value=neon_runtime.DEVELOPMENT_PROFILE):
            with self.assertRaises(DatabaseAccessError):self.module.verify_writer(db,{'host':'approved.example.test'})

    def test_writer_error_logs_safe_postgres_object_diagnostics_only(self):
        from types import SimpleNamespace
        failure = RuntimeError('synthetic detail must not be logged')
        failure.sqlstate = '42501'
        failure.diag = SimpleNamespace(schema_name='public', table_name='customer_orders',
                                       column_name='request_id', constraint_name=None)
        with patch.object(self.module, 'verify_writer'), patch.object(self.module.logger, 'warning') as warning:
            with self.assertRaisesRegex(RuntimeError, 'synthetic detail'):
                with self.module.account_connection():
                    raise failure
        output = warning.call_args.args[0] % warning.call_args.args[1:]
        self.assertIn('sqlstate=42501', output)
        self.assertIn('table_name=customer_orders', output)
        self.assertIn('column_name=request_id', output)
        self.assertNotIn('synthetic detail', output)
