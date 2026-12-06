"""Verify migration 011 on a fresh, disposable PostgreSQL cluster."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
from tempfile import TemporaryDirectory, gettempdir
from unittest.mock import patch

import psycopg
from psycopg import errors
from psycopg.rows import dict_row
from fastapi.testclient import TestClient

from backend import auth, session_store
from backend.main import app


def verify(connect):
    migration = Path(__file__).resolve().parents[1] / 'database/migrations/011_persistent_security.sql'
    with connect() as db:
        db.execute("""
            CREATE ROLE retail_account_writer NOLOGIN;
            CREATE TABLE users (user_id bigint PRIMARY KEY);
            INSERT INTO users VALUES (1), (2);
        """)
        db.commit()
        db.execute(migration.read_text(encoding='ascii'))
    print('PASS: migration and user foreign keys')

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    current, other, foreign = [secrets.token_hex(32) for _ in range(3)]
    with patch.object(session_store, 'account_connection', writer):
        session_store.create(current, 1, 0, 1800, None)
        session_store.create(other, 1, 0, 1800, None)
        session_store.create(foreign, 2, 0, 1800, None)
        assert session_store.get(current) == {'user_id': 1, 'credential_version': 0}
        assert [row['current'] for row in session_store.list_for(1, 0, current)] == [True, False]
        assert all(set(row) == {'current', 'started_at', 'expires_at'} for row in session_store.list_for(1, 0, current))
        try:
            session_store.create(current, 2, 0, 1800, foreign)
        except errors.UniqueViolation:
            pass
        else:
            raise AssertionError('Duplicate session digest accepted')
        assert session_store.get(foreign)
        assert len(session_store.audit_entries()) == 3
        print('PASS: fresh connections, scoped listing and duplicate rollback')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(session_store.revoke_others, 1, 0, current) for _ in range(2)]
            for result in results:
                result.result()
        assert not session_store.get(other)
        assert session_store.get(current) and session_store.get(foreign)
        assert [row['action'] for row in session_store.audit_entries()].count('revoke_other_sessions') == 1
        session_store.revoke(current, audit=True)
        session_store.revoke(current, audit=True)
        assert not session_store.get(current)
        assert [row['action'] for row in session_store.audit_entries()].count('logout') == 1
        print('PASS: concurrent revocation, owner isolation and idempotent logout')
        for command in ('UPDATE security_audit SET action=action', 'DELETE FROM security_audit',
                        'TRUNCATE security_audit', 'UPDATE user_sessions SET user_id=2'):
            try:
                with writer() as db:
                    db.execute(command)
            except errors.InsufficientPrivilege:
                continue
            raise AssertionError('Restricted role accepted: ' + command)
        print('PASS: audit tamper protection and restricted session grants')
    return foreign


def verify_api(connect):
    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    password = secrets.token_urlsafe(24)
    digest = auth.hash_password(password)
    users = {
        index: {'user_id': index, 'first_name': 'Synthetic', 'last_name': 'Test',
                'email': role + '@example.test', 'role': role, 'is_active': True,
                'password_hash': digest, 'credential_version': 0}
        for index, role in enumerate(('super_admin', 'customer'), 1)
    }
    with patch.object(session_store, 'account_connection', writer), \
         patch.object(session_store, 'enabled', return_value=True), \
         patch.object(auth, 'user_by_id', side_effect=users.get), \
         patch.object(auth, 'user_by_email', side_effect=lambda email: next(
             (user for user in users.values() if user['email'] == email), None)), \
         patch.object(auth, 'notify_account_event'), \
         TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 52001)) as admin, \
         TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 52002)) as customer:
        for client, user in ((admin, users[1]), (customer, users[2])):
            response = client.post('/api/auth/login', json={'email': user['email'], 'password': password})
            assert response.status_code == 200, response.status_code
            assert client.get('/api/auth/me').json()['role'] == user['role']
        assert admin.get('/api/auth/security-audit').status_code == 200
        assert customer.get('/api/auth/security-audit').status_code == 403
        users[2]['credential_version'] = 1
        assert customer.get('/api/auth/me').status_code == 401
        assert admin.post('/api/auth/logout').status_code == 204
        assert admin.get('/api/auth/me').status_code == 401
    print('PASS: FastAPI cookies, role authorization and credential-version invalidation with PostgreSQL sessions')


def main(check=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pg-bin', required=True, type=Path)
    args = parser.parse_args()
    bin_dir = args.pg_bin.resolve(strict=True)
    suffix = '.exe' if os.name == 'nt' else ''
    with TemporaryDirectory(prefix='retail-security-test-') as temp:
        root = Path(temp).resolve()
        assert root.parent == Path(gettempdir()).resolve()
        data = root / 'data'
        assert not data.exists()
        pwfile = root / 'password'
        password = secrets.token_urlsafe(32)
        pwfile.write_text(password + '\n', encoding='ascii')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        def run(program, *params):
            subprocess.run([str(bin_dir / (program + suffix)), *map(str, params)], check=True,
                           stdout=subprocess.DEVNULL, timeout=55)
        run('initdb', '-D', data, '-U', 'retail_test_owner', '--auth=scram-sha-256',
            '--pwfile', pwfile, '--encoding=UTF8', '--locale=C')
        options = f'-h 127.0.0.1 -p {port}'
        run('pg_ctl', 'start', '-D', data, '-l', root / 'server.log', '-o', options, '-w')
        def connect():
            return psycopg.connect(host='127.0.0.1', port=port, dbname='postgres',
                                   user='retail_test_owner', password=password, connect_timeout=3,
                                   row_factory=dict_row)
        try:
            if check:
                check(connect)
                return
            digest = verify(connect)
            run('pg_ctl', 'restart', '-D', data, '-l', root / 'server.log', '-o', options, '-m', 'fast', '-w')
            with connect() as db:
                row = db.execute('SELECT revoked_at FROM user_sessions WHERE token_digest=%s', (digest,)).fetchone()
                assert row == {'revoked_at': None}
                assert db.execute('SELECT count(*) AS total FROM security_audit').fetchone()['total'] == 5
            print('PASS: session and audit records survive PostgreSQL restart')
            verify_api(connect)
        finally:
            run('pg_ctl', 'stop', '-D', data, '-m', 'fast', '-w')


if __name__ == '__main__':
    main()
