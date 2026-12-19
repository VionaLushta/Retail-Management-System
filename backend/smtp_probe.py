"""Manual one-message SMTP probe; no FastAPI, database or account lookup."""
from datetime import datetime, timezone
from getpass import getpass
import re
import sys

from .email_service import configure_notification_logging, send_email
from .email_templates import render_email


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args in (['--help'], ['-h']):
        print('Manual SMTP test: python -B -m backend.smtp_probe')
        print('Uses the production process environment or local backend/.env. Sends one test message.')
        print('Does not verify login notifications or connect to the database.')
        return 0
    if args:
        print('SMTP_TEST_ARGUMENTS_REJECTED: enter the recipient only at the terminal prompt.')
        return 2
    if not sys.stdin.isatty():
        print('SMTP_TEST_INTERACTIVE_TERMINAL_REQUIRED: no email sent.')
        return 2
    try:
        recipient = getpass('Adresa e marresit per VETEM NJE email real testues: ').strip()
    except (EOFError, KeyboardInterrupt):
        print('\nSMTP_TEST_CANCELLED: no email sent.')
        return 2
    # A single ASCII mailbox only: reject lists, display names and header injection.
    if len(recipient) > 254 or not re.fullmatch(
            r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", recipient):
        print('SMTP_TEST_INVALID_RECIPIENT: no email sent.')
        return 2
    configure_notification_logging()
    moment = datetime.now(timezone.utc)
    subject = 'Retail Management System - provë SMTP'
    lines = ('Ky është një email testues i shërbimit SMTP.',
             f'Data dhe ora UTC: {moment:%Y-%m-%d %H:%M:%S %Z}',
             'Ky email nuk përmban të dhëna nga databaza.')
    accepted = send_email(recipient, subject, '\n'.join(lines),
                          html=render_email(subject, lines), retry=False)
    if accepted:
        print('SMTP_TEST_ACCEPTED: Gmail accepted the message; check inbox/spam. '
              'Inbox delivery and login notifications are not verified.')
        return 0
    print('SMTP_TEST_NOT_ACCEPTED: check account_email stage/error_type or smtp_disabled above. '
          'No automatic retry.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
