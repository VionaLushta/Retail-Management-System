"""Opt-in account writer, separate from the unchanged protected readonly role."""
from contextlib import contextmanager
import logging
import os
import re

import psycopg
from psycopg.rows import dict_row
from dotenv import dotenv_values

from .config import database_config
from .database import DatabaseAccessError
from .email_service import CONFIG_PATH
from . import neon_runtime

logger = logging.getLogger(__name__)
WRITER_ROLE = 'retail_account_writer'
_PG_IDENTIFIER = re.compile(r'^[A-Za-z_][A-Za-z0-9_$]{0,62}$')
ORDER_INSERT_COLUMNS = {'user_id', 'request_id', 'request_hash', 'address', 'city',
                        'postal_code', 'country', 'phone', 'payment_method', 'items', 'total'}
DELIVERY_INSERT_COLUMNS = {'recipient_first_name', 'recipient_last_name', 'courier',
                           'delivery_latitude', 'delivery_longitude', 'currency', 'delivery_address_details', 'delivery_fee'}
TEAM_UPDATE_COLUMNS = {'first_name', 'last_name', 'email', 'role', 'is_active'}
EXPENSE_INSERT_COLUMNS = {'category', 'description', 'amount', 'expense_date', 'updated_by'}


def require_team_grants(db):
    granted = db.execute("""SELECT bool_and(has_column_privilege(
        current_user, 'public.users', name, 'UPDATE')) AS allowed
        FROM unnest(%s::text[]) AS columns(name)""", (sorted(TEAM_UPDATE_COLUMNS),)).fetchone()
    if not granted or not granted['allowed']:
        raise DatabaseAccessError('Team management grants are unavailable.')


def account_settings():
    if os.getenv('APP_ENV') == 'production':
        return os.environ
    return dotenv_values(CONFIG_PATH, interpolate=False)


