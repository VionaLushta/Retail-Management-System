"""Dedicated loopback-only development database roles for expense operations."""

from contextlib import contextmanager
import os

import psycopg
from psycopg.rows import dict_row

from .config import database_config
from .database import DatabaseAccessError
from . import neon_runtime


@contextmanager
def expense_connection(*, write=False):
    if neon_runtime.required() or os.getenv('DB_ENV', 'local') != 'local':
        raise DatabaseAccessError('Expense workspace is enabled only on isolated local PostgreSQL.')
    if os.getenv('EXPENSE_WORKSPACE_ENABLED') != 'true':
        raise DatabaseAccessError('Expense workspace is disabled.')
    kind = 'writer' if write else 'reader'
    role = f'retail_expense_{kind}'
    password = os.getenv(f'EXPENSE_DB_{kind.upper()}_PASSWORD')
    if not password:
        raise DatabaseAccessError('Expense database credential is missing.')
    kwargs = {**database_config().kwargs, 'user': role, 'password': password}
    with psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row,
                         options='-c statement_timeout=10000 -c lock_timeout=3000') as db:
        if not write:
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        identity = db.execute('''SELECT current_user AS username,
            rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit
                OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid) AS elevated,
            EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p')
                AND (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
                     OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE'))) AS retail_writes
            FROM pg_roles WHERE rolname=current_user''').fetchone()
        if not identity or identity != {'username': role, 'elevated': False, 'retail_writes': False}:
            raise DatabaseAccessError('Expense role privilege check failed.')
        yield db
