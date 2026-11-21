"""Synthetic ASGI checks for the Vite Host/Origin contract; no listener or DB."""
import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import auth, main, neon_runtime
import psycopg

class ProxyContractTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(auth, 'notify_account_event'))
        self.enterContext(patch.dict(os.environ, {'APP_ENV':'test','DB_ENV':'local'}))
        self.enterContext(patch.object(neon_runtime,'_required',False))
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('No real DB')))
        self.user=dict(user_id=77,first_name='Synthetic',last_name='Fixture',email='fixture@example.invalid',role='supervisor',is_active=True)
        self.enterContext(patch.object(auth,'user_by_email',return_value={**self.user,'password_hash':'SYNTHETIC_NOT_A_HASH'}))
        self.enterContext(patch.object(auth,'user_by_id',return_value=self.user))
        self.enterContext(patch.object(auth,'verify_password',return_value=True))
        self.client=self.enterContext(TestClient(main.app,base_url='http://127.0.0.1:5173',client=('127.0.0.1',50000)))

    def test_preserved_frontend_host_origin_and_cookie_session(self):
        response=self.client.post('/api/auth/login',headers={'origin':'http://127.0.0.1:5173','sec-fetch-site':'same-origin'},json={'email':self.user['email'],'password':'synthetic'})
        self.assertEqual(response.status_code,200)
        cookie=response.headers['set-cookie'].lower()
        self.assertIn('httponly',cookie);self.assertIn('samesite=strict',cookie);self.assertIn('path=/api',cookie)
        self.assertEqual(self.client.get('/api/auth/me').status_code,200)
        self.assertEqual(self.client.post('/api/auth/logout',headers={'origin':'http://127.0.0.1:5173'}).status_code,204)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)

    def test_foreign_origin_rejected_with_preserved_headers(self):
        response=self.client.post('/api/auth/login',headers={'origin':'http://foreign.invalid','sec-fetch-site':'cross-site'},json={'email':self.user['email'],'password':'synthetic'})
        self.assertEqual(response.status_code,403)

    def test_rewriting_host_alone_would_break_login(self):
        response=self.client.post('/api/auth/login',headers={'host':'127.0.0.1:8000','origin':'http://127.0.0.1:5173'},json={'email':self.user['email'],'password':'synthetic'})
        self.assertEqual(response.status_code,403)

if __name__=='__main__':unittest.main()
