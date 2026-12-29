"""Securely reset only the fixed retail-development Super Admin test account.

Passwords are read with getpass, validated and hashed with the application hasher.
This tool refuses production and any Neon branch except the pinned development branch.
"""
from getpass import getpass, GetPassWarning
from datetime import datetime, timezone
import os
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import auth, neon_runtime
from backend.account_database import WRITER_ROLE, account_connection
from backend.accounts import invalidate_tokens

TARGET_EMAIL = 'dev.superadmin@retail-studio.test'


def main():
    if os.getenv('APP_ENV', 'development').strip().lower() == 'production':
        raise RuntimeError('Production environment rejected.')
    if not sys.stdin.isatty():
        raise RuntimeError('Password setup requires an interactive local terminal.')
    neon_runtime.activate(neon_runtime.DEVELOPMENT_PROFILE)
    with account_connection(read_only=True) as db:
        identity = db.execute("""SELECT current_database() AS database,current_user AS role,
            session_user AS login,current_setting('neon.branch_id',true) AS branch""").fetchone()
        expected = {'database':'neondb','role':WRITER_ROLE,'login':WRITER_ROLE,
                    'branch':neon_runtime.DEVELOPMENT_BRANCH_ID}
        if identity != expected:
            raise RuntimeError('Development database identity rejected.')
        account = db.execute("""SELECT user_id,role,is_active FROM public.users
            WHERE email=%s""", (TARGET_EMAIL,)).fetchone()
        if not account or account['role'] != 'super_admin' or not account['is_active']:
            raise RuntimeError('The expected active development Super Admin was not found.')

    print('Password is entered only in this terminal and will not be echoed or saved.')
    while True:
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            first = getpass('New Super Admin password: ')
            second = getpass('Confirm new password: ')
        if first != second:
            print('Passwords did not match; try again.')
            continue
        encoded = auth.hash_password(first)
        break

    with account_connection() as db:
        account = db.execute("""SELECT user_id,role,is_active FROM public.users
            WHERE email=%s FOR UPDATE""", (TARGET_EMAIL,)).fetchone()
        if not account or account['role'] != 'super_admin' or not account['is_active']:
            raise RuntimeError('The expected development Super Admin changed during setup.')
        db.execute("""UPDATE public.users SET password_hash=%s,credential_version=credential_version+1
            WHERE user_id=%s AND role='super_admin' AND is_active""", (encoded, account['user_id']))
        invalidate_tokens(db, account['user_id'], datetime.now(timezone.utc))
    auth.revoke_user_sessions(account['user_id'])
    print(f'DEV_SUPERADMIN_PASSWORD_UPDATED=1 BRANCH={neon_runtime.DEVELOPMENT_BRANCH_ID}')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'DEV_SUPERADMIN_PASSWORD_RESET_FAILED error_type={type(exc).__name__}', file=sys.stderr)
        raise SystemExit(1)
