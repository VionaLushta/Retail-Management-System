"""Opt-in application integration checks for the approved synthetic Neon branch."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb

from backend import account_database, accounts, auth, database, email_service, neon_runtime
from backend.account_schemas import RegisterRequest
from backend.main import app


ORIGIN = 'http://127.0.0.1:5173'
STOCK_CODE = 'CODEX-E2E-250'
CUSTOMER_FIXTURE_ID = 'CODEX-E2E-CUSTOMER-001'
CUSTOMER_FIXTURE_EMAIL = 'codex-customer-fixture@example.test'
TARGET_FILE = 'retail-neon-test-target.json'
MODES = {'--execute', '--team', '--orders', '--finance', '--inventory'}


def check_target_acl():
    script = r"""$ErrorActionPreference='Stop';
$f=Join-Path $env:APPDATA 'postgresql/retail-neon-test-target.json';
$acl=Get-Acl -LiteralPath $f;
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value;
$rules=@($acl.Access);
$owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value;
if (!$acl.AreAccessRulesProtected -or $owner -ne $sid -or $rules.Count -eq 0){exit 1}
foreach($rule in $rules){
    $id=$rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value;
    if ($id -notin @($sid,'S-1-5-18') -or $rule.AccessControlType.ToString() -ne 'Allow'){exit 1}
}
exit 0"""
    powershell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', script],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise ValueError('Isolated target file must have private Windows permissions.')


def private_target(ca):
    path = ca.with_name(TARGET_FILE)
    neon_runtime.ordinary(path)
    check_target_acl()
    if path.stat().st_size > 4096:
        raise ValueError('Invalid private test target size.')
    with path.open(encoding='utf-8-sig') as file:
        target = json.load(file)
    if not isinstance(target, dict) or set(target) != {'host', 'branch_id'}:
        raise ValueError('Invalid private test target.')
    host, branch = target['host'], target['branch_id']
    if (not isinstance(host, str) or not isinstance(branch, str)
            or not re.fullmatch(r'ep-[a-z0-9-]+(?:\.[a-z0-9-]+)+\.neon\.tech', host)
            or '-pooler' in host.split('.')[0] or not re.fullmatch(r'br-[a-z0-9-]{5,80}', branch)):
        raise ValueError('A direct Neon test hostname and branch ID are required.')
    if sha256(host.encode()).hexdigest() == neon_runtime.ENDPOINT_SHA256:
        raise ValueError('Protected runtime endpoint rejected as test target.')
    return host, branch


def credentials(ca, expected_host):
    path = ca.with_name('retail-neon-test.pgpass')
    neon_runtime.ordinary(path)
    passwords = {}
    allowed = {neon_runtime.ROLE, account_database.WRITER_ROLE}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line or line.startswith('#'):
            continue
        host, port, dbname, role, password = line.split(':', 4)
        if ((host, port, dbname) != (expected_host, '5432', 'neondb') or role not in allowed
                or role in passwords or not re.fullmatch(r'(?:\\.|[^:\\])+', password)):
            raise ValueError('Unexpected passfile entry.')
        passwords[role] = re.sub(r'\\(.)', r'\1', password)
    if set(passwords) != allowed or len(set(passwords.values())) != len(allowed):
        raise ValueError('Distinct branch credentials required.')
    return passwords


def expect(response, status):
    if response.status_code != status:
        print(f'{response.request.method} {response.request.url.path}: '
              f'HTTP {response.status_code}, expected {status}.')
        raise RuntimeError('Unexpected HTTP status.')
    return response.json() if response.content else None


@contextmanager
def test_profile(confirmed_branch=None):
    _, ca = neon_runtime.paths()
    if neon_runtime.required():
        raise RuntimeError('Isolated process and endpoint required.')
    host, branch = private_target(ca)
    if confirmed_branch is not None and confirmed_branch != branch:
        raise ValueError('The supplied branch does not match the private test target.')
    passwords = credentials(ca, host)
    pinned = sha256(host.encode()).hexdigest()
    config = dict(host=host, port=5432, dbname='neondb', user=neon_runtime.ROLE,
                  password=passwords[neon_runtime.ROLE], sslmode='verify-full', sslrootcert=str(ca))
    captured = []
    verify_writer = account_database.verify_writer

    def verify_isolated_writer(db, kwargs):
        verify_writer(db, kwargs)
        actual = db.execute("SELECT current_setting('neon.branch_id', true) AS branch").fetchone()
        if actual['branch'] != branch:
            raise RuntimeError('Writer is connected to an unexpected branch.')

    def capture_email(recipient, subject, body, **kwargs):
        captured.append((recipient, subject, body))
        return True

    settings = dict(ACCOUNT_WRITES_ENABLED='true', FRONTEND_URL=ORIGIN,
                    ACCOUNT_DB_PASSWORD=passwords[account_database.WRITER_ROLE])
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('PG', 'API_PG', 'NEON_'))}
    env.update(APP_ENV='test', DB_ENV='neon_development', ACCOUNT_WRITES_ENABLED='true')
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        stack.enter_context(patch.object(neon_runtime, 'paths', return_value=(
            ca.with_name('retail-neon-test-runtime.json'), ca)))
        stack.enter_context(patch.object(neon_runtime, 'ENDPOINT_SHA256', pinned))
        stack.enter_context(patch.object(neon_runtime, '_cached', config))
        # Restore patched credentials when the isolated profile exits, even across multiple HTTP clients.
        stack.enter_context(patch.object(neon_runtime, 'clear_credentials'))
        stack.enter_context(patch.object(neon_runtime, '_required', True))
        stack.enter_context(patch.object(account_database, 'account_settings', return_value=settings))
        stack.enter_context(patch.object(account_database, 'verify_writer', side_effect=verify_isolated_writer))
        stack.enter_context(patch.object(accounts, 'account_settings', return_value=settings))
        stack.enter_context(patch.object(email_service, 'send_email', side_effect=capture_email))
        stack.enter_context(patch('backend.order_email.send_email', side_effect=capture_email))
        stack.enter_context(patch.object(email_service.smtplib, 'SMTP',
                                         side_effect=AssertionError('Real SMTP forbidden.')))
        neon_runtime.validate_connection(config)
        yield captured


def preflight():
    with contextmanager(database.read_only_connection)() as db:
        database.check_database_readiness(db)
        unexpected = db.execute("""
            SELECT EXISTS (SELECT 1 FROM public.users WHERE email NOT LIKE %s)
                OR EXISTS (SELECT 1 FROM public.products WHERE stock_code <> %s)
                OR EXISTS (
                    SELECT 1 FROM public.customers
                    WHERE ROW(source_customer_id, first_name, last_name, email, country, city,
                              address, phone, identity_data_source, user_id)
                          IS DISTINCT FROM ROW(%s, 'Synthetic', 'Fixture', %s, 'Test Country',
                              'Test City', '1 Test Street', NULL::varchar, 'synthetic', NULL::bigint)
                )
                OR EXISTS (SELECT 1 FROM public.invoices) AS found
        """, ('codex-%@example.test', STOCK_CODE, CUSTOMER_FIXTURE_ID, CUSTOMER_FIXTURE_EMAIL)).fetchone()
        if unexpected['found']:
            raise RuntimeError('Unexpected existing data on isolated target.')
        product = db.execute("""
            SELECT product_id FROM public.products
            WHERE stock_code=%s AND is_active AND unit_price=2.50
        """, (STOCK_CODE,)).fetchone()
    with account_database.account_connection() as db:
        db.execute('SELECT order_id, request_hash FROM public.customer_orders LIMIT 0')
    return product


def exercise(product, captured):
    run = uuid4().hex
    email = f'codex-customer-{run}@example.test'
    staff_email = f'codex-supervisor-{run}@example.test'
    initial = uuid4().hex
    changed = uuid4().hex
    reset = uuid4().hex
    customer = dict(first_name='Synthetic', last_name='Customer', email=email, password=initial)
    staff = dict(customer, email=staff_email, last_name='Supervisor')
    accounts.create_account(RegisterRequest(**staff), 'supervisor')

    with TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                    client=('127.0.0.1', 50115)) as client:
        def login(address, password, status=200):
            return expect(client.post('/api/auth/login', json=dict(email=address, password=password)), status)

        expect(client.get('/api/ready'), 200)
        expect(client.post('/api/auth/register', json=customer), 201)
        assert login(email, initial)['role'] == 'customer'
        expect(client.get('/api/customers'), 403)
        expect(client.get('/api/catalog/products'), 200)
        assert expect(client.get('/api/auth/me'), 200)['email'] == email
        expect(client.post('/api/auth/change-password',
                           json=dict(current_password=initial, new_password=changed)), 200)
        login(email, initial, 401)
        login(email, changed)
        captured.clear()
        expect(client.post('/api/auth/forgot-password', json={'email': email}), 202)
        links = [re.search(r'/reset-password#token=([A-Za-z0-9_-]{43})', body)
                 for recipient, _, body in captured if recipient == email]
        token, = [link.group(1) for link in links if link]
        expect(client.post('/api/auth/reset-password', json=dict(token=token, new_password=reset)), 200)
        expect(client.post('/api/auth/reset-password', json=dict(token=token, new_password=reset)), 400)
        login(email, changed, 401)
        customer_id = login(email, reset)['user_id']
        payload = dict(request_id=str(uuid4()), address='1 Test Street', city='Test City',
                       postal_code='10000', country='Test Country', phone='+383 44 123456',
                       payment_method='cash', delivery=dict(first_name='Synthetic',
                       last_name='Customer', courier='ylli'), items=[
                           dict(product_id=product['product_id'], quantity=3, unit_price='2.50')])
        receipt = expect(client.post('/api/my/orders', json=payload), 201)
        assert receipt['total'] == '7.50'
        with account_database.account_connection() as db:
            stored = db.execute("""
                SELECT order_id, total FROM public.customer_orders WHERE user_id=%s AND request_id=%s
            """, (customer_id, payload['request_id'])).fetchone()
            assert str(stored['order_id']) == receipt['order_id']
        assert expect(client.post('/api/my/orders', json=payload), 201) == receipt
        with closing(TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                                client=('127.0.0.1', 50116), cookies=client.cookies)) as fresh_client:
            reloaded = expect(fresh_client.get('/api/auth/me'), 200)
            assert reloaded['user_id'] == customer_id and reloaded['email'] == email
            assert expect(fresh_client.post('/api/my/orders', json=payload), 201) == receipt
        assert login(staff_email, initial)['role'] == 'supervisor'
        customers = expect(client.get('/api/customers', params={'search': CUSTOMER_FIXTURE_ID}), 200)
        assert customers['total'] == 1, 'Add the approved synthetic customer fixture.'
        customer_row, = customers['items']
        assert customer_row['original_customer_id'] == CUSTOMER_FIXTURE_ID
        assert expect(client.get(f"/api/customers/{customer_row['customer_id']}"), 200) == customer_row
        expect(client.post('/api/my/orders', json=payload), 403)


def exercise_team():
    with account_database.account_connection() as db:
        account_database.require_team_grants(db)
    run = uuid4().hex
    password = uuid4().hex
    admin_email = f'codex-team-admin-{run}@example.test'
    member_email = f'codex-team-member-{run}@example.test'
    original = dict(first_name='Synthetic', last_name='Team', email=admin_email, password=password)
    admin = accounts.create_account(RegisterRequest(**original), 'super_admin')
    with TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                    client=('127.0.0.1', 50117)) as client:
        expect(client.get('/api/auth/accounts'), 401)
        expect(client.post('/api/auth/login', json=dict(email=admin_email, password=password)), 200)
        collection = '/api/auth/accounts'
        created = expect(client.post(collection, json=dict(original, email=member_email, role='supervisor')), 201)
        target = f"{collection}/{created['user_id']}"
        params = dict(search=run, sort='email', direction='desc', page_size=1)
        first = expect(client.get(collection, params=params), 200)
        second = expect(client.get(collection, params=dict(params, page=2)), 200)
        assert first['total'] == second['total'] == 2
        assert first['items'][0]['email'] == member_email and second['items'][0]['email'] == admin_email
        assert set(first['items'][0]) == {'user_id', 'first_name', 'last_name', 'email', 'role', 'is_active'}
        expect(client.get(collection, params={'sort': 'password_hash'}), 422)
        expect(client.delete(f"{collection}/{admin['user_id']}"), 409)
        with closing(TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                                client=('127.0.0.1', 50118))) as member:
            expect(member.post('/api/auth/login', json=dict(email=member_email, password=password)), 200)
            expect(member.get(collection), 403)
            expect(member.delete(target), 403)
            changed = dict(first_name='Updated', last_name='Team', email=member_email,
                           role='payment_admin', is_active=True)
            expect(member.patch(target, json=changed), 403)
            expect(client.patch(target, json=dict(changed, role='unknown')), 422)
            expect(client.patch(target, json=dict(changed, email=admin_email)), 409)
            expect(client.patch(target, json=changed), 200)
            expect(member.get('/api/auth/me'), 401)
            filtered = expect(client.get(collection, params=dict(search=run, role='payment_admin', status='active')), 200)
            assert filtered['total'] == 1 and filtered['items'][0]['first_name'] == 'Updated'
            expect(client.delete(target), 204)
            expect(member.post('/api/auth/login', json=dict(email=member_email, password=password)), 401)
            with closing(TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                                    client=('127.0.0.1', 50119), cookies=client.cookies)) as fresh:
                inactive = expect(fresh.get(collection, params=dict(search=run, status='inactive')), 200)
                assert inactive['total'] == 1 and inactive['items'][0]['user_id'] == created['user_id']
                expect(fresh.patch(target, json=changed), 200)
                active = expect(fresh.get(collection, params=dict(search=run, status='active')), 200)
                assert active['total'] == 2
            restored = expect(member.post('/api/auth/login', json=dict(email=member_email, password=password)), 200)
            assert restored['role'] == 'payment_admin'


def exercise_history(product):
    with contextmanager(database.read_only_connection)() as connection:
        connection.execute('''SELECT order_id,user_id,request_id,items,total,created_at,payment_method
            FROM public.customer_orders LIMIT 0''')
    token, password = uuid4().hex, uuid4().hex
    owner, other = [f'codex-history-{role}-{token}@example.test' for role in ('owner', 'other')]
    with TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                    client=('127.0.0.1', 50131)) as client:
        for email in (owner, other):
            expect(client.post('/api/auth/register', json=dict(first_name='Synthetic', last_name='History',
                email=email, password=password)), 201)
        expect(client.post('/api/auth/login', json=dict(email=owner, password=password)), 200)
        orders = '/api/my/orders'
        payload = dict(request_id=str(uuid4()), address='1 Test Street', city='Test City',
                       postal_code='10000', country='Test Country', phone='+383 44 123456',
                       payment_method='card', delivery=dict(first_name='Synthetic', last_name='History', courier='mali'),
                       location=dict(latitude=42.66, longitude=21.16),
                       items=[dict(product_id=product['product_id'], quantity=2, unit_price='1.00')])
        expect(client.post(orders, json=payload), 409)
        quote = expect(client.post(orders + '/quote', json={'items': [
            *payload['items'], dict(product_id=9223372036854775807, quantity=1, unit_price='1.00')]}), 200)
        assert quote[0]['available'] and quote[0]['unit_price'] == '2.50'
        assert not quote[1]['available']
        payload['items'][0]['unit_price'] = quote[0]['unit_price']
        with closing(TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                                client=('127.0.0.1', 50132), cookies=client.cookies)) as retry:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [pool.submit(instance.post, orders, json=payload) for instance in (client, retry)]
                first, second = [expect(result.result(), 201) for result in results]
            assert first == second and first['total'] == '5.00'
            detail = f"{orders}/{first['order_id']}"
            reference = f"{orders}/requests/{payload['request_id']}"
            recovered = expect(retry.get(reference), 200)
            assert recovered['order_id'] == first['order_id']
            expect(retry.get(orders, params={'page':1, 'page_size':1}), 200)
            expect(retry.post(orders, json=dict(payload, payment_method='cash')), 409)
        expect(client.post('/api/auth/logout'), 204)
        expect(client.get(detail), 401)
        expect(client.post('/api/auth/login', json=dict(email=other, password=password)), 200)
        expect(client.get(detail), 404)
        expect(client.get(reference), 404)
        assert expect(client.get(orders), 200)['total'] == 0
        expect(client.post('/api/auth/login', json=dict(email=owner, password=password)), 200)
        assert expect(client.get(orders), 200)['total'] == 1
        receipt = expect(client.get(detail), 200)
        assert receipt['items'][0]['unit_price'] == '2.50' and receipt['items'][0]['quantity'] == 2
        assert receipt['status'] == 'pending' and 'request_hash' not in receipt
        assert receipt['delivery_latitude'] == 42.66 and receipt['delivery_longitude'] == 21.16
        assert recovered['status'] == 'recorded' and 'user_id' not in recovered and 'address' not in recovered
        admin = f'codex-history-admin-{token}@example.test'
        accounts.create_account(RegisterRequest(first_name='Synthetic', last_name='History',
                                                email=admin, password=password), 'super_admin')
        expect(client.post('/api/auth/login', json=dict(email=admin, password=password)), 200)
        listing = expect(client.get('/api/staff/orders', params={'page': 1, 'page_size': 12}), 200)
        assert any(order['order_id'] == first['order_id'] for order in listing['items'])
        status_path = f"/api/staff/orders/{first['order_id']}/status"
        expect(client.patch(status_path, json={'status': 'shipped'}), 409)
        assert expect(client.patch(status_path, json={'status': 'confirmed'}), 200)['status'] == 'confirmed'
        expect(client.post('/api/auth/login', json=dict(email=owner, password=password)), 200)
        assert expect(client.get(detail), 200)['status'] == 'confirmed'


def exercise_finance(product):
    with contextmanager(database.read_only_connection)() as connection:
        expenses_ready = connection.execute(
            "SELECT to_regclass('public.expenses') IS NOT NULL AS ready").fetchone()['ready']
    suffix, password = uuid4().hex, uuid4().hex
    admin, customer = (f'codex-finance-{role}-{suffix}@example.test' for role in ('admin', 'customer'))
    accounts.create_account(RegisterRequest(first_name='Synthetic', last_name='Finance',
                            email=admin, password=password), 'super_admin')
    with TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                    client=('127.0.0.1', 50171)) as client:
        expect(client.post('/api/auth/register', json=dict(first_name='Synthetic',
               last_name='Customer', email=customer, password=password)), 201)
        expect(client.post('/api/auth/login', json=dict(email=admin, password=password)), 200)
        today = datetime.now(timezone.utc).date()
        report_path, expenses = '/api/finance/report', '/api/finance/expenses'
        filters = dict(start=today.isoformat(), end=today.isoformat(), group='day')
        before = expect(client.get(report_path, params=filters), 200)
        expense = dict(category='Synthetic', description=f'Finance fixture {suffix}', amount='19.95',
                       expense_date='2099-11-28')
        with closing(TestClient(app, base_url=ORIGIN, headers={'Origin':ORIGIN},
                                client=('127.0.0.1', 50172))) as buyer:
            expect(buyer.post('/api/auth/login', json=dict(email=customer, password=password)), 200)
            expect(buyer.get(report_path), 403)
            expect(buyer.post(expenses, json=expense), 403)
            expect(buyer.post('/api/my/orders', json=dict(request_id=str(uuid4()), address='1 Test Street',
                city='Test City', postal_code='10000', country='Test Country', phone='+383 44 123456',
                payment_method='cash', items=[dict(product_id=product['product_id'],
                                                   quantity=2, unit_price='2.50')])), 201)
        after = expect(client.get(report_path, params=filters), 200)
        assert after['order_count'] == before['order_count'] + 1
        assert Decimal(after['order_value']) - Decimal(before['order_value']) == Decimal('5.00')
        assert after['orders'][-1]['period'] == today.isoformat()
        assert after['top_products'][0]['product_id'] == product['product_id']
        for group in ('month','year'):
            grouped = expect(client.get(report_path, params=dict(filters, group=group)), 200)
            assert grouped['order_count'] == after['order_count'] and grouped['order_value'] == after['order_value']
        tomorrow = (today + timedelta(days=1)).isoformat()
        empty = expect(client.get(report_path, params=dict(start=tomorrow, end=tomorrow, group='day')), 200)
        assert empty['order_count'] == 0 and Decimal(empty['order_value']) == 0
        print('PASS: live order totals, highest-volume product, UTC period boundaries and customer denial.')
        if not expenses_ready:
            assert after['expenses'] is None and after['expense_total'] is None
            print('Expense migration unavailable; no expense writes attempted.')
            return False
        created = expect(client.post(expenses, json=expense), 201)
        target = f"{expenses}/{created['expense_id']}"
        expect(client.patch(target, json=dict(expense, amount='20.05')), 200)
        dates = dict(start=expense['expense_date'], end=expense['expense_date'], group='day')
        with closing(TestClient(app, base_url=ORIGIN, headers={'Origin':ORIGIN},
                                client=('127.0.0.1', 50173), cookies=client.cookies)) as fresh:
            listing = expect(fresh.get(expenses), 200)
            assert any(row['expense_id'] == created['expense_id'] and row['amount'] == '20.05'
                       for row in listing['items'])
            updated_total = Decimal(expect(fresh.get(report_path, params=dates), 200)['expense_total'])
            assert expect(fresh.delete(target), 200)['cancelled_at']
            expect(fresh.patch(target, json=expense), 409)
            cancelled = expect(fresh.get(expenses, params={'status':'cancelled'}), 200)
            assert any(row['expense_id'] == created['expense_id'] for row in cancelled['items'])
            assert updated_total - Decimal(expect(fresh.get(report_path, params=dates), 200)['expense_total']) == Decimal('20.05')
        return True



def exercise_inventory(product):
    product_id = product['product_id']
    with contextmanager(database.read_only_connection)() as db:
        ready = db.execute("""SELECT EXISTS (
            SELECT 1 FROM pg_attribute WHERE attrelid='public.products'::regclass
            AND attname='stock_quantity' AND NOT attisdropped) AS ready""").fetchone()
        if not ready['ready']:
            raise RuntimeError('Inventory migration is not installed.')

    def stock(db):
        return db.execute('SELECT stock_quantity FROM public.products WHERE product_id=%s',
                          (product_id,)).fetchone()['stock_quantity']

    with account_database.account_connection() as db:
        before = stock(db)
        try:
            with db.transaction():
                db.execute('UPDATE public.products SET stock_quantity=-1 WHERE product_id=%s', (product_id,))
        except CheckViolation as exc:
            assert exc.diag.constraint_name == 'products_stock_quantity_check'
        else:
            raise AssertionError('Negative stock was accepted.')
        with db.transaction(force_rollback=True):
            legacy = db.execute("""SELECT order_id FROM public.customer_orders
                WHERE status='pending' AND items @> '[{"stock_code":"CODEX-E2E-250"}]'::jsonb
                ORDER BY order_id LIMIT 1""").fetchone()
            assert legacy, 'A pre-migration synthetic order is required.'
            db.execute("UPDATE public.customer_orders SET status='cancelled' WHERE order_id=%s",
                       (legacy['order_id'],))
            assert stock(db) == before
        assert stock(db) == before
    print('PASS: negative stock and legacy cancellation.', flush=True)

    suffix, password = uuid4().hex, uuid4().hex
    identities = {role: f'codex-stock-{role}-{suffix}@example.test'
                  for role in ('super_admin', 'supervisor', 'customer')}
    for role, email in identities.items():
        accounts.create_account(RegisterRequest(first_name='Synthetic', last_name='Inventory',
                                email=email, password=password), role)

    def client(role, port):
        instance = TestClient(app, base_url=ORIGIN, headers={'Origin': ORIGIN},
                              client=('127.0.0.1', port))
        expect(instance.post('/api/auth/login', json={'email': identities[role], 'password': password}), 200)
        return instance

    with ExitStack() as stack:
        admin = stack.enter_context(closing(client('super_admin', 50201)))
        viewer = stack.enter_context(closing(client('supervisor', 50202)))
        buyer = stack.enter_context(closing(client('customer', 50203)))
        second = stack.enter_context(closing(client('customer', 50204)))
        path = f'/api/inventory/{product_id}'
        params = {'search': STOCK_CODE, 'low_stock': 'true'}

        def available():
            listing = expect(admin.get('/api/inventory', params={'search': STOCK_CODE}), 200)
            row, = listing['items']
            return row['stock_quantity']

        for restricted in (viewer, buyer):
            expect(restricted.get('/api/inventory'), 403)
            expect(restricted.patch(path, json={'expected_quantity': before, 'stock_quantity': 6}), 403)
        expect(admin.patch(path, json={'expected_quantity': before, 'stock_quantity': -1}), 422)
        expect(admin.patch(path, json={'expected_quantity': before + 1, 'stock_quantity': 6}), 409)
        expect(admin.patch(path, json={'expected_quantity': before, 'stock_quantity': 6}), 200)
        assert available() == 6 and expect(admin.get('/api/inventory', params=params), 200)['total'] == 0

        def order(quantity):
            return dict(request_id=str(uuid4()), address='1 Test Street', city='Test City',
                        postal_code='10000', country='Test Country', phone='+383 44 123456',
                        payment_method='cash', items=[dict(product_id=product_id,
                                                           quantity=quantity, unit_price='2.50')])

        orders = '/api/my/orders'
        payload = order(2)
        simple = expect(buyer.post(orders, json=payload), 201)
        assert available() == 4
        assert expect(buyer.post(orders, json=payload), 201) == simple
        assert available() == 4
        simple_status = f"/api/staff/orders/{simple['order_id']}/status"
        for _ in range(2):
            expect(admin.patch(simple_status, json={'status': 'cancelled'}), 200)
            assert available() == 6
        expect(buyer.post(orders, json=order(7)), 409)
        assert available() == 6
        print('PASS: 6 to 4 to 6, idempotent replay, repeated cancellation and insufficient stock.', flush=True)

        # The valid first line is processed before the missing product fails.
        request_id = uuid4()
        lines = [{'product_id': product_id, 'quantity': 2},
                 {'product_id': 9223372036854775807, 'quantity': 1}]
        buyer_id = int(expect(buyer.get('/api/auth/me'), 200)['user_id'])
        with account_database.account_connection() as db:
            try:
                with db.transaction():
                    db.execute("""INSERT INTO public.customer_orders
                        (user_id,request_id,request_hash,address,city,postal_code,country,phone,payment_method,items,total)
                        VALUES (%s,%s,%s,'1 Test Street','Test City','10000','Test Country',
                                '+383 44 123456','cash',%s,7.50)""",
                        (buyer_id, request_id, 'synthetic-partial-rollback', Jsonb(lines)))
            except CheckViolation as exc:
                assert exc.diag.constraint_name == 'customer_orders_stock_available'
            else:
                raise AssertionError('The invalid second order line was accepted.')
            assert stock(db) == 6
            assert db.execute('SELECT count(order_id) AS total FROM public.customer_orders WHERE request_id=%s',
                              (request_id,)).fetchone()['total'] == 0
        print('PASS: failing second line leaves neither an order nor a partial reservation.', flush=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            adjustment = pool.submit(admin.patch, path, json={'expected_quantity': 6, 'stock_quantity': 5})
            checkout = pool.submit(buyer.post, orders, json=order(2))
            adjusted = adjustment.result()
            competing = expect(checkout.result(), 201)
        assert adjusted.status_code in (200, 409)
        quantity_after_race = 3 if adjusted.status_code == 200 else 4
        assert available() == quantity_after_race
        expect(admin.patch(f"/api/staff/orders/{competing['order_id']}/status", json={'status': 'cancelled'}), 200)
        restored = quantity_after_race + 2
        assert available() == restored
        expect(admin.patch(path, json={'expected_quantity': restored, 'stock_quantity': 6}), 200)
        print('PASS: manual adjustment versus checkout, without a lost stock update.', flush=True)

        payloads = [order(5), order(5)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = [pool.submit(instance.post, orders, json=payload)
                      for instance, payload in zip((buyer, second), payloads)]
            results = [write.result() for write in writes]
        assert sorted(response.status_code for response in results) == [201, 409]
        successful = next(i for i, response in enumerate(results) if response.status_code == 201)
        receipt = results[successful].json()
        assert available() == 1
        assert expect(admin.get('/api/inventory', params=params), 200)['items'][0]['stock_quantity'] == 1
        assert expect(buyer.post(orders, json=payloads[successful]), 201) == receipt
        assert available() == 1
        expect(buyer.post(orders, json=order(2)), 409)
        quote = expect(buyer.post(orders + '/quote', json={'items': order(2)['items']}), 200)
        assert quote == [dict(product_id=product_id, available=False, unit_price=None)]

        status = f"/api/staff/orders/{receipt['order_id']}/status"
        for _ in range(2):
            expect(admin.patch(status, json={'status': 'cancelled'}), 200)
            assert available() == 6
        expect(admin.patch(status, json={'status': 'pending'}), 409)
        # A direct status cycle in a rolled-back transaction must not recreate a reservation.
        with account_database.account_connection() as db, db.transaction(force_rollback=True):
            for value in ('pending', 'cancelled'):
                db.execute('UPDATE public.customer_orders SET status=%s WHERE order_id=%s',
                           (value, receipt['order_id']))
            assert stock(db) == 6


def main():
    if not __debug__:
        print('Run without Python optimization so all checks are enforced.')
        return 2
    args = sys.argv[1:]
    if args and (len(args) != 2 or args[0] not in MODES):
        print('Usage: python -m tools.verify_neon_write_test [--execute|--team|--orders|--finance|--inventory BRANCH_ID]')
        return 2
    mode, branch = args if args else (None, None)
    stage = 'profile'
    try:
        with test_profile(branch) as captured:
            if branch:
                stage = 'server branch identity'
                with contextmanager(database.read_only_connection)() as db:
                    identity = db.execute(
                        "SELECT current_setting('neon.branch_id', true) AS branch").fetchone()
                    if identity['branch'] != branch:
                        raise RuntimeError('Server reported an unexpected branch.')
            stage = 'read-only preflight'
            product = preflight()
            print('Isolated Neon target: TLS, database schema and restricted roles verified.')
            if not product:
                print(f'Missing synthetic product {STOCK_CODE} priced at 2.50.')
                return 2
            if mode == '--inventory':
                stage = 'isolated inventory checks'
                exercise_inventory(product)
                print('PASS: inventory constraints, legacy orders, roles, contention, release and readback.')
            elif mode == '--finance':
                stage = 'isolated finance checks'
                if not exercise_finance(product):
                    return 2
                print('PASS: expense creation, edit, durable readback, cancellation and exclusion from totals.')
            elif mode == '--orders':
                stage = 'isolated order history checks'
                exercise_history(product)
                print('PASS: conflict, concurrent replay, persistent receipt and owner-only history.')
            elif mode == '--team':
                stage = 'isolated team checks'
                exercise_team()
                print('PASS: team creation, global listing, role controls, edit, deactivation and reactivation.')
            elif mode == '--execute':
                stage = 'isolated write checks'
                exercise(product, captured)
                print('PASS: account lifecycle, role boundaries, order commit and fresh-client readback.')
            return 0
    except FileNotFoundError:
        print('Isolated target profile, test passfile or pinned CA file missing.')
        return 1
    except Exception as exc:
        print(f'Isolated Neon target: {stage} failed ({type(exc).__name__}).')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
