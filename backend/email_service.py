"""Best-effort account notifications. SMTP secrets live only in backend/.env."""
from datetime import datetime, timezone
from email.message import EmailMessage
import logging
from pathlib import Path
import smtplib
import ssl

from dotenv import dotenv_values

logger = logging.getLogger(__name__)
from .permissions import PERMISSIONS

ENABLED_ROLES = frozenset(PERMISSIONS)
CONFIG_PATH = Path(__file__).resolve().parent / '.env'


def configure_notification_logging():
    """Make safe progress logs visible in both supported local launchers."""
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(levelname)s %(name)s: %(message)s'))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def send_email(recipient, subject, body, *, html=None):
    """Shared Gmail transport; never propagate or log SMTP exception details."""
    stage = 'config'
    accepted = False
    try:
        # Do not import root/database settings or interpolate other environment secrets.
        config = dotenv_values(CONFIG_PATH, interpolate=False)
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
        message.set_content(body)
        if html is not None:
            message.add_alternative(html, subtype='html')
        stage = 'connect'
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
            refused = smtp.send_message(message)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
            accepted = True
            logger.info('account_email smtp_accepted')
            stage = 'disconnect'
        return True
    except Exception as exc:
        # SMTP responses may contain addresses, credentials or message contents.
        logger.warning('account_email failed stage=%s error_type=%s', stage, type(exc).__name__)
        # A QUIT failure must not misreport an already accepted message or retry it.
        return accepted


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
        return send_email(user['email'], subject, body)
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
        return send_email(user['email'], 'Rivendosja e password-it',
            'Për të rivendosur password-in, hapni këtë link (skadon pas 15 minutash):\n'
            + link + '\nNëse nuk e kërkuat ju, injorojeni këtë email.')
    except Exception as exc:
        logger.warning('account_email failed stage=reset_notification error_type=%s', type(exc).__name__)
        return False
