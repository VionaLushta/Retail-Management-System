"""Transactional account writes and one-use reset tokens. No startup writes."""
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
import secrets
from threading import Lock
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg.errors import InsufficientPrivilege, UniqueViolation

from . import auth, session_store
from .account_database import account_connection, account_settings, require_team_grants
from .activity_context import set_activity_actor
from .account_schemas import (AccountRoleRequest, RegisterRequest, StaffAccountRequest, EmailRequest,
                              ChangePasswordRequest, ResetPasswordRequest, ProfileRequest, TeamAccountUpdate)
from .email_service import notify_account_event, notify_reset_link
from .routes import ID, TEAM_COLUMNS
from .schemas import AuthUser

logger = logging.getLogger(__name__)
RESET_MINUTES = 30
PUBLIC_FORGOT_MESSAGE = 'If an account exists with this email address, you will receive a password reset link shortly.'
account_attempts = defaultdict(deque)
rate_lock = Lock()
router = APIRouter(prefix='/api/auth', tags=['accounts'], dependencies=[Depends(auth.same_origin)])


def rate_limit(request, operation, identity):
    now = time.monotonic()
    digest = sha256(identity.encode('utf-8')).hexdigest()
    keys = [(operation, 'account', digest, 5),
            (operation, 'peer', request.client.host, 30),
            (operation, 'global', 'local', 100)]
    with rate_lock:
        for key, times in list(account_attempts.items()):
            while times and times[0] <= now-900:
                times.popleft()
            if not times:
                del account_attempts[key]
        if len(account_attempts) >= 10000 or any(
                len(account_attempts[k[:3]]) >= k[3] for k in keys):
            raise HTTPException(429, 'Too many attempts.', headers={'Retry-After': '900'})
        for key in keys:
            account_attempts[key[:3]].append(now)


def new_hash(password):
    if not auth.login_slots.acquire(blocking=False):
        raise HTTPException(429, 'Authentication temporarily busy.')
    try:
        return auth.hash_password(password)
    finally:
        auth.login_slots.release()


def create_account(payload, role, actor=None):
    encoded = new_hash(payload.password.get_secret_value())
    try:
        with account_connection() as db:
            if actor is not None:
                set_activity_actor(db, actor)
            user = db.execute('''INSERT INTO public.users
                (first_name,last_name,email,password_hash,role,is_active)
                VALUES (%s,%s,%s,%s,%s,true)
                RETURNING user_id,first_name,last_name,email,role,is_active''',
                (payload.first_name, payload.last_name, payload.email, encoded, role)).fetchone()
        # Exiting the connection commits BEFORE a notification can be scheduled.
        return user
    except UniqueViolation:
        raise HTTPException(409, 'Unable to create account with these details.') from None


def frontend_origin():
    value = (account_settings().get('FRONTEND_URL') or '').strip()
    url = urlsplit(value)
    if (url.scheme not in ('http','https') or not url.hostname or url.username or url.password
            or url.path not in ('','/') or url.query or url.fragment
            or any(c.isspace() for c in value)
            or (url.scheme == 'http' and url.hostname not in ('127.0.0.1','localhost','::1'))):
        raise ValueError('FRONTEND_URL must be an approved frontend origin.')
    return value.rstrip('/')


