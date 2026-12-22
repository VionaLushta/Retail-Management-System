"""Opt-in account writer, separate from the unchanged protected readonly role."""
from contextlib import contextmanager
import logging

import psycopg
from psycopg.rows import dict_row
from dotenv import dotenv_values

from .database import DatabaseAccessError
from .email_service import CONFIG_PATH
from . import neon_runtime

logger = logging.getLogger(__name__)
WRITER_ROLE = 'retail_account_writer'
ORDER_INSERT_COLUMNS = {'user_id', 'request_id', 'request_hash', 'address', 'city',
                        'postal_code', 'country', 'phone', 'payment_method', 'items', 'total'}
DELIVERY_INSERT_COLUMNS = {'recipient_first_name', 'recipient_last_name', 'courier',
                           'delivery_latitude', 'delivery_longitude', 'currency', 'delivery_address_details'}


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
            (n.nspname<>'public' OR c.relname NOT IN ('users','password_reset_tokens','customer_orders',
                'logistics_couriers','logistics_zones','logistics_shipments','inventory_adjustments')) AND
            (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
             OR has_any_column_privilege(current_user,c.oid,'INSERT,REFERENCES')
             OR (NOT (n.nspname='public' AND c.relname='products') AND
                 has_any_column_privilege(current_user,c.oid,'UPDATE')))) AS unrelated_writes
        ''').fetchone()
    if not forbidden or any(forbidden.values()):
        raise DatabaseAccessError('Account writer privileges rejected.')
    # No table-wide UPDATE/INSERT grants: only the reviewed column grants.
    columns = db.execute('''SELECT c.relname,a.attname,
        has_column_privilege(current_user,c.oid,a.attnum,'INSERT') AS ins,
        has_column_privilege(current_user,c.oid,a.attnum,'UPDATE') AS upd
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
        WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens','customer_orders','products')''').fetchall()
    product_updates = {row['attname'] for row in columns if row['relname'] == 'products' and row['upd']}
    if product_updates - {
        'stock_quantity', 'inventory_manual_reserved', 'inventory_incoming', 'inventory_expected_date',
        'inventory_supplier', 'inventory_reference', 'inventory_notes', 'inventory_discontinued',
    }:
        raise DatabaseAccessError('Inventory writer column grants rejected.')
    allowed_insert = {
        'users': {'first_name','last_name','email','password_hash','role','is_active'},
        'password_reset_tokens': {'token_hash','user_id','credential_version','created_at','expires_at','consumed_at'},
    }
    allowed_update = {'users': {'password_hash','credential_version'}, 'password_reset_tokens': {'consumed_at'}}
    # Profile grants are introduced by migration 004.
    profile_columns = {'first_name', 'last_name'}
    if any(row['relname'] == 'users' and row['attname'] in profile_columns and row['upd'] for row in columns):
        allowed_update['users'] |= profile_columns
    if any(row['relname'] == 'users' and row['attname'] == 'storefront_preferences' and row['upd'] for row in columns):
        allowed_update['users'].add('storefront_preferences')
    if any(row['relname'] == 'customer_orders' for row in columns):
        delivery_columns = {row['attname'] for row in columns if row['relname'] == 'customer_orders'}
        db.dispatch_ready = {'tracking_id', 'dispatch_state'} <= delivery_columns
        allowed_insert['customer_orders'] = ORDER_INSERT_COLUMNS | (DELIVERY_INSERT_COLUMNS & delivery_columns)
        allowed_update['customer_orders'] = {'status','tracking_id','dispatch_state'} & delivery_columns
    for table in allowed_insert:
        if {r['attname'] for r in columns if r['relname']==table and r['ins']} != allowed_insert[table]:
            raise DatabaseAccessError('Account writer column grants rejected.')
        updates = {r['attname'] for r in columns if r['relname']==table and r['upd']}
        accepted_updates = [allowed_update[table]]
        if table == 'users':
            accepted_updates.append(allowed_update[table] | {'role'})
        if updates not in accepted_updates:
            raise DatabaseAccessError('Account writer column grants rejected.')
    broad = db.execute('''SELECT bool_or(has_table_privilege(current_user,c.oid,
        'DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')) AS forbidden,
        bool_and(has_table_privilege(current_user,c.oid,'SELECT')) AS can_read
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens')''').fetchone()
    if not broad or broad['forbidden'] or not broad['can_read']:
        raise DatabaseAccessError('Account writer table grants rejected.')
    order_grants = db.execute('''SELECT
        has_table_privilege(current_user,c.oid,
            'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') OR
        has_any_column_privilege(current_user,c.oid,'REFERENCES') AS forbidden
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='customer_orders' ''').fetchone()
    if order_grants and order_grants['forbidden']:
        raise DatabaseAccessError('Order writer table grants rejected.')
    logistics = db.execute('''SELECT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('logistics_couriers','logistics_zones','logistics_shipments')
        AND (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
          OR has_any_column_privilege(current_user,c.oid,'REFERENCES')
          OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
            AND ((has_column_privilege(current_user,c.oid,a.attnum,'INSERT') AND NOT (
                (c.relname='logistics_couriers' AND a.attname='name') OR
                (c.relname='logistics_zones' AND a.attname IN ('courier_id','country','city')) OR
                (c.relname='logistics_shipments' AND a.attname IN ('order_id','courier_id','tracking_code','history'))))
              OR (has_column_privilege(current_user,c.oid,a.attnum,'UPDATE') AND NOT
                (c.relname='logistics_shipments' AND a.attname IN ('status','collection_status','collected_at','history'))))))
        ) AS forbidden''').fetchone()
    if logistics['forbidden']:
        raise DatabaseAccessError('Logistics writer grants rejected.')
    history = db.execute('''SELECT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='inventory_adjustments'
        AND (has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
          OR has_any_column_privilege(current_user,c.oid,'UPDATE,REFERENCES')
          OR EXISTS (SELECT 1 FROM pg_attribute a
            WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
              AND ((has_column_privilege(current_user,c.oid,a.attnum,'INSERT')
              AND a.attname NOT IN ('product_id','description','stock_code','previous_quantity',
                  'new_quantity','administrator_id','administrator','reason','operation',
                  'previous_operational_status','new_operational_status','request_id','request_hash'))
              OR (has_column_privilege(current_user,c.oid,a.attnum,'SELECT')
                  AND a.attname NOT IN ('product_id','request_id','request_hash','administrator_id')))))
        ) AS forbidden''').fetchone()
    if history['forbidden']:
        raise DatabaseAccessError('Inventory history writer grants rejected.')


@contextmanager
def account_connection():
    settings = account_settings()
    if (settings.get('ACCOUNT_WRITES_ENABLED') or '').strip().lower() != 'true':
        raise DatabaseAccessError('Account writes are not configured.')
    password = settings.get('ACCOUNT_DB_PASSWORD')
    if not password or 'VENDOS_' in password:
        raise DatabaseAccessError('Account writer credential required.')
    # Reuse approved endpoint and pinned CA; never operator or readonly credentials to write.
    kwargs = neon_runtime.load_runtime_config()
    kwargs.update(user=WRITER_ROLE, password=password)
    try:
        with psycopg.connect(**kwargs, connect_timeout=5, row_factory=dict_row,
                options='-c statement_timeout=10000 -c lock_timeout=3000 -c transaction_timeout=30000 -c idle_in_transaction_session_timeout=15000') as db:
            verify_writer(db, kwargs)
            yield db
    except Exception as exc:
        logger.warning('account_write failed error_type=%s', type(exc).__name__)
        raise
