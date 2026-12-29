"""Best-effort account notifications. Production SMTP secrets come from the process environment."""
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
import logging
import os
from pathlib import Path
import smtplib
import ssl
from time import sleep

from dotenv import dotenv_values
from .email_templates import render_email
from .permissions import PERMISSIONS

logger = logging.getLogger(__name__)
ENABLED_ROLES = frozenset(PERMISSIONS)
CONFIG_PATH = Path(__file__).resolve().parent / '.env'
RETRY_DELAYS = (0.5, 1.0)


def configure_notification_logging():
    """Make safe progress logs visible in both supported local launchers."""
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def retryable(stage, exc):
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        replies = list(exc.recipients.values())
        return len(replies) == 1 and 400 <= replies[0][0] < 500
    if isinstance(exc, smtplib.SMTPResponseException):
        return 400 <= exc.smtp_code < 500
    # A transport failure during send_message can follow server acceptance.
    return stage != 'send' and isinstance(
        exc, (TimeoutError, ConnectionError, smtplib.SMTPServerDisconnected))


def send_email(recipient, subject, body, *, html=None, attachments=(), retry=True):
    """Send one message, retrying only when it is known not to have been accepted."""
    stage = 'config'
    accepted = False
    try:
        # Do not import root/database settings or interpolate other environment secrets.
        config = (os.environ if os.getenv('APP_ENV') == 'production'
                  else dotenv_values(CONFIG_PATH, interpolate=False))
        if (config.get('SMTP_ENABLED') or 'false').strip().lower() != 'true':
            logger.info('account_email skipped reason=smtp_disabled')
            return False
        username = (config.get('SMTP_USERNAME') or '').strip()
        # Google displays App Passwords in space-separated groups.
        password = (config.get('SMTP_APP_PASSWORD') or '').replace(' ', '').strip()
        if not username or not password or 'VENDOS_' in username or 'VENDOS_' in password:
            raise ValueError('Missing SMTP configuration')
        stage = 'message'
        message = EmailMessage()
        message['From'] = username
        message['To'] = recipient
        message['Subject'] = subject
        for field in ('From', 'To'):
            header = message[field]
            if header.defects or len(header.addresses) != 1:
                raise ValueError('A single mailbox is required.')
            address, = header.addresses
            if not address.username or not address.domain:
                raise ValueError('Invalid mailbox.')
        message['Message-ID'] = make_msgid(domain=message['From'].addresses[0].domain)
        message['Date'] = format_datetime(datetime.now(timezone.utc))
        message.set_content(body)
        if html is not None:
            message.add_alternative(html, subtype='html')
        for filename, content, content_type in attachments:
            if (not isinstance(filename, str) or not filename or Path(filename).name != filename
                    or not isinstance(content, bytes) or len(content) > 5 * 1024 * 1024
                    or content_type != 'application/pdf' or not content.startswith(b'%PDF-')):
                raise ValueError('Invalid PDF attachment')
            message.add_attachment(content, maintype='application', subtype='pdf', filename=filename)
    except Exception as exc:
        logger.warning('account_email failed stage=%s error_type=%s', stage, type(exc).__name__)
        return False

    delays = RETRY_DELAYS if retry else ()
    for attempt in range(len(delays) + 1):
        stage = 'connect'
        send_error = None
        try:
            logger.info('account_email smtp_started')
            with smtplib.SMTP('smtp.gmail.com', 587, timeout=10) as smtp:
                stage = 'ehlo'
                smtp.ehlo()
                stage = 'starttls'
                smtp.starttls(context=ssl.create_default_context())
                stage = 'ehlo_tls'
                smtp.ehlo()
                stage = 'authenticate'
                smtp.login(username, password)
                stage = 'send'
                try:
                    refused = smtp.send_message(message)
                    if refused:
                        raise smtplib.SMTPRecipientsRefused(refused)
                except Exception as exc:
                    send_error = exc
                    raise
                accepted = True
                logger.info('account_email smtp_accepted')
                stage = 'disconnect'
            return True
        except Exception as exc:
            # SMTP replies can include credentials, addresses and message content.
            # A QUIT failure during unwinding must not mask an ambiguous send.
            exc = send_error or exc
            if accepted:
                logger.warning('account_email failed stage=%s error_type=%s', stage, type(exc).__name__)
                return True
            if attempt < len(delays) and retryable(stage, exc):
                logger.warning('account_email retry stage=%s error_type=%s attempt=%d',
                               stage, type(exc).__name__, attempt + 2)
                sleep(delays[attempt])
            elif stage == 'send' and isinstance(exc, (TimeoutError, ConnectionError, smtplib.SMTPServerDisconnected)):
                logger.warning('account_email outcome_unknown stage=send error_type=%s', type(exc).__name__)
                return False
            else:
                logger.warning('account_email failed stage=%s error_type=%s', stage, type(exc).__name__)
                return False
    return False