def issue_reset(email):
    """Runs after a generic response; SMTP/storage errors cannot enumerate accounts."""
    stage = 'frontend_url'
    try:
        origin = frontend_origin()
        stage = 'reset_transaction'
        raw_token = secrets.token_urlsafe(32)
        digest = sha256(raw_token.encode('ascii')).hexdigest()
        with account_connection() as db:
            user = db.execute('''SELECT user_id,email,role,is_active,credential_version
                FROM public.users WHERE email=%s FOR UPDATE''', (email,)).fetchone()
            if not user or not user['is_active'] or user['role'] not in auth.ROLES:
                return
            now = datetime.now(timezone.utc)
            db.execute('''INSERT INTO public.password_reset_tokens
                (token_hash,user_id,credential_version,created_at,expires_at,consumed_at)
                VALUES (%s,%s,%s,%s,%s,NULL)''',
                (digest,user['user_id'],user['credential_version'],now,now+timedelta(minutes=RESET_MINUTES)))
        stage = 'reset_email'
        # Fragment keeps the token out of HTTP request URLs and access logs.
        if not notify_reset_link(user, origin + '/reset-password#token=' + raw_token):
            logger.info('account_reset email_not_confirmed')
            return
        # Supersede old links only after the mail relay accepted the new message.
        # A rejected or uncertain delivery must not destroy a previously delivered link.
        stage = 'supersede_tokens'
        with account_connection() as db:
            db.execute('''UPDATE public.password_reset_tokens SET consumed_at=%s
                WHERE user_id=%s AND token_hash<>%s AND consumed_at IS NULL''',
                (datetime.now(timezone.utc), user['user_id'], digest))
    except Exception as exc:
        logger.warning('account_reset failed stage=%s error_type=%s', stage, type(exc).__name__)


def invalidate_tokens(db, user_id, now):
    db.execute('''UPDATE public.password_reset_tokens SET consumed_at=%s
        WHERE user_id=%s AND consumed_at IS NULL''', (now, user_id))


def change_password(user_id, current, new):
    with account_connection() as db:
        user = db.execute('''SELECT user_id,email,role,is_active,password_hash,credential_version
            FROM public.users WHERE user_id=%s FOR UPDATE''', (user_id,)).fetchone()
        if not auth.login_slots.acquire(blocking=False):
            raise HTTPException(429, 'Authentication temporarily busy.')
        try:
            if (not user or not user['is_active'] or user['role'] not in auth.ROLES
                    or not auth.verify_password(user['password_hash'], current)):
                raise HTTPException(400, 'Current password was not accepted.')
            encoded = auth.hash_password(new)
        finally:
            auth.login_slots.release()
        db.execute('''UPDATE public.users SET password_hash=%s,credential_version=credential_version+1
            WHERE user_id=%s''', (encoded,user_id))
        invalidate_tokens(db, user_id, datetime.now(timezone.utc))
    auth.revoke_user_sessions(user_id)
    return user


def reset_password(raw_token, new):
    digest = sha256(raw_token.encode('ascii')).hexdigest()
    with account_connection() as db:
        token = db.execute('SELECT user_id FROM public.password_reset_tokens WHERE token_hash=%s', (digest,)).fetchone()
        if not token:
            raise HTTPException(400, 'Invalid or expired reset link.')
        # All password/reset operations lock the user first, then token rows.
        user = db.execute('''SELECT user_id,email,role,is_active,credential_version
            FROM public.users WHERE user_id=%s FOR UPDATE''', (token['user_id'],)).fetchone()
        now = datetime.now(timezone.utc)
        token = db.execute('''SELECT token_hash FROM public.password_reset_tokens
            WHERE token_hash=%s AND user_id=%s AND consumed_at IS NULL
            AND expires_at>%s AND credential_version=%s FOR UPDATE''',
            (digest,token['user_id'],now,user['credential_version'] if user else -1)).fetchone()
        if not token or not user or not user['is_active'] or user['role'] not in auth.ROLES:
            raise HTTPException(400, 'Invalid or expired reset link.')
        encoded = new_hash(new)
        db.execute('''UPDATE public.users SET password_hash=%s,credential_version=credential_version+1
            WHERE user_id=%s''', (encoded,user['user_id']))
        invalidate_tokens(db, user['user_id'], now)
    auth.revoke_user_sessions(user['user_id'])
    return user


@router.patch('/me', response_model=AuthUser)
def edit_profile(payload: ProfileRequest, user=Depends(auth.get_current_user)):
    with account_connection() as db:
        set_activity_actor(db, user)
        updated = db.execute('''UPDATE public.users SET first_name=%s, last_name=%s
            WHERE user_id=%s AND is_active
            RETURNING user_id,first_name,last_name,email,role,is_active''',
            (payload.first_name, payload.last_name, user['user_id'])).fetchone()
    if updated is None:
        raise HTTPException(401, 'Account unavailable.')
    return updated


