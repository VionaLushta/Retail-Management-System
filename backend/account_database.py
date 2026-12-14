"""Opt-in account writer, separate from the unchanged protected readonly role."""
from contextlib import contextmanager
import logging
import os

import psycopg
from psycopg.rows import dict_row
from dotenv import dotenv_values

from .config import database_config
from .database import DatabaseAccessError
from .email_service import CONFIG_PATH
from . import neon_runtime

logger = logging.getLogger(__name__)
WRITER_ROLE = 'retail_account_writer'
ORDER_INSERT_COLUMNS = {'user_id', 'request_id', 'request_hash', 'address', 'city',
                        'postal_code', 'country', 'phone', 'payment_method', 'items', 'total'}
DELIVERY_INSERT_COLUMNS = {'recipient_first_name', 'recipient_last_name', 'courier',
                           'delivery_latitude', 'delivery_longitude', 'currency', 'delivery_address_details'}
TEAM_UPDATE_COLUMNS = {'first_name', 'last_name', 'email', 'role', 'is_active'}
EXPENSE_INSERT_COLUMNS = {'category', 'description', 'amount', 'expense_date', 'updated_by'}


def require_team_grants(db):
    granted = db.execute("""SELECT bool_and(has_column_privilege(
        current_user, 'public.users', name, 'UPDATE')) AS allowed
        FROM unnest(%s::text[]) AS columns(name)""", (sorted(TEAM_UPDATE_COLUMNS),)).fetchone()
    if not granted or not granted['allowed']:
        raise DatabaseAccessError('Team management grants are unavailable.')


def account_settings():
    return dotenv_values(CONFIG_PATH, interpolate=False)


