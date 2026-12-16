"""Transactional account writes and one-use reset tokens. No startup writes."""
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
import secrets
from threading import Lock
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg.errors import InsufficientPrivilege, UniqueViolation

from . import auth
from .account_database import account_connection, account_settings
from .account_schemas import (AccountRoleRequest, RegisterRequest, StaffAccountRequest, EmailRequest, ProfileRequest,
                              AccountSearchRequest, ChangePasswordRequest, ResetPasswordRequest)
from .database import get_connection
from .email_service import notify_account_event, notify_reset_link
from .schemas import AuthUser, Page
from .search import pattern

logger = logging.getLogger(__name__)
RESET_MINUTES = 15
PUBLIC_FORGOT_MESSAGE = 'If an eligible account exists, password reset instructions will be sent.'
account_attempts = defaultdict(deque)
rate_lock = Lock()
router = APIRouter(prefix='/api/auth', tags=['accounts'], dependencies=[Depends(auth.same_origin)])


def rate_limit(request, operation, identity):
    limits, window = ((60, 90, 180), 60) if operation == 'staff_account_suggestions' else ((5, 30, 100), 900)
    now = time.monotonic()
    digest = sha256(identity.encode('utf-8')).hexdigest()
    keys = [(operation, 'account', digest, limits[0]),
            (operation, 'peer', request.client.host, limits[1]),
            (operation, 'global', 'local', limits[2])]
    with rate_lock:
        for key, times in list(account_attempts.items()):
            expiry = 60 if key[0] == 'staff_account_suggestions' else 900
            while times and times[0] <= now-expiry:
                times.popleft()
            if not times:
                del account_attempts[key]
        if len(account_attempts) >= 10000 or any(
                len(account_attempts[k[:3]]) >= k[3] for k in keys):
            raise HTTPException(429, 'Too many attempts.', headers={'Retry-After': str(window)})
        for key in keys:
            account_attempts[key[:3]].append(now)


def new_hash(password):
    if not auth.login_slots.acquire(blocking=False):
        raise HTTPException(429, 'Authentication temporarily busy.')
    try:
        return auth.hash_password(password)
    finally:
        auth.login_slots.release()


def create_account(payload, role):
    encoded = new_hash(payload.password.get_secret_value())
    try:
        with account_connection() as db:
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
            db.execute('''UPDATE public.password_reset_tokens SET consumed_at=%s
                WHERE user_id=%s AND consumed_at IS NULL''', (now, user['user_id']))
            db.execute('''INSERT INTO public.password_reset_tokens
                (token_hash,user_id,credential_version,created_at,expires_at,consumed_at)
                VALUES (%s,%s,%s,%s,%s,NULL)''',
                (digest,user['user_id'],user['credential_version'],now,now+timedelta(minutes=RESET_MINUTES)))
        stage = 'reset_email'
        # Fragment keeps the token out of HTTP request URLs and access logs.
        notify_reset_link(user, origin + '/reset-password#token=' + raw_token)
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
    user = create_account(payload, payload.role)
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
    with contextmanager(get_connection)() as db:
        row = db.execute('''SELECT user_id,first_name,last_name,email,role,is_active
            FROM public.users WHERE email=%s''', (payload.email,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Account not found.')
    return row


@router.post('/accounts/suggestions', response_model=Page[AuthUser])
def suggest_accounts(payload: AccountSearchRequest, request: Request,
                     admin=Depends(auth.require_permission('users:read'))):
    rate_limit(request, 'staff_account_suggestions', str(admin['user_id']))
    match = pattern(payload.search)
    where = """ FROM public.users
        WHERE email ILIKE %s ESCAPE '!' OR (first_name || ' ' || last_name) ILIKE %s ESCAPE '!'
            OR CAST(user_id AS text) LIKE %s ESCAPE '!'"""
    params = (match, match, match)
    with contextmanager(get_connection)() as db:
        total = db.execute('SELECT count(*) AS total' + where, params).fetchone()['total']
        rows = db.execute('SELECT user_id,first_name,last_name,email,role,is_active' + where +
                          ' ORDER BY lower(email),user_id LIMIT %s OFFSET %s',
                          (*params, payload.page_size, (payload.page-1)*payload.page_size)).fetchall()
    return dict(items=rows, total=total, page=payload.page, page_size=payload.page_size)


@router.patch('/accounts/role', response_model=AuthUser)
def change_account_role(payload: AccountRoleRequest, request: Request,
                        admin=Depends(auth.require_permission('users:update'))):
    rate_limit(request, 'staff_role_change', str(admin['user_id']))
    try:
        with account_connection() as db:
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
            updated = persist_account_role(db, target, payload.role)
    except InsufficientPrivilege:
        raise HTTPException(503, 'Account role changes are unavailable.') from None
    auth.revoke_user_sessions(target['user_id'])
    return updated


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
