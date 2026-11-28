"""Offline notification tests: all configuration and network calls are mocked."""
from datetime import datetime, timezone
import unittest
import smtplib
from unittest.mock import patch

from . import email_service as mail


class EmailTests(unittest.TestCase):
    def setUp(self):
        self.config = self.enterContext(patch.object(mail, 'dotenv_values', return_value={
            'SMTP_ENABLED': 'true', 'SMTP_USERNAME': 'sender@example.test',
            'SMTP_APP_PASSWORD': 'synthetic-password'}))
        self.smtp = self.enterContext(patch.object(mail.smtplib, 'SMTP'))
        self.smtp.return_value.__enter__.return_value.send_message.return_value = {}
        self.user = {'role': 'customer', 'email': 'customer@example.test'}

    def test_gmail_tls_and_registered_recipient(self):
        self.assertTrue(mail.notify_registration_success(self.user))
        self.smtp.assert_called_once_with('smtp.gmail.com', 587, timeout=10)
        connection = self.smtp.return_value.__enter__.return_value
        connection.starttls.assert_called_once()
        connection.login.assert_called_once_with('sender@example.test', 'synthetic-password')
        message = connection.send_message.call_args.args[0]
        self.assertEqual(message['To'], self.user['email'])
        self.assertIn('regjistrua me sukses', message.get_content())
        self.assertLess([c[0] for c in connection.method_calls].index('starttls'),
                        [c[0] for c in connection.method_calls].index('login'))

    def test_login_templates_match_authenticated_roles_and_use_utc(self):
        moment = datetime(2026, 11, 15, 12, 30, tzinfo=timezone.utc)
        templates = [
            ('super_admin', 'Super Admin', 'You signed in to Retail Studio as Super Admin. You can manage team accounts and review business records from your dashboard.'),
            ('supervisor', 'Read-Only Admin', 'You signed in to Retail Studio as Read-Only Admin. You can view products, customers, and invoices from your dashboard.'),
            ('customer', 'Customer', 'You signed in to your Retail Studio account. You can browse the catalog and view your invoices.'),
        ]
        send = self.smtp.return_value.__enter__.return_value.send_message
        for role, name, text in templates:
            with self.subTest(role=role):
                email = f'{role}@example.test'
                self.assertTrue(mail.notify_account_event({'role': role, 'email': email}, 'login', occurred_at=moment))
                message = send.call_args.args[0]
                self.assertEqual(message['To'].addresses[0].addr_spec, email)
                self.assertEqual(len(message['To'].addresses), 1)
                self.assertIsNone(message['Cc'])
                self.assertIsNone(message['Bcc'])
                self.assertEqual(message['Subject'], f'Retail Studio | {name} sign-in')
                self.assertEqual(message.get_content().strip(), f'{text}\n\nSign-in time: 2026-11-15 12:30:00 UTC')
        self.assertEqual(send.call_count, 3)

    def test_other_roles_and_events_do_not_send(self):
        for role in ('expense_demo', 'unknown'):
            self.assertFalse(mail.notify_account_event(dict(self.user, role=role), 'login'))
        self.assertFalse(mail.notify_account_event(self.user, 'refresh'))
        self.assertFalse(mail.notify_account_event(self.user, 'failed_login'))
        self.smtp.assert_not_called()

    def test_welcome_and_password_confirmations_for_every_real_role(self):
        for role in mail.ENABLED_ROLES:
            for event in ('registered', 'password_changed', 'password_reset'):
                self.assertTrue(mail.notify_account_event(dict(self.user, role=role), event))
                message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
                self.assertEqual(message['To'], self.user['email'])
                self.assertNotIn('synthetic-password', message.get_content())
        self.assertEqual(self.smtp.call_count, 12)

    def test_disabled_and_incomplete_configuration(self):
        for config in ({}, {'SMTP_ENABLED': 'false'}, {'SMTP_ENABLED': 'true'}):
            self.config.return_value = config
            self.assertFalse(mail.notify_registration_success(self.user))
        self.smtp.assert_not_called()

    def test_failure_is_contained_and_logs_no_private_details(self):
        self.smtp.side_effect = OSError('synthetic-password customer@example.test')
        with self.assertLogs(mail.logger, level='WARNING') as logs:
            self.assertFalse(mail.notify_registration_success(self.user))
        self.assertEqual(logs.output, [
            'WARNING:backend.email_service:account_email failed stage=connect error_type=OSError'])

    def test_config_path_is_backend_relative_not_working_directory(self):
        from pathlib import Path
        self.assertEqual(mail.CONFIG_PATH, Path(mail.__file__).resolve().parent / '.env')
        self.assertTrue(mail.notify_registration_success(self.user))
        self.config.assert_called_once_with(mail.CONFIG_PATH, interpolate=False)

    def test_grouped_google_password_and_whitespace_enabled(self):
        self.config.return_value.update(SMTP_ENABLED=' TRUE ', SMTP_APP_PASSWORD='abcd efgh ijkl mnop')
        self.assertTrue(mail.notify_registration_success(self.user))
        self.smtp.return_value.__enter__.return_value.login.assert_called_once_with(
            'sender@example.test', 'abcdefghijklmnop')

    def test_failure_stages_are_diagnostic_without_exception_contents(self):
        connection = self.smtp.return_value.__enter__.return_value
        for method, stage, exception in (
            ('starttls', 'starttls', smtplib.SMTPNotSupportedError('private details')),
            ('login', 'authenticate', smtplib.SMTPAuthenticationError(535, b'private credentials')),
            ('send_message', 'send', smtplib.SMTPDataError(554, b'private message')),
        ):
            with self.subTest(stage=stage):
                getattr(connection, method).side_effect = exception
                with self.assertLogs(mail.logger, level='WARNING') as logs:
                    self.assertFalse(mail.notify_registration_success(self.user))
                self.assertEqual(logs.output, [
                    f'WARNING:backend.email_service:account_email failed stage={stage} '
                    f'error_type={type(exception).__name__}'])
                getattr(connection, method).side_effect = None

    def test_recipient_refusal_not_reported_as_accepted(self):
        self.smtp.return_value.__enter__.return_value.send_message.return_value = {
            'customer@example.test': (550, b'private details')}
        with self.assertLogs(mail.logger, level='WARNING') as logs:
            self.assertFalse(mail.notify_registration_success(self.user))
        self.assertIn('stage=send error_type=SMTPRecipientsRefused', logs.output[0])

    def test_disconnect_failure_does_not_retry_accepted_email(self):
        self.smtp.return_value.__exit__.side_effect = OSError('private details')
        with self.assertLogs(mail.logger, level='WARNING') as logs:
            self.assertTrue(mail.notify_registration_success(self.user))
        self.smtp.return_value.__enter__.return_value.send_message.assert_called_once()
        self.assertIn('stage=disconnect error_type=OSError', logs.output[0])
