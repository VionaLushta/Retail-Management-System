from unittest import TestCase
from fastapi.testclient import TestClient
from backend.main import app


class ObservabilityTests(TestCase):
    def test_liveness_and_request_id_without_sensitive_log_values(self):
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            with self.assertLogs('retail.http',level='INFO') as logs:
                first=client.get('/api/live?email=private@example.invalid',
                                 headers={'X-Request-ID':'caller-controlled'})
                missing=client.get('/missing/private-record-123')
            self.assertEqual(first.json(),{'status':'alive'})
            self.assertEqual(len(first.headers['X-Request-ID']),32)
            self.assertNotEqual(first.headers['X-Request-ID'],missing.headers['X-Request-ID'])
            self.assertNotIn('private',str(logs.output))
            self.assertNotIn('caller-controlled',str(logs.output))
            self.assertIn('/api/live',str(logs.output))

    def test_https_rehearsal_rejects_foreign_origin_and_marks_session_secure(self):
        from unittest.mock import patch
        from backend import auth

        origin='https://retail.example.invalid'
        user={'user_id':1,'first_name':'Test','last_name':'User','role':'customer',
              'email':'test@example.invalid','password_hash':'fixture','is_active':True}
        with patch.dict('os.environ',{'RETAIL_HTTPS_ORIGIN':origin}), \
                patch.object(auth,'user_by_email',return_value=user), \
                patch.object(auth,'verify_password',return_value=True), \
                patch.object(auth,'notify_account_event'), \
                TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            payload={'email':user['email'],'password':'test-password'}
            denied=client.post('/api/auth/login',headers={'Origin':'https://wrong.example.invalid'},json=payload)
            accepted=client.post('/api/auth/login',headers={'Origin':origin},json=payload)
            self.assertEqual(denied.status_code,403)
            self.assertEqual(accepted.status_code,200)
            cookie=accepted.headers['set-cookie']
            self.assertIn('Secure',cookie)
            self.assertIn('HttpOnly',cookie)
            self.assertIn('SameSite=strict',cookie)
