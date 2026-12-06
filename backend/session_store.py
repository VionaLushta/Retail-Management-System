"""Durable session operations using the restricted account writer."""
import os

from .account_database import account_connection


def enabled():
    return os.getenv('RETAIL_PERSISTENT_SESSIONS', '').strip().lower() == 'true'


def record(db, actor_id, action, entity_id, previous_role=None, new_role=None):
    db.execute("""INSERT INTO public.security_audit
        (actor_id,action,entity_id,previous_role,new_role) VALUES (%s,%s,%s,%s,%s)""",
        (actor_id, action, entity_id, previous_role, new_role))


def create(digest, owner, version, lifetime, previous):
    with account_connection() as db:
        db.execute("""INSERT INTO public.user_sessions
            (token_digest,user_id,credential_version,expires_at)
            VALUES (%s,%s,%s,transaction_timestamp() + (%s * interval '1 second'))""",
            (digest, owner, version, lifetime))
        if previous:
            db.execute("""UPDATE public.user_sessions SET revoked_at=transaction_timestamp()
                WHERE token_digest=%s AND revoked_at IS NULL""", (previous,))
        record(db, owner, 'login', owner)


def get(digest):
    with account_connection() as db:
        return db.execute("""SELECT user_id,credential_version FROM public.user_sessions
            WHERE token_digest=%s AND revoked_at IS NULL AND expires_at > transaction_timestamp()""",
            (digest,)).fetchone()


def list_for(owner, version, current):
    with account_connection() as db:
        return db.execute("""SELECT token_digest=%s AS current, started_at, expires_at
            FROM public.user_sessions WHERE user_id=%s AND credential_version=%s
              AND revoked_at IS NULL AND expires_at > transaction_timestamp()
            ORDER BY current DESC, expires_at DESC""", (current, owner, version)).fetchall()


def revoke(digest, *, audit=False):
    with account_connection() as db:
        row = db.execute("""UPDATE public.user_sessions SET revoked_at=transaction_timestamp()
            WHERE token_digest=%s AND revoked_at IS NULL AND expires_at > transaction_timestamp()
            RETURNING user_id""", (digest,)).fetchone()
        if row and audit:
            record(db, row['user_id'], 'logout', row['user_id'])


def revoke_others(owner, version, current):
    with account_connection() as db:
        result = db.execute("""UPDATE public.user_sessions SET revoked_at=transaction_timestamp()
            WHERE user_id=%s AND credential_version=%s AND token_digest<>%s AND revoked_at IS NULL
              AND expires_at > transaction_timestamp()""", (owner, version, current))
        if result.rowcount:
            record(db, owner, 'revoke_other_sessions', owner)


def audit_entries():
    with account_connection() as db:
        return db.execute("""SELECT actor_id::text,action,entity_id::text,occurred_at,previous_role,new_role
            FROM public.security_audit ORDER BY occurred_at DESC, actor_id DESC
            LIMIT 50""").fetchall()
