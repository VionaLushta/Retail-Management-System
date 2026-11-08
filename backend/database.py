"""Request-scoped read-only PostgreSQL connections; no schema management."""
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

load_dotenv(Path(__file__).resolve().parents[1] / '.env', override=False)


class DatabaseAccessError(RuntimeError):
    """API credentials do not meet the required least-privilege policy."""


def read_only_connection(*, verify_privileges=True):
    if os.getenv('PGDATABASE') != 'retail_management_db' or not (os.getenv('API_PGUSER') or os.getenv('PGUSER')):
        raise RuntimeError('Database configuration is missing or invalid.')
    # Explicit kwargs avoid accidental use of a different libpq service/database.
    kwargs = {name: os.getenv(env) for name, env in (
        ('host', 'PGHOST'), ('port', 'PGPORT'), ('dbname', 'PGDATABASE'),
        ('user', 'PGUSER'), ('password', 'PGPASSWORD')) if os.getenv(env)}
    if os.getenv('PGSSLMODE'):
        kwargs['sslmode'] = os.environ['PGSSLMODE']
    # Optional separate API credentials can be supplied later without changing
    # importer credentials. No roles/grants are created by this application.
    for name, env in (('user', 'API_PGUSER'), ('password', 'API_PGPASSWORD')):
        if os.getenv(env):
            kwargs[name] = os.environ[env]
    with psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row,
                         options='-c default_transaction_read_only=on') as connection:
        connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        connection.execute("SET LOCAL statement_timeout = '10s'")
        connection.execute("SET LOCAL lock_timeout = '3s'")
        if verify_privileges:
            role = connection.execute('''SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls
                FROM pg_roles WHERE rolname=current_user''').fetchone()
            schema_create = connection.execute("SELECT has_schema_privilege(current_user,'public','CREATE') AS allowed").fetchone()['allowed']
            access = connection.execute('''SELECT bool_and(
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