def verify_writer(db, kwargs):
    """Fail closed on wrong identity, TLS, broad rights or inherited role access."""
    if not db.pgconn.ssl_in_use or db.info.host != kwargs['host'] or db.info.port != 5432:
        raise DatabaseAccessError('Account writer TLS/target rejected.')
    # Keep the complete fail-closed writer preflight to one database round trip.
    # Repeating seven catalog queries for every short-lived connection made the
    # Neon-backed messaging and account endpoints pay network latency repeatedly.
    checks = db.execute('''WITH identity AS (
            SELECT current_database() AS db,current_user AS role,session_user AS login,
                current_setting('neon.branch_id',true) AS branch_id
        ), role_flags AS (
            SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls,rolinherit
            FROM pg_roles WHERE rolname=current_user
        ), forbidden AS (
            SELECT has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS database_create,
                EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege(current_user,oid,'CREATE')) AS schema_create,
                EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)) AS memberships,
                EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>current_user AND
                    (pg_has_role(current_user,oid,'SET') OR pg_has_role(current_user,oid,'USAGE'))) AS role_access,
                EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
                    AND c.relkind IN ('r','p','v','m','f') AND
                    (n.nspname<>'public' OR c.relname NOT IN ('users','password_reset_tokens','customer_orders','expenses',
                        'logistics_couriers','logistics_zones','logistics_shipments','logistics_courier_staff','user_sessions','security_audit',
                        'communication_threads','communication_messages','communication_notifications','product_pricing_audit','inventory_adjustments',
                        'entity_activity_events','internal_admin_notes','internal_admin_note_revisions')) AND
                    (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
                     OR (NOT (n.nspname='public' AND c.relname='customer_wishlist') AND has_table_privilege(current_user,c.oid,'DELETE'))
                     OR has_any_column_privilege(current_user,c.oid,'REFERENCES')
                     OR (NOT (n.nspname='public' AND c.relname IN ('products','customers','customer_wishlist')) AND
                         has_any_column_privilege(current_user,c.oid,'INSERT'))
                     OR (NOT (n.nspname='public' AND c.relname IN ('products','customers')) AND
                         has_any_column_privilege(current_user,c.oid,'UPDATE')))) AS unrelated_writes,
                EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relname='expense_audit'
                    AND (has_any_column_privilege(current_user,c.oid,'SELECT')
                         OR has_table_privilege(current_user,c.oid,'SELECT'))) AS audit_read
        ), writer_columns AS (
            SELECT coalesce(jsonb_agg(jsonb_build_object('relname',c.relname,'attname',a.attname,
                    'ins',has_column_privilege(current_user,c.oid,a.attnum,'INSERT'),
                    'upd',has_column_privilege(current_user,c.oid,a.attnum,'UPDATE'))),'[]'::jsonb) AS rows
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
            WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens','customer_orders','products','customers','expenses',
                'logistics_couriers','logistics_zones','logistics_shipments','logistics_courier_staff','user_sessions','security_audit',
                'communication_threads','communication_messages','communication_notifications','product_pricing_audit','inventory_adjustments','customer_wishlist',
                'entity_activity_events','internal_admin_notes','internal_admin_note_revisions')
        ), account_tables AS (
            SELECT bool_or(has_table_privilege(current_user,c.oid,'DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')) AS forbidden,
                bool_and(has_table_privilege(current_user,c.oid,'SELECT')) AS can_read
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname IN ('users','password_reset_tokens')
        ), order_tables AS (
            SELECT bool_or(has_table_privilege(current_user,c.oid,
                    'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') OR
                    has_any_column_privilege(current_user,c.oid,'REFERENCES')) AS forbidden
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname IN ('customer_orders','expenses','logistics_couriers','logistics_zones',
                'logistics_shipments','logistics_courier_staff','user_sessions','security_audit','communication_threads',
                'communication_messages','communication_notifications','product_pricing_audit','inventory_adjustments')
        )
        SELECT identity.*,role_flags.rolsuper,role_flags.rolcreaterole,role_flags.rolcreatedb,
            role_flags.rolreplication,role_flags.rolbypassrls,role_flags.rolinherit,
            forbidden.database_create,forbidden.schema_create,forbidden.memberships,forbidden.role_access,
            forbidden.unrelated_writes,forbidden.audit_read,writer_columns.rows AS columns,
            account_tables.forbidden AS account_forbidden,account_tables.can_read,
            order_tables.forbidden AS order_forbidden
        FROM identity CROSS JOIN forbidden CROSS JOIN writer_columns CROSS JOIN account_tables CROSS JOIN order_tables
        LEFT JOIN role_flags ON true''').fetchone()
    identity = {key: checks[key] for key in ('db','role','login')} if checks else None
    if identity != dict(db='neondb', role=WRITER_ROLE, login=WRITER_ROLE):
        raise DatabaseAccessError('Account writer identity rejected.')
    if neon_runtime.active_profile() == neon_runtime.DEVELOPMENT_PROFILE:
        if not checks or checks.get('branch_id') != neon_runtime.DEVELOPMENT_BRANCH_ID:
            raise DatabaseAccessError('Account writer development branch rejected.')
    role_flag_names = ('rolsuper','rolcreaterole','rolcreatedb','rolreplication','rolbypassrls','rolinherit')
    if not checks or any(checks[name] for name in role_flag_names):
        raise DatabaseAccessError('Account writer attributes rejected.')
    if any(checks[name] for name in ('database_create','schema_create','memberships','role_access','unrelated_writes','audit_read')):
        raise DatabaseAccessError('Account writer privileges rejected.')
    # No table-wide UPDATE/INSERT grants: only the reviewed column grants.
    columns = checks['columns']
    allowed_insert = {
        'users': {'first_name','last_name','email','password_hash','role','is_active'},
        'password_reset_tokens': {'token_hash','user_id','credential_version','created_at','expires_at','consumed_at'},
    }
    allowed_update = {'users': {'password_hash','credential_version'}, 'password_reset_tokens': {'consumed_at'}}
    allowed_update['users'] |= {row['attname'] for row in columns
                               if row['relname']=='users' and row['attname']=='notification_preferences'}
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
        allowed_update['products'] |= product_columns & {
            'catalog_metadata','promotion_kind','promotion_value','promotion_starts_at','promotion_ends_at',
            'inventory_manual_reserved','inventory_incoming','inventory_expected_date',
            'inventory_supplier','inventory_reference','inventory_notes','inventory_discontinued','unit_price_eur'}
    customer_columns = {row['attname'] for row in columns if row['relname'] == 'customers'}
    if customer_columns:
        fields = {'first_name','last_name','email','phone','country','city','address'}
        enabled = 'customer_revision' in customer_columns
        allowed_insert['customers'] = fields | {'source_customer_id'} if enabled else set()
        allowed_update['customers'] = fields | {'customer_revision'} if enabled else set()
    extension_grants = {
        'customer_wishlist': ({'user_id','product_id','saved_price'}, set()),
        'inventory_adjustments': ({
            'product_id','description','stock_code','previous_quantity','new_quantity','administrator_id',
            'administrator','reason','operation','previous_operational_status','new_operational_status',
            'request_id','request_hash'}, set()),
        'entity_activity_events': ({
            'entity_type','entity_id','event_type','actor_id','actor_role','description',
            'previous_values','new_values','reason','source_key','metadata'}, set()),
        'internal_admin_notes': ({'request_id','entity_type','entity_id','body','created_by','updated_by'},
                                 {'body','updated_by','updated_at','version'}),
        'internal_admin_note_revisions': ({'note_id','version','body','edited_by'}, set()),
        'product_pricing_audit': (set(), set()),
        'communication_threads': ({'id','creator_id','recipient_id','kind','subject','order_id'},
                                  {'creator_archived','recipient_archived'} | {
                                      row['attname'] for row in columns
                                      if row['relname']=='communication_threads'
                                      and row['attname'] in {'creator_starred','recipient_starred'}}),
        'communication_messages': ({'id','thread_id','sender_id','body','reply_to','attachment_type','attachment_data'}, {'read_at'}),
        'communication_notifications': ({'recipient_id','event_key','recipient_role','category','title','thread_id','order_id'}, {'read_at'}),
        'user_sessions': ({'token_digest','user_id','credential_version','expires_at'}, {'revoked_at'}),
        'security_audit': ({'actor_id','action','entity_id','previous_role','new_role'}, set()),
        'logistics_couriers': ({'name'}, set()),
        'logistics_zones': ({'courier_id', 'country', 'city'}, set()),
        'logistics_shipments': ({'order_id', 'courier_id', 'tracking_code', 'history'},
                                {'status', 'collection_status', 'collected_at', 'history'} | {r['attname'] for r in columns if r['relname']=='logistics_shipments' and r['attname'] in {'assigned_user_id','estimated_delivery_at','shared_at','shared_location'}}),
        'logistics_courier_staff': ({'user_id','courier_id'}, set()),
    }
    for table, (inserts, updates) in extension_grants.items():
        if any(row['relname'] == table for row in columns):
            allowed_insert[table] = inserts
            allowed_update[table] = updates
    for table in allowed_insert:
        if {r['attname'] for r in columns if r['relname']==table and r['ins']} != allowed_insert[table]:
            raise DatabaseAccessError('Account writer column grants rejected.')
        actual_update = {r['attname'] for r in columns if r['relname']==table and r['upd']}
        approved_updates = [allowed_update[table]]
        if table == 'customer_orders':
            dispatch = {'tracking_id', 'dispatch_state'}
            if dispatch <= delivery_columns:
                approved_updates.append(allowed_update[table] | dispatch)
            db.dispatch_ready = dispatch <= actual_update and dispatch <= delivery_columns
        # Stock may be maintained by the order trigger before manual adjustment
        # grants are provisioned. Other writer operations still need to work.
        if table == 'products':
            approved_updates.append(allowed_update[table] - {'stock_quantity'})
        if table == 'users':
            approved_updates.append(allowed_update[table] | TEAM_UPDATE_COLUMNS)
            approved_updates.append(allowed_update[table] | {'role'})
        if actual_update not in approved_updates:
            raise DatabaseAccessError('Account writer column grants rejected.')
    if checks['account_forbidden'] or not checks['can_read']:
        raise DatabaseAccessError('Account writer table grants rejected.')
    if checks['order_forbidden']:
        raise DatabaseAccessError('Order writer table grants rejected.')


@contextmanager
def account_connection(*, read_only=False):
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
            if read_only:
                db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            verify_writer(db, kwargs)
            yield db
    except Exception as exc:
        state = getattr(exc, 'sqlstate', None)
        if not isinstance(state, str) or not re.fullmatch(r'[0-9A-Z]{5}', state):
            state = 'unavailable'
        diagnostics = getattr(exc, 'diag', None)
        fields = []
        for key in ('schema_name', 'table_name', 'column_name', 'constraint_name'):
            value = getattr(diagnostics, key, None)
            if isinstance(value, str) and _PG_IDENTIFIER.fullmatch(value):
                fields.append(f'{key}={value}')
        detail = ' '.join(fields) or 'object=unavailable'
        logger.warning('account_write failed error_type=%s sqlstate=%s %s',
                       type(exc).__name__, state, detail)
        raise