def verify_writer(db, kwargs):
    """Fail closed on wrong identity, TLS, broad rights or inherited role access."""
    if not db.pgconn.ssl_in_use or db.info.host != kwargs['host'] or db.info.port != 5432:
        raise DatabaseAccessError('Account writer TLS/target rejected.')
    identity = db.execute("SELECT current_database() AS db,current_user AS role,session_user AS login").fetchone()
    if identity != dict(db='neondb', role=WRITER_ROLE, login=WRITER_ROLE):
        raise DatabaseAccessError('Account writer identity rejected.')
    flags = db.execute('''SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls,rolinherit
        FROM pg_roles WHERE rolname=current_user''').fetchone()
    if not flags or any(flags.values()):
        raise DatabaseAccessError('Account writer attributes rejected.')
    forbidden = db.execute('''SELECT
        has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS database_create,
        EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege(current_user,oid,'CREATE')) AS schema_create,
        EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)) AS memberships,
        EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>current_user AND
            (pg_has_role(current_user,oid,'SET') OR pg_has_role(current_user,oid,'USAGE'))) AS role_access,
        EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
            AND c.relkind IN ('r','p','v','m','f') AND
            (n.nspname<>'public' OR c.relname NOT IN ('users','password_reset_tokens','customer_orders','expenses',
                'logistics_couriers','logistics_zones','logistics_shipments','logistics_courier_accounts')) AND
            (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
             OR has_any_column_privilege(current_user,c.oid,'REFERENCES')
             OR (NOT (n.nspname='public' AND c.relname IN ('products','customers')) AND
                 has_any_column_privilege(current_user,c.oid,'INSERT'))
             OR (NOT (n.nspname='public' AND c.relname IN ('products','customers')) AND
                 has_any_column_privilege(current_user,c.oid,'UPDATE')))) AS unrelated_writes
        , EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname='expense_audit'
              AND (has_any_column_privilege(current_user,c.oid,'SELECT')
                   OR has_table_privilege(current_user,c.oid,'SELECT'))) AS audit_read
        ''').fetchone()
    if not forbidden or any(forbidden.values()):
        raise DatabaseAccessError('Account writer privileges rejected.')
    # No table-wide UPDATE/INSERT grants: only the reviewed column grants.
    columns = db.execute('''SELECT c.relname,a.attname,
        has_column_privilege(current_user,c.oid,a.attnum,'INSERT') AS ins,
        has_column_privilege(current_user,c.oid,a.attnum,'UPDATE') AS upd
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
        WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens','customer_orders','products','customers','expenses',
            'logistics_couriers','logistics_zones','logistics_shipments','logistics_courier_accounts')''').fetchall()
    allowed_insert = {
        'users': {'first_name','last_name','email','password_hash','role','is_active'},
        'password_reset_tokens': {'token_hash','user_id','credential_version','created_at','expires_at','consumed_at'},
    }
    allowed_update = {'users': {'password_hash','credential_version'}, 'password_reset_tokens': {'consumed_at'}}
    # Profile grants are introduced by migration 004.
    profile_columns = {'first_name', 'last_name'}
    if any(row['relname'] == 'users' and row['attname'] in profile_columns and row['upd'] for row in columns):
        allowed_update['users'] |= profile_columns
    if any(row['relname'] == 'customer_orders' for row in columns):
        delivery_columns = {row['attname'] for row in columns if row['relname'] == 'customer_orders'}
        allowed_insert['customer_orders'] = ORDER_INSERT_COLUMNS | (DELIVERY_INSERT_COLUMNS & delivery_columns)
        allowed_update['customer_orders'] = {'status'} & delivery_columns
    if any(row['relname'] == 'expenses' for row in columns):
        allowed_insert['expenses'] = EXPENSE_INSERT_COLUMNS
        allowed_update['expenses'] = EXPENSE_INSERT_COLUMNS | {'cancelled_at'}
    product_columns = {row['attname'] for row in columns if row['relname'] == 'products'}
    if product_columns:
        catalog_writes = 'catalog_revision' in product_columns
        allowed_insert['products'] = {'stock_code', 'description', 'unit_price'} if catalog_writes else set()
        allowed_update['products'] = {'stock_quantity'} & product_columns
        if catalog_writes:
            allowed_update['products'] |= allowed_insert['products'] | {'is_active', 'catalog_revision'}
    customer_columns = {row['attname'] for row in columns if row['relname'] == 'customers'}
    if customer_columns:
        fields = {'first_name','last_name','email','phone','country','city','address'}
        enabled = 'customer_revision' in customer_columns
        allowed_insert['customers'] = fields | {'source_customer_id'} if enabled else set()
        allowed_update['customers'] = fields | {'customer_revision'} if enabled else set()
    individual_assignment = any(row['relname'] == 'logistics_shipments' and
                                row['attname'] == 'assigned_courier_user_id' for row in columns)
    logistics_grants = {
        'logistics_courier_accounts': ({'user_id', 'courier_id'}, {'courier_id'}),
        'logistics_couriers': ({'name'}, set()),
        'logistics_zones': ({'courier_id', 'country', 'city'}, set()),
        'logistics_shipments': ({'order_id', 'courier_id', 'tracking_code', 'history'},
                                {'status', 'collection_status', 'collected_at', 'history'} |
                                ({'assigned_courier_user_id'} if individual_assignment else set())),
    }
    for table, (inserts, updates) in logistics_grants.items():
        if any(row['relname'] == table for row in columns):
            allowed_insert[table] = inserts
            allowed_update[table] = updates
    for table in allowed_insert:
        if {r['attname'] for r in columns if r['relname']==table and r['ins']} != allowed_insert[table]:
            raise DatabaseAccessError('Account writer column grants rejected.')
        actual_update = {r['attname'] for r in columns if r['relname']==table and r['upd']}
        approved_updates = [allowed_update[table]]
        if table == 'users':
            approved_updates.append(allowed_update[table] | TEAM_UPDATE_COLUMNS)
            approved_updates.append(allowed_update[table] | {'role'})
        if actual_update not in approved_updates:
            raise DatabaseAccessError('Account writer column grants rejected.')
    if 'unit_price_eur' in product_columns:
        result = db.execute('''SELECT
            has_column_privilege(current_user,'public.products','unit_price_eur','SELECT')
            AND has_column_privilege(current_user,'public.customer_orders','currency','SELECT')
            AND has_column_privilege(current_user,'public.customer_orders','delivery_address_details','SELECT')
            AS eur_reads''').fetchone()
        if not result or not result['eur_reads']:
            raise DatabaseAccessError('EUR checkout read grants rejected.')
    if 'logistics_courier_accounts' in allowed_insert:
        reads = db.execute('''SELECT a.attname FROM pg_attribute a
            WHERE a.attrelid='public.logistics_courier_accounts'::regclass
              AND a.attnum>0 AND NOT a.attisdropped
              AND has_column_privilege(current_user,a.attrelid,a.attnum,'SELECT')
              AND NOT has_table_privilege(current_user,a.attrelid,'SELECT')''').fetchall()
        if {row['attname'] for row in reads} != {'user_id', 'courier_id'}:
            raise DatabaseAccessError('Courier account read grants rejected.')
    broad = db.execute('''SELECT bool_or(has_table_privilege(current_user,c.oid,
        'DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')) AS forbidden,
        bool_and(has_table_privilege(current_user,c.oid,'SELECT')) AS can_read
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens')''').fetchone()
    if not broad or broad['forbidden'] or not broad['can_read']:
        raise DatabaseAccessError('Account writer table grants rejected.')
    order_grants = db.execute('''SELECT bool_or(
        has_table_privilege(current_user,c.oid,
            'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') OR
        has_any_column_privilege(current_user,c.oid,'REFERENCES')) AS forbidden
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('customer_orders','expenses',
            'logistics_couriers','logistics_zones','logistics_shipments','logistics_courier_accounts') ''').fetchone()
    if order_grants and order_grants['forbidden']:
        raise DatabaseAccessError('Order writer table grants rejected.')


@contextmanager
def account_connection():
    if os.getenv('ACCOUNT_WRITES_ENABLED', '').strip().lower() == 'false':
        raise DatabaseAccessError('Account writes are disabled for this process.')
    if not neon_runtime.required():
        raise DatabaseAccessError('Account writes require the protected Neon profile.')
    settings = account_settings()
    if (settings.get('ACCOUNT_WRITES_ENABLED') or '').strip().lower() != 'true':
        raise DatabaseAccessError('Account writes are not configured.')
    password = settings.get('ACCOUNT_DB_PASSWORD')
    if not password or 'VENDOS_' in password:
        raise DatabaseAccessError('Account writer credential required.')
    # Reuse approved endpoint and pinned CA; never operator or readonly credentials to write.
    kwargs = dict(database_config().kwargs)
    kwargs.update(user=WRITER_ROLE, password=password)
    try:
        with psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row,
                options='-c statement_timeout=10000 -c lock_timeout=3000 -c transaction_timeout=30000 -c idle_in_transaction_session_timeout=15000') as db:
            verify_writer(db, kwargs)
            yield db
    except Exception as exc:
        logger.warning('account_write failed error_type=%s', type(exc).__name__)
        raise
