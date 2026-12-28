"""Idempotently seed courier coverage and a disabled local coupon for retail-development.

Run with the same Windows user that owns the protected Neon runtime profile:
    .\\.venv\\Scripts\\python.exe -B tools/seed_retail_development.py --execute

By default this does not create or change user accounts. The optional
--provision-accounts path creates only fixed .test identities with hidden local
password prompts and the existing Argon2id password hasher.
"""
import argparse
from getpass import getpass, GetPassWarning
import os
from pathlib import Path
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import neon_runtime
from backend import auth
from backend.account_database import WRITER_ROLE, account_connection
from backend.kosovo import MUNICIPALITIES

COURIERS = ('Posta Mali', 'Posta Lumi')
TEST_COUPON = ('DEVTEST10', 10, False)
TEST_ACCOUNTS = (
    ('Development', 'Super Admin', 'dev.superadmin@retail-studio.test', 'super_admin'),
    ('Development', 'Customer', 'dev.customer@retail-studio.test', 'customer'),
    ('Posta', 'Mali Courier', 'dev.posta-mali@retail-studio.test', 'courier'),
    ('Posta', 'Lumi Courier', 'dev.posta-lumi@retail-studio.test', 'courier'),
)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--execute', action='store_true', help='write only to the pinned retail-development branch')
    result.add_argument('--provision-accounts', action='store_true',
                        help='also create missing development-only test users with hidden password prompts')
    return result


def require_development_identity(db):
    identity = db.execute("""SELECT current_database() AS database,current_user AS role,
        session_user AS login,current_setting('neon.branch_id',true) AS branch""").fetchone()
    if identity != {'database':'neondb','role':WRITER_ROLE,'login':WRITER_ROLE,
                    'branch':neon_runtime.DEVELOPMENT_BRANCH_ID}:
        raise RuntimeError('Development database identity rejected; no seed writes were made.')
    environment = os.getenv('APP_ENV', 'development').strip().lower()
    if environment not in ('development','local','test'):
        raise RuntimeError('Non-development application environment rejected.')
    return identity


def seed_courier_network(db):
    """Use current logistics tables and the canonical municipality list only."""
    found = db.execute("""SELECT courier_id,name FROM public.logistics_couriers
        WHERE lower(name)=ANY(%s) ORDER BY name,courier_id""", ([name.lower() for name in COURIERS],)).fetchall()
    by_name = {}
    for row in found:
        key = row['name'].lower()
        if key in by_name:
            raise RuntimeError('Duplicate courier organization names need operator review.')
        by_name[key] = row
    for name in COURIERS:
        if name.lower() not in by_name:
            row = db.execute("""INSERT INTO public.logistics_couriers(name) VALUES (%s)
                ON CONFLICT (name) DO NOTHING RETURNING courier_id,name""", (name,)).fetchone()
            if row is None:
                row = db.execute('SELECT courier_id,name FROM public.logistics_couriers WHERE name=%s',
                                 (name,)).fetchone()
            if row is None:
                raise RuntimeError('Courier organization could not be verified.')
            by_name[name.lower()] = row

    municipality_rows = sorted(MUNICIPALITIES, key=str.casefold)
    for name in COURIERS:
        courier_id = by_name[name.lower()]['courier_id']
        for city in municipality_rows:
            db.execute("""INSERT INTO public.logistics_zones(courier_id,country,city)
                VALUES (%s,'Kosovo',%s) ON CONFLICT DO NOTHING""", (courier_id, city))

    counts = db.execute("""SELECT c.name,count(z.zone_id) AS zones
        FROM public.logistics_couriers c LEFT JOIN public.logistics_zones z USING(courier_id)
        WHERE lower(c.name)=ANY(%s) GROUP BY c.name ORDER BY c.name""",
        ([name.lower() for name in COURIERS],)).fetchall()
    if len(counts) != len(COURIERS) or any(row['zones'] != len(municipality_rows) for row in counts):
        raise RuntimeError('Courier coverage verification failed; transaction will roll back.')
    return counts


def missing_test_accounts(db):
    """Return only absent fixed test identities; never return account details for output."""
    rows = db.execute('SELECT email,role,is_active FROM public.users WHERE email=ANY(%s)',
                      ([account[2] for account in TEST_ACCOUNTS],)).fetchall()
    existing = {row['email']:row for row in rows}
    missing = []
    for _, _, email, role in TEST_ACCOUNTS:
        row = existing.get(email)
        if row and (row['role'] != role or not row['is_active']):
            raise RuntimeError('A development test identity exists with an unexpected role or state.')
        if not row:
            missing.append((email, role))
    return missing


def account_passwords(missing):
    """Prompt locally for credentials only for exact missing test identities."""
    if not missing:
        return {}
    if not sys.stdin.isatty():
        raise RuntimeError('Account password setup requires an interactive local terminal.')
    print('Passwords are entered only in this local terminal and are never echoed or stored.')
    if input('Type CREATE RETAIL DEVELOPMENT TEST ACCOUNTS to continue: ').strip() != \
            'CREATE RETAIL DEVELOPMENT TEST ACCOUNTS':
        raise RuntimeError('Local account provisioning was not confirmed.')
    result = {}
    for email, _ in missing:
        while True:
            with warnings.catch_warnings():
                warnings.simplefilter('error', GetPassWarning)
                first = getpass(f'Password for {email}: ')
                second = getpass('Confirm password: ')
            if first != second:
                print('Passwords did not match; try again.')
                continue
            try:
                result[email] = auth.hash_password(first)
                break
            except ValueError as exc:
                # The validation message contains no secret input.
                print(str(exc))
    return result