@router.post('/register', response_model=AuthUser, status_code=201)
def register(payload: RegisterRequest, request: Request, tasks: BackgroundTasks):
    rate_limit(request, 'register', payload.email)
    user = create_account(payload, 'customer')
    tasks.add_task(notify_account_event, {'email':user['email'],'role':user['role']}, 'registered')
    return user


@router.post('/accounts', response_model=AuthUser, status_code=201)
def staff_account(payload: StaffAccountRequest, request: Request, tasks: BackgroundTasks,
                  admin=Depends(auth.require_permission('users:create'))):
    rate_limit(request, 'staff_create', str(admin['user_id']))
    user = create_account(payload, payload.role, admin)
    tasks.add_task(notify_account_event, {'email':user['email'],'role':user['role']}, 'registered')
    return user


def persist_account_role(db, target, role):
    """Update a locked account and invalidate its prior credentials on commit."""
    if target['role'] == role:
        return target
    updated = db.execute('''UPDATE public.users SET role=%s,credential_version=credential_version+1
        WHERE user_id=%s RETURNING user_id,first_name,last_name,email,role,is_active''',
        (role, target['user_id'])).fetchone()
    invalidate_tokens(db, target['user_id'], datetime.now(timezone.utc))
    return updated


@router.post('/accounts/lookup', response_model=AuthUser)
def lookup_account(payload: EmailRequest, request: Request,
                   admin=Depends(auth.require_permission('users:read'))):
    rate_limit(request, 'staff_account_lookup', str(admin['user_id']))
    with account_connection() as db:
        row = db.execute('''SELECT user_id,first_name,last_name,email,role,is_active
            FROM public.users WHERE email=%s''', (payload.email,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Account not found.')
    return row


@router.patch('/accounts/role', response_model=AuthUser)
def change_account_role(payload: AccountRoleRequest, request: Request,
                        admin=Depends(auth.require_permission('users:update'))):
    rate_limit(request, 'staff_role_change', str(admin['user_id']))
    try:
        with account_connection() as db:
            db.execute('SELECT pg_advisory_xact_lock(188704, 4)')
            # Lock in ID order so two administrators changing each other's roles serialize.
            rows = db.execute('''SELECT user_id,first_name,last_name,email,role,is_active,credential_version
                FROM public.users WHERE user_id=%s OR email=%s ORDER BY user_id FOR UPDATE''',
                (admin['user_id'], payload.email)).fetchall()
            actor = next((row for row in rows if row['user_id'] == admin['user_id']), None)
            if (not actor or not actor['is_active'] or actor['role'] != 'super_admin'
                    or actor['credential_version'] != admin['credential_version']):
                raise HTTPException(403, 'Access denied.')
            target = next((row for row in rows if row['email'] == payload.email), None)
            if not target:
                raise HTTPException(404, 'Account not found.')
            if target['user_id'] == actor['user_id']:
                raise HTTPException(403, 'You cannot change your own role.')
            if target['role'] == payload.role:
                return target
            set_activity_actor(db, admin)
            updated = persist_account_role(db, target, payload.role)
            if session_store.enabled():
                session_store.record(db, actor['user_id'], 'role_changed', target['user_id'], target['role'], payload.role)
    except InsufficientPrivilege:
        raise HTTPException(503, 'Account role changes are unavailable.') from None
    auth.revoke_user_sessions(target['user_id'])
    return updated


def manage_team_account(admin, user_id, payload=None):
    actor_id = admin['user_id']
    if actor_id == user_id:
        raise HTTPException(409, 'Your own account cannot be managed here.')
    try:
        with account_connection() as db:
            require_team_grants(db)
            # Serialize team changes and recheck administrator authority after taking the lock.
            db.execute('SELECT pg_advisory_xact_lock(188704, 4)')
            actor = db.execute('SELECT role,is_active,credential_version FROM public.users WHERE user_id=%s FOR UPDATE',
                               (actor_id,)).fetchone()
            if (not actor or not actor['is_active'] or actor['role'] != 'super_admin'
                    or actor['credential_version'] != admin['credential_version']):
                raise HTTPException(403, 'Administrator access required.')
            set_activity_actor(db, admin)
            target = db.execute('SELECT ' + TEAM_COLUMNS + ' FROM public.users WHERE user_id=%s FOR UPDATE',
                                (user_id,)).fetchone()
            if not target:
                raise HTTPException(404, 'Account not found.')
            fields = payload.model_dump() if payload else {'is_active': False}
            if all(target[key] == value for key, value in fields.items()):
                return target
            if payload:
                row = db.execute('''UPDATE public.users SET first_name=%s,last_name=%s,email=%s,
                    role=%s,is_active=%s,credential_version=credential_version+1
                    WHERE user_id=%s RETURNING ''' + TEAM_COLUMNS,
                    (payload.first_name, payload.last_name, payload.email,
                     payload.role, payload.is_active, user_id)).fetchone()
            else:
                row = db.execute('''UPDATE public.users SET is_active=false,
                    credential_version=credential_version+1 WHERE user_id=%s RETURNING ''' + TEAM_COLUMNS,
                    (user_id,)).fetchone()
            invalidate_tokens(db, user_id, datetime.now(timezone.utc))
            if session_store.enabled() and payload and payload.role != target['role']:
                session_store.record(db, actor_id, 'role_changed', user_id, target['role'], payload.role)
    except UniqueViolation:
        raise HTTPException(409, 'That email address is already in use.') from None
    auth.revoke_user_sessions(user_id)
    return row


@router.patch('/accounts/{user_id}', response_model=AuthUser)
def update_team_account(user_id: ID, payload: TeamAccountUpdate, request: Request,
                        admin=Depends(auth.require_permission('users:update'))):
    if not payload.is_active:
        raise HTTPException(422, 'Use the account deactivation endpoint.')
    rate_limit(request, 'staff_update', str(admin['user_id']))
    return manage_team_account(admin, user_id, payload)


@router.delete('/accounts/{user_id}', status_code=204)
def deactivate_team_account(user_id: ID, request: Request,
                            admin=Depends(auth.require_permission('users:delete'))):
    rate_limit(request, 'staff_delete', str(admin['user_id']))
    manage_team_account(admin, user_id)
    return Response(status_code=204)


@router.post('/forgot-password', status_code=202)
def forgot_password(payload: EmailRequest, request: Request, tasks: BackgroundTasks):
    rate_limit(request, 'forgot', payload.email)
    tasks.add_task(issue_reset, payload.email)
    return {'message': PUBLIC_FORGOT_MESSAGE}


@router.post('/change-password')
def change(payload: ChangePasswordRequest, request: Request, response: Response,
           tasks: BackgroundTasks, current_user=Depends(auth.get_current_user)):
    rate_limit(request, 'change', str(current_user['user_id']))
    user = change_password(current_user['user_id'], payload.current_password.get_secret_value(),
                           payload.new_password.get_secret_value())
    response.delete_cookie(auth.COOKIE, path='/api', httponly=True, samesite='strict')
    tasks.add_task(notify_account_event, {'email':user['email'],'role':user['role']}, 'password_changed')
    return {'message': 'Password changed. Sign in again.'}


@router.post('/reset-password')
def reset(payload: ResetPasswordRequest, request: Request, response: Response, tasks: BackgroundTasks):
    raw = payload.token.get_secret_value()
    rate_limit(request, 'reset', raw)
    user = reset_password(raw, payload.new_password.get_secret_value())
    response.delete_cookie(auth.COOKIE, path='/api', httponly=True, samesite='strict')
    tasks.add_task(notify_account_event, {'email':user['email'],'role':user['role']}, 'password_reset')
    return {'message': 'Password reset. Sign in again.'}
