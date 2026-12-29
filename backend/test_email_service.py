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
        self.assertIn('regjistrua me sukses', message.get_body(preferencelist=('plain',)).get_content())
        self.assertIn('width=device-width', message.get_body(preferencelist=('html',)).get_content())
        self.assertLess([c[0] for c in connection.method_calls].index('starttls'),
                        [c[0] for c in connection.method_calls].index('login'))

    def test_production_smtp_uses_only_process_secrets(self):
        environment = {'APP_ENV': 'production', 'SMTP_ENABLED': 'true',
                       'SMTP_USERNAME': 'production@example.test', 'SMTP_APP_PASSWORD': 'test-app-password'}
        with patch.dict(mail.os.environ, environment, clear=True):
            self.assertTrue(mail.send_email(self.user['email'], 'Probe', 'Test message'))
        self.config.assert_not_called()
        connection = self.smtp.return_value.__enter__.return_value
        connection.login.assert_called_once_with('production@example.test', 'test-app-password')

    def test_pdf_invoice_is_attached_without_recipient_copy(self):
        self.assertTrue(mail.send_email(self.user['email'], 'Invoice', 'Attached invoice',
            attachments=[('RS-42.pdf', b'%PDF-1.4 synthetic invoice', 'application/pdf')]))
        message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(message['To'], self.user['email'])
        self.assertIsNone(message['Cc'])
        self.assertIsNone(message['Bcc'])
        pdf = next(part for part in message.iter_attachments() if part.get_content_type() == 'application/pdf')
        self.assertEqual(pdf.get_filename(), 'RS-42.pdf')
        self.assertEqual(pdf.get_payload(decode=True), b'%PDF-1.4 synthetic invoice')

    def test_invalid_pdf_attachment_is_rejected_before_smtp(self):
        self.assertFalse(mail.send_email(self.user['email'], 'Invoice', 'Attached invoice',
            attachments=[('RS-42.pdf', b'not a pdf', 'application/pdf')]))
        self.smtp.assert_not_called()

    def test_login_templates_match_authenticated_roles_and_use_utc(self):
        moment = datetime(2026, 11, 15, 12, 30, tzinfo=timezone.utc)
        self.assertTrue(mail.notify_account_event(self.user, 'login', occurred_at=moment))
        message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertIn('2026-11-15 12:30:00 UTC', message.get_body(preferencelist=('plain',)).get_content())
    def test_role_specific_login_templates(self):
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
                self.assertEqual(message.get_body(preferencelist=('plain',)).get_content().strip(), f'{text}\n\nSign-in time: 2026-11-15 12:30:00 UTC')
        self.assertEqual(send.call_count, 3)

    def test_other_roles_and_events_do_not_send(self):
        for role in ('expense_demo', 'unknown'):
            self.assertFalse(mail.notify_account_event(dict(self.user, role=role), 'login'))
        self.assertFalse(mail.notify_account_event(self.user, 'refresh'))
        self.assertFalse(mail.notify_account_event(self.user, 'failed_login'))
        self.smtp.assert_not_called()

    def test_welcome_and_password_confirmations_for_every_real_role(self):
        events = ('registered', 'password_changed', 'password_reset')
        for role in mail.ENABLED_ROLES:
            for event in events:
                self.assertTrue(mail.notify_account_event(dict(self.user, role=role), event))
                message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
                self.assertEqual(message['To'], self.user['email'])
                self.assertNotIn('synthetic-password', message.as_string())
        self.assertEqual(self.smtp.call_count, len(mail.ENABLED_ROLES) * len(events))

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

    def test_temporary_rejection_reuses_message_id_and_accepts_once(self):
        connection = self.smtp.return_value.__enter__.return_value
        connection.send_message.side_effect = [
            smtplib.SMTPDataError(451, b'private temporary response'), {}]
        with patch.object(mail, 'sleep') as wait, self.assertLogs(mail.logger, level='INFO') as logs:
            self.assertTrue(mail.notify_registration_success(self.user))
        first, second = [call.args[0] for call in connection.send_message.call_args_list]
        self.assertIs(first, second)
        self.assertIsNotNone(first['Message-ID'])
        self.assertEqual(sum('smtp_accepted' in line for line in logs.output), 1)
        self.assertNotIn('private temporary response', str(logs.output))
        wait.assert_called_once_with(mail.RETRY_DELAYS[0])

    def test_connect_retries_are_bounded_when_network_stays_unavailable(self):
        self.smtp.side_effect = TimeoutError('private transport detail')
        with patch.object(mail, 'sleep') as wait, self.assertLogs(mail.logger, level='INFO') as logs:
            self.assertFalse(mail.notify_registration_success(self.user))
        self.assertEqual(self.smtp.call_count, 3)
        self.assertEqual([call.args[0] for call in wait.call_args_list], list(mail.RETRY_DELAYS))
        self.assertFalse(any('smtp_accepted' in line for line in logs.output))
        self.assertNotIn('private transport detail', str(logs.output))

    def test_uncertain_send_does_not_retry_even_when_quit_returns_a_temporary_error(self):
        connection = self.smtp.return_value.__enter__.return_value
        connection.send_message.side_effect = TimeoutError('private after DATA')
        self.smtp.return_value.__exit__.side_effect = smtplib.SMTPResponseException(421, b'private quit')
        with patch.object(mail, 'sleep') as wait, self.assertLogs(mail.logger, level='INFO') as logs:
            self.assertFalse(mail.notify_registration_success(self.user))
        connection.send_message.assert_called_once()
        wait.assert_not_called()
        self.assertIn('outcome_unknown stage=send', logs.output[-1])
        self.assertFalse(any('smtp_accepted' in line for line in logs.output))

    def test_reset_email_contains_one_use_link_in_plain_text_and_html(self):
        link = 'https://retail.example.test/reset-password#token=' + 'a' * 43
        self.assertTrue(mail.notify_reset_link(self.user, link))
        message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        plain = message.get_body(preferencelist=('plain',)).get_content()
        html = message.get_body(preferencelist=('html',)).get_content()
        self.assertIn(link, plain)
        self.assertIn(f'href="{link}"', html)
        self.assertIn('30 minutes', plain)
        self.assertIn('only be used once', plain)

    def test_rejects_multi_recipient_or_injected_header_before_smtp(self):
        for address in ('a@example.test,b@example.test', 'a@example.test\r\nBcc: b@example.test'):
            self.assertFalse(mail.send_email(address, 'Test', 'Synthetic'))
        self.smtp.assert_not_called()
