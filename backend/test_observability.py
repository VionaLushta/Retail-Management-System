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

    def test_production_requires_persistent_sessions_and_both_preflights(self):
        from contextlib import contextmanager
        from unittest.mock import Mock, patch
        from backend import main

        reader, writer = Mock(), Mock()

        @contextmanager
        def open_writer():
            yield writer

        def open_reader():
            yield reader

        environment = {'APP_ENV':'production', 'DB_ENV':'neon_development',
            'RETAIL_HTTPS_ORIGIN':'https://retail.example.invalid',
            'RETAIL_PERSISTENT_SESSIONS':'true'}
        with (patch.dict('os.environ', environment, clear=True),
                patch.object(main.neon_runtime,'activate'),
                patch.object(main,'read_only_connection',open_reader),
                patch.object(main,'account_connection',open_writer),
                patch.object(main,'verify_payment_runtime') as verified,
                patch.object(main,'check_database_readiness')):
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
                self.assertEqual(client.get('/api/live').status_code,200)
            verified.assert_any_call(reader,writer=False)
            verified.assert_any_call(writer,writer=True)
            verified.side_effect = RuntimeError('fixture privilege rejection')
            with self.assertRaisesRegex(RuntimeError,'Protected Neon startup rejected'):
                with TestClient(app):
                    pass
        with patch.dict('os.environ',{**environment,'RETAIL_PERSISTENT_SESSIONS':'false'},clear=True):
            with self.assertRaisesRegex(RuntimeError,'requires persistent sessions'):
                with TestClient(app):
                    pass