def seed_test_accounts(db, hashed_passwords):
    inserted = []
    for first, last, email, role in TEST_ACCOUNTS:
        row = db.execute('SELECT user_id,role,is_active FROM public.users WHERE email=%s FOR UPDATE',
                         (email,)).fetchone()
        if row:
            if row['role'] != role or not row['is_active']:
                raise RuntimeError('A development test identity exists with an unexpected role or state.')
            continue
        password_hash = hashed_passwords.get(email)
        if not password_hash:
            raise RuntimeError('A required local test password was not supplied.')
        db.execute('''INSERT INTO public.users(first_name,last_name,email,password_hash,role,is_active)
            VALUES (%s,%s,%s,%s,%s,true)''', (first,last,email,password_hash,role))
        inserted.append(role)
    courier_ids = {row['name']: row['courier_id'] for row in db.execute(
        "SELECT courier_id,name FROM public.logistics_couriers WHERE name=ANY(%s)", (list(COURIERS),)).fetchall()}
    if set(courier_ids) != set(COURIERS):
        raise RuntimeError('Courier organizations are not ready for staff membership.')
    for email, organization in (
        ('dev.posta-mali@retail-studio.test', 'Posta Mali'),
        ('dev.posta-lumi@retail-studio.test', 'Posta Lumi'),
    ):
        user = db.execute('SELECT user_id,role,is_active FROM public.users WHERE email=%s FOR UPDATE',
                          (email,)).fetchone()
        if not user or user['role'] != 'courier' or not user['is_active']:
            raise RuntimeError('Courier staff account is not active with the expected role.')
        db.execute("""INSERT INTO public.logistics_courier_staff(user_id,courier_id)
            VALUES (%s,%s) ON CONFLICT (user_id) DO NOTHING""",
            (user['user_id'], courier_ids[organization]))
        membership = db.execute('SELECT courier_id FROM public.logistics_courier_staff WHERE user_id=%s',
                                (user['user_id'],)).fetchone()
        if not membership or membership['courier_id'] != courier_ids[organization]:
            raise RuntimeError('Existing courier staff membership conflicts with the expected organization.')
    return inserted


def seed_disabled_local_coupon():
    """Stage DEVTEST10 inactive in the existing development-only SQLite coupon store."""
    if os.getenv('APP_ENV', 'development').strip().lower() not in ('development','local','test'):
        raise RuntimeError('Local coupon seed is disabled outside development.')
    from backend.store_extras import local
    with local() as db:
        current = db.execute('SELECT code,percent FROM coupons WHERE code=?', (TEST_COUPON[0],)).fetchone()
        if current and current['percent'] != TEST_COUPON[1]:
            raise RuntimeError('Existing DEVTEST10 has a different discount; review it manually.')
        db.execute("""INSERT INTO coupons(code,percent,active) VALUES (?,?,?)
            ON CONFLICT(code) DO UPDATE SET active=excluded.active""", TEST_COUPON)
        saved = db.execute('SELECT code,percent,active FROM coupons WHERE code=?', (TEST_COUPON[0],)).fetchone()
        if not saved or (saved['code'],saved['percent'],saved['active']) != TEST_COUPON:
            raise RuntimeError('Coupon staging verification failed.')
    return saved


def main(argv=None):
    args = parser().parse_args(argv)
    if not args.execute:
        print('Preview only. Re-run with --execute to seed the pinned development branch.')
        return 0
    if os.getenv('APP_ENV', 'development').strip().lower() == 'production':
        raise RuntimeError('Production environment rejected.')
    neon_runtime.activate(neon_runtime.DEVELOPMENT_PROFILE)
    hashed_passwords = {}
    if args.provision_accounts:
        with account_connection(read_only=True) as db:
            require_development_identity(db)
            missing = missing_test_accounts(db)
        hashed_passwords = account_passwords(missing)
    with account_connection() as db:
        identity = require_development_identity(db)
        coverage = seed_courier_network(db)
        inserted = seed_test_accounts(db, hashed_passwords) if args.provision_accounts else []
    coupon = seed_disabled_local_coupon()
    print(f"DATABASE={identity['database']} ROLE={identity['role']} BRANCH={identity['branch']}")
    for row in coverage:
        print(f"COURIER={row['name']} KOSOVO_COVERAGE_ZONES={row['zones']}")
    print(f"COUPON={coupon['code']} PERCENT={coupon['percent']} ACTIVE={bool(coupon['active'])}")
    print(f"TEST_ACCOUNTS_CREATED={len(inserted)} ROLES={','.join(inserted) if inserted else 'none'}")
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Keep connection and filesystem details out of this tool's output.
        print(f'SEED_FAILED error_type={type(exc).__name__}', file=sys.stderr)
        raise SystemExit(1)
