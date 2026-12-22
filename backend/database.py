"""Request-scoped read-only PostgreSQL connections; no schema management."""
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from .config import database_config
from . import neon_runtime

if os.getenv('APP_ENV') != 'production' and not neon_runtime.required() and os.getenv('DB_ENV', 'local') != 'neon_development':
    load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)


class DatabaseAccessError(RuntimeError):
    """API credentials do not meet the required least-privilege policy."""


def read_only_connection(*, verify_privileges=True):
    try:
        config = database_config()
    except neon_runtime.NeonRuntimeError:
        raise DatabaseAccessError('Protected Neon runtime configuration rejected.') from None
    kwargs = config.kwargs
    neon = config.profile == 'neon_development'
    options = '-c default_transaction_read_only=on'
    if neon:
        options += ' -c statement_timeout=10000 -c lock_timeout=3000 -c transaction_timeout=30000 -c idle_in_transaction_session_timeout=15000'
    try:
        opened = psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row, options=options)
    except Exception as exc:
        if neon:
            neon_runtime.report_failure('postgresql_connect_tls_authenticate', exc)
        raise
    with opened as connection:
        connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        connection.execute("SET LOCAL statement_timeout = '10s'")
        connection.execute("SET LOCAL lock_timeout = '3s'")
        if neon:
            try:
                neon_runtime.verify_session(connection, kwargs)
            except neon_runtime.NeonRuntimeError:
                raise DatabaseAccessError('Protected Neon read-only session rejected.') from None
        if verify_privileges:
            role = connection.execute('''SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls
                FROM pg_roles WHERE rolname=current_user''').fetchone()
            schema_create = connection.execute("SELECT has_schema_privilege(current_user,'public','CREATE') AS allowed").fetchone()['allowed']
            access = connection.execute('''SELECT count(*) = 5 AND bool_and(
                has_table_privilege(current_user,t.oid,'SELECT') AND NOT
                has_table_privilege(current_user,t.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')) AS allowed
                FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
                WHERE n.nspname='public' AND t.relkind='r'
                AND t.relname=ANY(%s)''', (['users','customers','products','invoices','invoice_items'],)).fetchone()['allowed']
            can_set_privileged = connection.execute('''SELECT EXISTS(SELECT 1 FROM pg_roles
                WHERE (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls)
                AND pg_has_role(current_user,oid,'SET')) AS allowed''').fetchone()['allowed']
            if not role or any(role.values()) or schema_create or not access or can_set_privileged:
                raise DatabaseAccessError('Restricted SELECT-only API credentials are required.')
        yield connection


def get_connection():
    yield from read_only_connection()


def check_database_readiness(connection):
    # Validate the read schema without returning any application records.
    connection.execute('''
        SELECT u.user_id, u.first_name, u.last_name, u.email, u.password_hash,
               u.role, u.is_active, u.credential_version,
               c.customer_id, c.user_id, c.source_customer_id, c.first_name,
               c.last_name, c.email, c.phone, c.country,
               p.product_id, p.stock_code, p.description, p.unit_price, p.is_active,
               i.invoice_id, i.invoice_no, i.invoice_date, i.customer_id,
               l.invoice_item_id, l.invoice_id, l.product_id, l.quantity, l.unit_price
        FROM public.users u, public.customers c, public.products p,
             public.invoices i, public.invoice_items l
        LIMIT 0
    ''')
