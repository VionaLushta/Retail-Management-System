"""Opt-in isolated-cluster tests. No lab configuration means skip, never live writes."""
from contextlib import contextmanager
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row

from . import bootstrap_admin as bootstrap
from .auth import verify_password
from .main import app


class BootstrapLabTests(unittest.TestCase):
    # Supplied in memory only by the separate-cluster harness, never by .env.
    lab = None

    @classmethod
    def setUpClass(cls):
        if cls.lab is None:
            raise unittest.SkipTest('Explicit isolated-cluster harness required; no bootstrap writes attempted.')
        with psycopg.connect(**cls.lab['admin'],row_factory=dict_row) as c:
            actual=Path(c.execute('SHOW data_directory').fetchone()['data_directory']).resolve()
            if actual!=Path(cls.lab['directory']).resolve():
                raise RuntimeError('Not the explicitly provisioned isolated cluster.')
            if c.execute('SELECT count(*) AS n FROM public.users').fetchone()['n']!=0:
                raise RuntimeError('Lab users must start empty.')
        cls.uid=bootstrap.create_first_admin(cls.lab['bootstrap'],'Lab','Administrator',
            'bootstrap-admin@example.test',cls.lab['application_password'],cls.lab['application_password'],execute=True)

    def test_first_admin_and_argon2id(self):
        with psycopg.connect(**self.lab['admin'],row_factory=dict_row) as c:
            users=c.execute('SELECT user_id,role,is_active,password_hash FROM public.users').fetchall()
            self.assertEqual(len(users),1)
            self.assertEqual(users[0]['user_id'],self.uid)
            self.assertEqual(users[0]['role'],'super_admin')
            self.assertIs(users[0]['is_active'],True)
            self.assertTrue(users[0]['password_hash'].startswith('$argon2id$'))
            self.assertNotEqual(users[0]['password_hash'],self.lab['application_password'])
            self.assertTrue(verify_password(users[0]['password_hash'],self.lab['application_password']))
            self.assertEqual(c.execute('SELECT count(*) AS n FROM public.customers WHERE user_id IS NOT NULL').fetchone()['n'],0)

    def test_second_admin_refused_without_sequence_advance(self):
        with psycopg.connect(**self.lab['admin'],row_factory=dict_row) as c:
            before=c.execute('SELECT last_value,is_called FROM public.users_user_id_seq').fetchone()
        with self.assertRaises(bootstrap.BootstrapError):
            bootstrap.create_first_admin(self.lab['bootstrap'],'Lab','Second','second@example.test',
                self.lab['application_password'],self.lab['application_password'],execute=True)
        with psycopg.connect(**self.lab['admin'],row_factory=dict_row) as c:
            self.assertEqual(c.execute('SELECT count(*) AS n FROM public.users').fetchone()['n'],1)
            self.assertEqual(c.execute('SELECT last_value,is_called FROM public.users_user_id_seq').fetchone(),before)

    def test_invalid_passwords_and_confirmation(self):
        for password,confirm in [('short','short'),('x'*129,'x'*129),('long-password\n','long-password\n'),('valid-long-password','different')]:
            with patch.object(bootstrap.psycopg,'connect') as connect:
                with self.assertRaises(bootstrap.BootstrapError):
                    bootstrap.create_first_admin(self.lab['bootstrap'],'Lab','Admin','test@example.test',password,confirm,execute=True)
                connect.assert_not_called()

    def test_invalid_emails(self):
        for email in ('missing-at','a@','@example.test','a@@example.test','a..b@example.test','a b@example.test','a@example..test'):
            with patch.object(bootstrap.psycopg,'connect') as connect:
                with self.assertRaises(bootstrap.BootstrapError):
                    bootstrap.create_first_admin(self.lab['bootstrap'],'Lab','Admin',email,
                        self.lab['application_password'],self.lab['application_password'],execute=True)
                connect.assert_not_called()

    def test_execution_gate_and_disallowed_credentials(self):
        args=('Lab','Admin','test@example.test',self.lab['application_password'],self.lab['application_password'])
        with patch.object(bootstrap.psycopg,'connect') as connect:
            with self.assertRaises(bootstrap.BootstrapError):
                bootstrap.create_first_admin(self.lab['bootstrap'],*args)
            for creds in (self.lab['admin'],self.lab['runtime']):
                with self.assertRaises(bootstrap.BootstrapError):
                    bootstrap.create_first_admin(creds,*args,execute=True)
            connect.assert_not_called()

    def test_no_sequence_grant_needed_for_identity(self):
        with psycopg.connect(**self.lab['bootstrap'],row_factory=dict_row) as c:
            self.assertFalse(c.execute("SELECT has_sequence_privilege(current_user,'public.users_user_id_seq','SELECT,USAGE,UPDATE') AS allowed").fetchone()['allowed'])
        self.assertGreater(self.uid,0)

    def test_writes_without_permission_are_denied(self):
        for creds,statements in [
            (self.lab['runtime'],['INSERT INTO public.users(first_name) SELECT NULL WHERE FALSE']),
            (self.lab['bootstrap'],['UPDATE public.users SET role=role WHERE FALSE','DELETE FROM public.users WHERE FALSE'])]:
            with psycopg.connect(**creds) as c:
                for statement in statements:
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        with c.transaction():c.execute(statement)

    def test_real_login_me_logout_no_secret_projection(self):
        with patch('backend.auth.notify_account_event'), TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            response=client.post('/api/auth/login',json=dict(email='bootstrap-admin@example.test',password=self.lab['application_password']))
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['role'],'super_admin')
            self.assertNotIn('password_hash',response.text)
            self.assertNotIn(self.lab['application_password'],response.text)
            self.assertEqual(client.get('/api/auth/me').status_code,200)
            self.assertEqual(client.get('/api/products?page_size=1').status_code,200)
            self.assertEqual(client.post('/api/auth/logout').status_code,204)
            self.assertEqual(client.get('/api/auth/me').status_code,401)

    def test_errors_and_output_do_not_expose_password(self):
        output=io.StringIO()
        with patch('sys.stdout',output):
            with self.assertRaises(bootstrap.BootstrapError) as error:
                bootstrap.create_first_admin(self.lab['bootstrap'],'Lab','Admin','bad-email',
                    self.lab['application_password'],self.lab['application_password'],execute=True)
        self.assertNotIn(self.lab['application_password'],output.getvalue()+str(error.exception))


if __name__=='__main__':unittest.main()