LOGIN_TEMPLATES = {
    'super_admin': (
        'Retail Studio | Super Admin sign-in',
        'You signed in to Retail Studio as Super Admin. You can manage team accounts and review business records from your dashboard.',
    ),
    'supervisor': (
        'Retail Studio | Read-Only Admin sign-in',
        'You signed in to Retail Studio as Read-Only Admin. You can view products, customers, and invoices from your dashboard.',
    ),
    'customer': (
        'Retail Studio | Customer sign-in',
        'You signed in to your Retail Studio account. You can browse the catalog and view your invoices.',
    ),
}


def notify_account_event(user, event, *, occurred_at=None):
    """Only call registration after commit; login after credentials/session succeed."""
    try:
        logger.info('account_email task_started')
        if user['role'] not in ENABLED_ROLES:
            logger.info('account_email skipped reason=role_not_enabled')
            return False
        if event == 'registered':
            subject = 'Mirë se vini në Retail Management System'
            body = 'Mirë se vini! Llogaria juaj u regjistrua me sukses.'
        elif event == 'login':
            moment = occurred_at or datetime.now(timezone.utc)
            if user['role'] in LOGIN_TEMPLATES:
                subject, body = LOGIN_TEMPLATES[user['role']]
                body += f'\n\nSign-in time: {moment.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S %Z}'
            else:
                subject = 'Njoftim për kyçje në llogarinë tuaj'
                body = ('U krye një kyçje e suksesshme me kredencialet tuaja.\n'
                        f'Data dhe ora (UTC): {moment.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S %Z}\n'
                        'Nëse nuk ishit ju, kontaktoni administratorin.')
        elif event in ('password_changed', 'password_reset'):
            subject = 'Njoftim për ndryshimin e password-it'
            body = ('Password-i i llogarisë suaj u ndryshua me sukses.\n'
                    'Nëse nuk e kryet ju këtë veprim, kontaktoni administratorin.')
        else:
            return False
        return send_email(user['email'], subject, body, html=render_email(subject, body.splitlines()))
    except Exception as exc:
        logger.warning('account_email failed stage=notification error_type=%s', type(exc).__name__)
        return False


def notify_registration_success(user):
    """Integration hook for future registration: invoke only after durable commit."""
    return notify_account_event(user, 'registered')


def notify_reset_link(user, link):
    try:
        if user['role'] not in ENABLED_ROLES:
            return False
        subject = 'Rivendosja e password-it'
        instructions = 'This password reset link expires in 30 minutes and can only be used once.'
        ignore = 'If you did not request this reset, you can ignore this email.'
        body = f'{instructions}\n{link}\n{ignore}'
        return send_email(user['email'], subject, body, html=render_email(
            subject, (instructions, ignore), action=('Reset password', link)))
    except Exception as exc:
        logger.warning('account_email failed stage=reset_notification error_type=%s', type(exc).__name__)
        return False
