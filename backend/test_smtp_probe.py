"""Manual probe verification with mocked SMTP/configuration only."""
from contextlib import redirect_stdout
import io
import smtplib
import unittest
from unittest.mock import patch

from . import smtp_probe, email_service


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(smtp_probe.sys.stdin, 'isatty', return_value=True))
        self.prompt = self.enterContext(patch.object(smtp_probe, 'getpass', return_value='recipient@example.test'))
        self.config = self.enterContext(patch.object(email_service, 'dotenv_values', return_value={
            'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
            'SMTP_APP_PASSWORD': 'synthetic-password'}))
        self.smtp = self.enterContext(patch.object(email_service.smtplib, 'SMTP'))
        self.connection = self.smtp.return_value.__enter__.return_value
        self.connection.send_message.return_value = {}
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_one_real_transport_call_with_mocked_smtp(self):
        self.assertEqual(smtp_probe.main([]), 0)
        self.smtp.assert_called_once_with('smtp.gmail.com', 587, timeout=10)
        self.connection.send_message.assert_called_once()
        self.connection.starttls.assert_called_once()
        self.assertEqual(self.connection.send_message.call_args.args[0]['To'], 'recipient@example.test')
        self.assertIn('SMTP_TEST_ACCEPTED', self.output.getvalue())
        self.assertNotIn('recipient@example.test', self.output.getvalue())
        self.config.assert_called_once_with(email_service.CONFIG_PATH, interpolate=False)

    def test_authentication_failure_no_retry_and_no_secret_output(self):
        self.connection.login.side_effect = smtplib.SMTPAuthenticationError(535, b'private credential data')
        with self.assertLogs(email_service.logger, level='WARNING') as logs:
            self.assertEqual(smtp_probe.main([]), 1)
        self.assertIn('stage=authenticate error_type=SMTPAuthenticationError', logs.output[0])
        self.assertNotIn('private credential data', str(logs.output) + self.output.getvalue())
        self.connection.login.assert_called_once()
        self.connection.send_message.assert_not_called()

    def test_temporary_probe_failure_remains_a_single_attempt(self):
        self.connection.send_message.side_effect = smtplib.SMTPDataError(451, b'private')
        with self.assertLogs(email_service.logger, level='WARNING'):
            self.assertEqual(smtp_probe.main([]), 1)
        self.connection.send_message.assert_called_once()

    def test_invalid_recipients_never_send(self):
        for recipient in ('', 'a@example.test,b@example.test', 'a@example.test\r\nBcc: x@example.test'):
            self.prompt.return_value = recipient
            self.assertEqual(smtp_probe.main([]), 2)
        self.smtp.assert_not_called()
        self.config.assert_not_called()

    def test_help_arguments_noninteractive_and_cancel_do_not_send(self):
        self.assertEqual(smtp_probe.main(['--help']), 0)
        self.assertEqual(smtp_probe.main(['unexpected']), 2)
        with patch.object(smtp_probe.sys.stdin, 'isatty', return_value=False):
            self.assertEqual(smtp_probe.main([]), 2)
        self.prompt.side_effect = KeyboardInterrupt
        self.assertEqual(smtp_probe.main([]), 2)
        self.smtp.assert_not_called()
        self.config.assert_not_called()

    def test_disabled_smtp_does_not_claim_acceptance(self):
        self.config.return_value = {'SMTP_ENABLED': 'false'}
        self.assertEqual(smtp_probe.main([]), 1)
        self.assertIn('SMTP_TEST_NOT_ACCEPTED', self.output.getvalue())
        self.smtp.assert_not_called()
