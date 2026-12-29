"""Run authenticated expense API checks on a fresh, disposable PostgreSQL cluster."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
from unittest.mock import patch

import psycopg
from psycopg import sql
from fastapi.testclient import TestClient

from backend import auth
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {
    'expense_manager': 'expense@example.test',
    'super_admin': 'admin@example.test',
    'supervisor': 'supervisor@example.test',
    'customer': 'customer@example.test',
}


@contextmanager
def cluster(bin_dir):
    with tempfile.TemporaryDirectory(prefix='retail-expense-test-') as tmp:
        base = Path(tmp)
        data = base / 'data'
        identity = 'retail_fixture_owner'
        password = secrets.token_hex(20)
        secret = base / 'init-password'
        secret.write_text(password, encoding='ascii')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        env = dict(os.environ, PGPASSWORD=password)

        def run(program, *args):
            binary = bin_dir / (program + ('.exe' if os.name == 'nt' else ''))
            subprocess.run([str(binary), *map(str, args)], cwd=ROOT,
                           check=True, env=env, stdout=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

        run('initdb', '-D', data, '-U', identity, '--auth=scram-sha-256', f'--pwfile={secret}')
        secret.unlink()
        run('pg_ctl', '-D', data, '-l', base / 'postgres.log', '-o', f'-h 127.0.0.1 -p {port}', '-w', 'start')
        try:
            run('psql', '-X', '-h', '127.0.0.1', '-p', port, '-U', identity,
                '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-f', 'database/schema.sql',
                '-f', 'database/migrations/001_account_security.sql',
                '-f', 'database/migrations/003_expense_workspace.sql',
                '-f', 'database/migrations/004_expense_access.sql')
            yield dict(host='127.0.0.1', port=port, dbname='postgres', user=identity, password=password)
        finally:
            run('pg_ctl', '-D', data, '-m', 'fast', '-w', 'stop')


def result(client, method, path, status, **kwargs):
    response = client.request(method, path, **kwargs)
    assert response.status_code == status, (method, path, response.status_code, response.text)
    return response


def sign_in(client, role, password):
    result(client, 'POST', '/api/auth/login', 200, json={'email': FIXTURES[role], 'password': password})


def exercise(owner):
    roles = ('retail_fixture_reader', 'retail_expense_reader', 'retail_expense_writer')
    passwords = {role: secrets.token_hex(20) for role in roles}
    login_password = secrets.token_hex(20)
    with psycopg.connect(**owner) as db:
        db.execute('CREATE ROLE retail_fixture_reader LOGIN NOINHERIT')
        db.execute('GRANT SELECT ON public.users,public.products,public.customers,public.invoices,public.invoice_items TO retail_fixture_reader')
        for role, password in passwords.items():
            db.execute(sql.SQL('ALTER ROLE {} LOGIN PASSWORD {}').format(sql.Identifier(role), sql.Literal(password)))
        encoded = auth.hash_password(login_password)
        for role, email in FIXTURES.items():
            db.execute('''INSERT INTO public.users (first_name,last_name,email,password_hash,role,is_active)
                VALUES ('Expense','Fixture',%s,%s,%s,true)''', (email, encoded, role))
        db.execute('INSERT INTO public.products (stock_code,description) VALUES (%s,%s)', ('FIXTURE-1', 'Original product'))
    settings = {
        'APP_ENV': 'test', 'DB_ENV': 'local', 'PGHOST': owner['host'],
        'PGPORT': str(owner['port']), 'PGDATABASE': owner['dbname'],
        'API_PGUSER': roles[0], 'API_PGPASSWORD': passwords[roles[0]],
        'EXPENSE_WORKSPACE_ENABLED': 'true',
        'EXPENSE_DB_READER_PASSWORD': passwords[roles[1]],
        'EXPENSE_DB_WRITER_PASSWORD': passwords[roles[2]],
    }
    with patch.dict(os.environ, settings, clear=True), patch.object(auth, 'notify_account_event'):
        def browser():
            return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50500))

        with browser() as manager:
            result(manager, 'GET', '/api/expenses', 401)
            sign_in(manager, 'expense_manager', login_password)
            category = result(manager, 'POST', '/api/expenses/lookups/categories', 201,
                              json={'name': 'Transport'}).json()['category_id']
            supplier = result(manager, 'POST', '/api/expenses/lookups/suppliers', 201,
                              json={'name': 'Fixture carrier'}).json()['supplier_id']
            budget = dict(category_id=category, period_kind='monthly', period_start='2026-11-01',
                          amount='50.00', currency='GBP')
            result(manager, 'POST', '/api/expenses/budgets', 201, json=budget)
            result(manager, 'POST', '/api/expenses/budgets', 409, json=budget)
            payload = dict(title='=Fixture shipment', category_id=category, supplier_id=supplier,
                           amount='12.35', currency='GBP', expense_date='2026-11-22')
            expense = result(manager, 'POST', '/api/expenses', 201, json=payload).json()['expense_id']
            url = f'/api/expenses/{expense}'
            result(manager, 'PUT', url, 200, json={**payload, 'amount': '12.36'})
            result(manager, 'POST', url + '/submit', 200)
            result(manager, 'POST', url + '/decision', 403, json={'status': 'approved'})
            result(manager, 'POST', url + '/payment', 409, json={'method': 'bank transfer'})
            result(manager, 'POST', '/api/expenses', 403, json=payload, headers={'Origin': 'https://example.test'})
            result(manager, 'GET', '/api/products', 403)
            result(manager, 'POST', '/api/auth/logout', 204)
        with browser() as admin:
            sign_in(admin, 'super_admin', login_password)
            assert result(admin, 'GET', '/api/expenses?status=submitted', 200).json()['total'] == 1
            result(admin, 'POST', url + '/decision', 200, json={'status': 'approved'})
            result(admin, 'POST', url + '/decision', 409, json={'status': 'approved'})
            assert len(result(admin, 'GET', '/api/expenses/audit', 200).json()) >= 6
        with browser() as supervisor:
            sign_in(supervisor, 'supervisor', login_password)
            found = result(supervisor, 'GET', url, 200).json()
            assert found['approval_status'] == 'approved' and found['amount'] == '12.36'
            result(supervisor, 'POST', '/api/expenses', 403, json=payload)
            result(supervisor, 'GET', '/api/expenses/audit', 403)
            exported = result(supervisor, 'GET', '/api/expenses/export.csv', 200)
            assert "'=Fixture shipment" in exported.text
            assert result(supervisor, 'GET', '/api/expenses/budgets', 200).json()[0]['remaining'] == '37.64'
        with browser() as manager:
            sign_in(manager, 'expense_manager', login_password)
            assert result(manager, 'GET', url, 200).json()['history'][-1]['status'] == 'approved'
            result(manager, 'POST', url + '/payment', 200, json={'method': 'bank transfer'})
            result(manager, 'POST', url + '/payment', 409, json={'method': 'bank transfer'})
            rejected_id = result(manager, 'POST', '/api/expenses', 201, json=payload).json()['expense_id']
            rejected_url = f'/api/expenses/{rejected_id}'
            result(manager, 'POST', rejected_url + '/submit', 200)
        with browser() as admin:
            sign_in(admin, 'super_admin', login_password)
            result(admin, 'POST', rejected_url + '/decision', 422, json={'status': 'rejected'})
            result(admin, 'POST', rejected_url + '/decision', 200, json={'status': 'rejected', 'note': 'Missing receipt'})
        with browser() as customer:
            sign_in(customer, 'customer', login_password)
            result(customer, 'GET', url, 403)
            result(customer, 'GET', '/api/catalog/products', 200)
    for role in roles[1:]:
        with psycopg.connect(**{**owner, 'user': role, 'password': passwords[role]}) as db:
            try:
                db.execute("UPDATE public.products SET description='Rejected'")
                raise AssertionError('An expense identity can modify retail records')
            except psycopg.errors.InsufficientPrivilege:
                db.rollback()
        if role == roles[1]:
            with psycopg.connect(**{**owner, 'user': role, 'password': passwords[role]}) as db:
                try:
                    db.execute("UPDATE retail_expense.expenses SET title='Rejected'")
                    raise AssertionError('The reader can modify expenses')
                except psycopg.errors.InsufficientPrivilege:
                    db.rollback()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pg_bin', type=Path)
    args = parser.parse_args()
    with cluster(args.pg_bin) as target:
        exercise(target)
    print('PASS: PostgreSQL expense workflow, role isolation, persistence, budgets, audit and CSV.')
