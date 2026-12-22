"""Authentication fixtures are in memory only; never create PostgreSQL users."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
import os
import unittest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient

from . import auth
from .database import DatabaseAccessError, get_connection, read_only_connection
from .main import app
from .test_fixtures import FixtureDB


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = 'Local-Test-Only-Password!'
        cls.encoded = auth.hash_password(cls.password)

    def setUp(self):
        # Never load SMTP secrets or send real mail in authentication fixtures.
        self.notification_mock = self.enterContext(patch.object(auth, 'notify_account_event'))
        self.users = {
            100: dict(user_id=100,first_name='Test',last_name='Admin',email='admin@example.test',
                      password_hash=self.encoded,role='super_admin',is_active=True),
            101: dict(user_id=101,first_name='Test',last_name='Customer',email='customer@example.test',
                      password_hash=self.encoded,role='customer',is_active=True),
            102: dict(user_id=102,first_name='Test',last_name='Other',email='other@example.test',
                      password_hash=self.encoded,role='customer',is_active=True),
        }
        with auth.lock:
            auth.sessions.clear();auth.attempts.clear()
            auth.session_versions.clear()
            auth.session_started.clear()
        self.email_patch = patch.object(auth,'user_by_email',side_effect=lambda email:next((u.copy() for u in self.users.values() if u['email']==email),None))
        self.id_patch = patch.object(auth,'user_by_id',side_effect=lambda uid:self.users.get(uid,{}).copy() or None)
        self.email_mock=self.email_patch.start();self.id_patch.start()
        self.client=TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.email_patch.stop();self.id_patch.stop()
        app.dependency_overrides.clear()

    def login(self,uid=100,**extras):
        return self.client.post('/api/auth/login',json=dict(email=self.users[uid]['email'],password=self.password,**extras))

    def test_success_cookie_and_me_projection(self):
        response=self.login()
        self.assertEqual(response.status_code,200)
        self.assertNotIn('password',response.text)
        self.assertNotIn('token',response.text)
        cookie=response.headers['set-cookie']
        self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=strict',cookie);self.assertIn('Max-Age=1800',cookie)
        self.assertEqual(self.client.get('/api/auth/me').json()['role'],'super_admin')
        raw=self.client.cookies.get(auth.COOKIE)
        self.assertNotIn(raw,auth.sessions)
        self.assertIn(auth.key_for(raw),auth.sessions)

    def test_session_list_and_revocation_are_scoped_to_the_signed_in_account(self):
        self.assertEqual(self.client.get('/api/auth/sessions').status_code, 401)
        self.assertEqual(self.login().status_code, 200)
        current = self.client.cookies.get(auth.COOKIE)
        other = auth.create_session(100)
        unrelated = auth.create_session(101)
        response = self.client.get('/api/auth/sessions')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['current'] for row in response.json()], [True, False])
        self.assertEqual(set(response.json()[0]), {'current', 'started_at', 'expires_at'})
        self.assertNotIn(current, response.text)
        self.assertNotIn(other, response.text)
        path = '/api/auth/sessions/revoke-others'
        self.assertEqual(self.client.post(path, headers={'Origin': 'https://other.example'}).status_code, 403)
        self.assertEqual(self.client.post(path).status_code, 204)
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
        self.assertNotIn(auth.key_for(other), auth.sessions)
        self.assertIn(auth.key_for(unrelated), auth.sessions)

    def test_missing_database_configuration_is_safe_service_unavailable(self):
        from .config import ConfigurationError
        self.email_mock.side_effect = ConfigurationError('synthetic-private-value')
        with self.assertLogs('backend.main', level='WARNING') as logs:
            response = self.login(101)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error']['code'], 'database_unavailable')
        self.assertNotIn('synthetic-private-value', response.text + str(logs.output))
        self.notification_mock.assert_not_called()

    def test_customer_can_choose_a_browser_session_or_remember_me(self):
        normal = self.login(101)
        self.assertEqual(normal.status_code, 200)
        self.assertNotIn('Max-Age', normal.headers['set-cookie'])

        remembered = self.login(101, remember_me=True)
        self.assertEqual(remembered.status_code, 200)
        self.assertIn('Max-Age=604800', remembered.headers['set-cookie'])
        token = self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.client.post('/api/auth/logout').status_code, 204)
        self.assertNotIn(auth.key_for(token), auth.sessions)

        staff = self.login(100, remember_me=True)
        self.assertIn('Max-Age=1800', staff.headers['set-cookie'])

    def test_login_notification_only_on_successful_credentials(self):
        self.assertEqual(self.login(101).status_code, 200)
        self.notification_mock.assert_called_once()

        args, kwargs = self.notification_mock.call_args
        self.assertEqual(args, ({'role': 'customer', 'email': 'customer@example.test'}, 'login'))
        self.assertIsNotNone(kwargs['occurred_at'].tzinfo)
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
        self.assertEqual(self.notification_mock.call_count, 1)
        self.assertEqual(self.login(101).status_code, 200)
        self.assertEqual(self.notification_mock.call_count, 2)
        self.notification_mock.reset_mock()
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.client.post('/api/auth/login', json={
            'email': 'customer@example.test', 'password': 'wrong'}).status_code, 401)
        self.notification_mock.assert_called_once()

    def test_each_real_role_can_sign_in_restore_session_and_sign_out(self):
        for role in ('super_admin', 'supervisor', 'payment_admin', 'customer'):
            with self.subTest(role=role):
                self.users[100]['role'] = role
                self.notification_mock.reset_mock()
                response = self.login()
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['role'], role)
                self.assertEqual(self.client.get('/api/auth/me').json()['role'], role)
                self.notification_mock.assert_called_once()
                self.assertEqual(self.notification_mock.call_args.args,
                                 ({'role': role, 'email': self.users[100]['email']}, 'login'))
                self.assertEqual(self.client.post('/api/auth/logout').status_code, 204)
                self.assertEqual(self.client.get('/api/auth/me').status_code, 401)
                self.notification_mock.assert_called_once()

    def test_smtp_failure_preserves_customer_session(self):
        from . import email_service
        self.notification_mock.side_effect = email_service.notify_account_event
        with patch.object(email_service, 'dotenv_values', return_value={
                'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
                'SMTP_APP_PASSWORD': 'synthetic-test-password'}), patch.object(
                    email_service.smtplib, 'SMTP', side_effect=OSError('private details')):
            self.assertEqual(self.login(101).status_code, 200)
        self.assertEqual(self.client.get('/api/auth/me').status_code, 200)

    def test_smtp_authentication_and_send_failure_preserve_customer_session(self):
        import smtplib
        from . import email_service
        self.notification_mock.side_effect = email_service.notify_account_event
        with patch.object(email_service, 'dotenv_values', return_value={
                'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
                'SMTP_APP_PASSWORD': 'synthetic-password'}), patch.object(
                    email_service.smtplib, 'SMTP') as smtp:
            connection = smtp.return_value.__enter__.return_value
            for method, stage, exc in (
                ('login', 'authenticate', smtplib.SMTPAuthenticationError(535, b'private details')),
                ('send_message', 'send', smtplib.SMTPDataError(554, b'private details')),
            ):
                with self.subTest(stage=stage):
                    getattr(connection, method).side_effect = exc
                    with self.assertLogs(email_service.logger, level='WARNING') as logs:
                        self.assertEqual(self.login(101).status_code, 200)
                    self.assertIn(f'stage={stage} error_type={type(exc).__name__}', logs.output[0])
                    self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
                    getattr(connection, method).side_effect = None

    def test_real_response_executes_one_smtp_task_per_customer_login(self):
        from . import email_service
        # Exercise the actual FastAPI response, middleware and BackgroundTasks,
        # replacing only external configuration/database/SMTP, never the task body.
        self.notification_mock.side_effect = email_service.notify_account_event
        with patch.object(email_service, 'dotenv_values', return_value={
                'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
                'SMTP_APP_PASSWORD': 'synthetic-password'}), patch.object(
                    email_service.smtplib, 'SMTP') as smtp:
            connection = smtp.return_value.__enter__.return_value
            connection.send_message.return_value = {}
            for count in (1, 2):
                with self.assertLogs(email_service.logger, level='INFO') as logs:
                    response = self.login(101)
                self.assertEqual(response.status_code, 200)
                self.assertIn('HttpOnly', response.headers['set-cookie'])
                self.assertEqual(connection.send_message.call_count, count)
                self.assertEqual([line.split(':')[-1] for line in logs.output], [
                    'account_email login_task_scheduled', 'account_email task_started',
                    'account_email smtp_started', 'account_email smtp_accepted'])
            message = connection.send_message.call_args.args[0]
            self.assertEqual(message['To'], self.users[101]['email'])
            self.assertEqual(self.client.get('/api/auth/me').status_code, 200)
            self.assertEqual(self.client.post('/api/auth/login', json={
                'email': self.users[101]['email'], 'password': 'wrong'}).status_code, 401)
            self.users[101]['is_active'] = False
            self.assertEqual(self.login(101).status_code, 401)
            for role in ('super_admin', 'supervisor', 'payment_admin'):
                self.users[100]['role'] = role
                self.assertEqual(self.login().status_code, 200)
            self.assertEqual(connection.send_message.call_count, 5)

    def test_wrong_missing_and_inactive_are_identical(self):
        failures=[]
        for email,password in [('admin@example.test','wrong'),('missing@example.test',self.password)]:
            r=self.client.post('/api/auth/login',json=dict(email=email,password=password))
            failures.append((r.status_code,r.json()))
        self.users[100]['is_active']=False
        r=self.login();failures.append((r.status_code,r.json()))
        self.assertTrue(all(x==failures[0] for x in failures))
        self.assertEqual(failures[0][0],401)

    def test_invalid_expired_and_missing_sessions(self):
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.client.cookies.set(auth.COOKIE,'x'*43)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.client.cookies.clear();self.assertEqual(self.login().status_code,200)
        token=self.client.cookies.get(auth.COOKIE)
        uid,_=auth.sessions[auth.key_for(token)]
        with auth.lock: auth.sessions[auth.key_for(token)]=(uid,0)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.assertNotIn(auth.key_for(token),auth.sessions)

    def test_all_business_endpoints_require_authentication(self):
        for path in ('/api/products','/api/products/1','/api/customers','/api/customers/1','/api/invoices','/api/invoices/1','/api/my/invoices'):
            self.assertEqual(self.client.get(path).status_code,401)

    def test_role_matrix_and_untrusted_role_headers(self):
        db = FixtureDB()
        self.addCleanup(db.close)
        app.dependency_overrides[get_connection] = lambda: db
        for role,allowed in [('super_admin',{'products','customers','invoices'}),('supervisor',{'products','customers','invoices'}),('payment_admin',{'invoices'}),('customer',set())]:
            self.users[100]['role']=role
            self.client.cookies.clear()
            self.assertEqual(self.login().status_code,200)
            for resource in ('products','customers','invoices'):
                for suffix in ('','/1'):
                    r=self.client.get('/api/'+resource+suffix,headers={'X-Role':'super_admin'})
                    self.assertEqual(r.status_code,200 if resource in allowed else 403)

    def test_staff_access_with_empty_invoices_and_missing_detail(self):
        db = FixtureDB(include_invoices=False)
        self.addCleanup(db.close)
        app.dependency_overrides[get_connection] = lambda: db
        self.assertEqual(self.login().status_code, 200)
        response = self.client.get('/api/invoices')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['items'], [])
        self.assertEqual(response.json()['total'], 0)
        self.assertEqual(self.client.get('/api/invoices/1').status_code, 404)
        # Missing data must not turn a forbidden request into a successful one.
        self.users[100]['role'] = 'customer'
        self.assertEqual(self.client.get('/api/invoices').status_code, 403)
        self.assertEqual(self.client.get('/api/invoices/1').status_code, 403)

    def test_role_change_and_deactivation_are_rechecked(self):
        self.assertEqual(self.login().status_code,200)
        self.users[100]['role']='customer'
        self.assertEqual(self.client.get('/api/customers').status_code,403)
        self.users[100]['is_active']=False
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)

    def test_no_role_escalation_or_user_management(self):
        self.assertEqual(self.login(101,role='super_admin').status_code,422)
        self.assertEqual(self.login(101).status_code,200)
        self.assertEqual(self.client.get('/api/products',headers={'X-Role':'super_admin'}).status_code,403)
        self.assertEqual(self.client.patch('/api/auth/me',json={'role':'super_admin'}).status_code,422)
        self.assertEqual(self.client.post('/api/auth/register',json={}).status_code,422)
        self.assertEqual(self.users[101]['role'],'customer')

    def test_customer_ownership_query_and_empty_link(self):
        class Rows:
            def __init__(self,data):self.data=data
            def fetchone(self):return self.data[0]
            def fetchall(self):return self.data
        class PersonalDB:
            def __init__(self,linked,user=101):self.linked=linked;self.user=user;self.queries=[]
            def execute(self,query,params):
                self.queries.append((query,params))
                if 'EXISTS (SELECT 1 FROM public.customers' in query:
                    assert 'c.user_id=%s' in query and params[0]==self.user
                    own = self.linked
                    if 'count(*)' in query:return Rows([{'total':int(own)}])
                    return Rows([dict(invoice_id=91 if self.user==101 else 92,invoice_no='PERSONAL',invoice_date=datetime(2011,1,1),customer_id=11 if self.user==101 else 12)] if own else [])
                if 'FROM public.customers WHERE customer_id=ANY' in query:
                    cid=11 if self.user==101 else 12
                    assert params==([cid],)
                    return Rows([dict(customer_id=cid,original_customer_id=None,first_name=None,last_name=None,email=None,phone=None,country=None)])
                if 'sum(quantity*unit_price)' in query:
                    iid=91 if self.user==101 else 92
                    assert params==([iid],)
                    return Rows([dict(invoice_id=iid,total=Decimal('-1.25'))])
                raise AssertionError('Unscoped personal invoice query')
        self.assertEqual(self.login(101).status_code,200)
        for linked in (True,False):
            db=PersonalDB(linked)
            app.dependency_overrides[get_connection]=lambda:db
            r=self.client.get('/api/my/invoices',params={'search':'PERSONAL','page_size':2})
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json()['total'],int(linked))
            self.assertEqual(len(r.json()['items']),int(linked))
            self.assertTrue(all('c.user_id=%s' in q for q,_ in db.queries if 'public.invoices i' in q))
            self.assertEqual(self.client.get('/api/my/invoices?customer_id=12').status_code,422)
            self.assertEqual(self.client.get('/api/invoices/92').status_code,403)
        # Switching the authenticated account changes the bound ownership ID,
        # not a customer_id supplied in a query or a trusted client role header.
        self.assertEqual(self.login(102).status_code,200)
        other=PersonalDB(True,user=102)
        app.dependency_overrides[get_connection]=lambda:other
        response=self.client.get('/api/my/invoices')
        self.assertEqual(response.status_code,200)
        self.assertEqual([i['invoice_id'] for i in response.json()['items']],[92])
        self.assertNotIn(91,[i['invoice_id'] for i in response.json()['items']])

    def test_customer_without_link_has_empty_invoices(self):
        db = FixtureDB()
        self.addCleanup(db.close)
        app.dependency_overrides[get_connection] = lambda: db
        self.assertEqual(self.login(101).status_code,200)
        self.assertEqual(self.client.get('/api/my/invoices').json()['items'],[])

    def test_login_rate_limits_and_expiry(self):
        for _ in range(5):
            self.assertEqual(self.client.post('/api/auth/login',json=dict(email='missing@example.test',password='wrong')).status_code,401)
        response=self.client.post('/api/auth/login',json=dict(email='missing@example.test',password='wrong'))
        self.assertEqual(response.status_code,429)
        self.assertEqual(response.headers['retry-after'],'300')
        calls=self.email_mock.call_count
        self.assertEqual(self.client.post('/api/auth/login',json=dict(email='missing@example.test',password='wrong')).status_code,429)
        self.assertEqual(self.email_mock.call_count,calls)
        with auth.lock:
            for times in auth.attempts.values():
                for i in range(len(times)):times[i]=0
        self.assertEqual(self.login().status_code,200)

    def test_concurrent_hash_capacity_is_bounded(self):
        with patch.object(auth,'login_slots') as slots:
            slots.acquire.return_value=False
            self.assertEqual(self.login().status_code,429)
            self.email_mock.assert_not_called()

    def test_logout_invalidates_replayed_token_and_rotation(self):
        self.assertEqual(self.login().status_code,200)
        first=self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.login().status_code,200)
        second=self.client.cookies.get(auth.COOKIE)
        self.assertNotEqual(first,second)
        self.assertNotIn(auth.key_for(first),auth.sessions)
        self.assertEqual(self.client.post('/api/auth/logout').status_code,204)
        self.client.cookies.set(auth.COOKIE,second)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        self.assertEqual(self.client.post('/api/auth/logout').status_code,204)

    def test_origin_and_url_token_rejected(self):
        self.assertEqual(self.client.post('/api/auth/login',json=dict(email='admin@example.test',password=self.password),headers={'Origin':'http://evil.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/auth/login?token=anything',json=dict(email='admin@example.test',password=self.password)).status_code,422)
        self.assertEqual(self.login().status_code,200)
        token=self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.client.post('/api/auth/logout',headers={'Origin':'http://evil.example'}).status_code,403)
        self.assertIn(auth.key_for(token),auth.sessions)

    def test_password_validation_and_argon2id(self):
        self.assertTrue(self.encoded.startswith('$argon2id$'))
        self.assertTrue(auth.verify_password(self.encoded,self.password))
        self.assertFalse(auth.verify_password(self.encoded,'wrong'))
        self.assertFalse(auth.verify_password('not-a-hash',self.password))
        for password in ('','x'*129):
            self.assertEqual(self.client.post('/api/auth/login',json=dict(email='admin@example.test',password=password)).status_code,422)
        with self.assertRaises(ValueError):auth.hash_password('short')

    def test_sql_injection_bound_login_lookup(self):
        self.email_patch.stop()
        calls=[]
        class DB:
            def execute(self,query,params):
                calls.append((query,params));return self
            def fetchone(self):return None
        def connection():yield DB()
        value="a'OR'1'='1@example.test"
        with patch.object(auth,'get_connection',connection):
            self.assertIsNone(auth.user_by_email(value))
        self.assertEqual(calls[0][1],(value,))
        self.assertNotIn(value,calls[0][0])
        self.assertIn('WHERE email=%s',calls[0][0])

    def test_login_errors_do_not_expose_secrets(self):
        self.email_mock.side_effect=DatabaseAccessError('SECRET_DATABASE_MARKER')
        with self.assertLogs('backend.main',level='WARNING') as logs:
            response=self.login()
        self.assertEqual(response.status_code,503)
        self.assertNotIn('SECRET_DATABASE_MARKER',response.text+str(logs.output))
        self.assertNotIn(self.password,response.text+str(logs.output))
        self.assertNotIn(self.encoded,response.text+str(logs.output))

    def test_privileged_credentials_are_blocked(self):
        flags = dict(rolsuper=False, rolcreaterole=False, rolcreatedb=False,
                     rolreplication=False, rolbypassrls=False)
        cases = [(name, dict(flags, **{name: True}), False, True, False)
                 for name in flags]
        cases += [('schema_create', flags, True, True, False),
                  ('write_or_missing_select', flags, False, False, False),
                  ('privileged_set_role', flags, False, True, True)]
        # Mock only the driver. Exercise the actual production privilege gate,
        # including effective table access and SET ROLE checks, without an operator.
        for name, role, create, select_only, privileged_set in cases:
            with self.subTest(privilege=name), patch.dict(os.environ, {
                    'DB_ENV':'local', 'APP_ENV':'test', 'PGHOST':'127.0.0.1',
                    'PGPORT':'5432', 'PGDATABASE':'retail_management_db', 'API_PGUSER':'test_runtime',
                    'API_PGPASSWORD':'test-only-not-a-real-password'}, clear=True), \
                    patch('backend.database.psycopg.connect') as connect:
                db = connect.return_value.__enter__.return_value
                db.execute.side_effect = [MagicMock(), MagicMock(), MagicMock(),
                    MagicMock(fetchone=lambda: role),
                    MagicMock(fetchone=lambda: {'allowed':create}),
                    MagicMock(fetchone=lambda: {'allowed':select_only}),
                    MagicMock(fetchone=lambda: {'allowed':privileged_set})]
                dependency = get_connection()
                try:
                    with self.assertRaises(DatabaseAccessError): next(dependency)
                finally:
                    dependency.close()
                self.assertIn('default_transaction_read_only=on', connect.call_args.kwargs['options'])
                queries = [call.args[0] for call in db.execute.call_args_list]
                self.assertTrue(any('pg_has_role' in q for q in queries))
                self.assertTrue(any('has_table_privilege' in q for q in queries))



if __name__=='__main__':unittest.main()
