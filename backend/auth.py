"""Local single-process authentication. No database writes or default accounts."""
from collections import defaultdict, deque
from contextlib import contextmanager
from hashlib import sha256
import secrets
from threading import Lock, BoundedSemaphore
import time
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .https_profile import https_origin
from .database import get_connection
from .schemas import AuthUser, LoginRequest
from .permissions import PERMISSIONS, has_permission
from . import session_store
from .email_service import notify_account_event, ENABLED_ROLES, logger as notification_logger

ROLES = frozenset(PERMISSIONS)
COOKIE = 'retail_session'
SESSION_SECONDS = 1800
REMEMBERED_CUSTOMER_SESSION_SECONDS = 7 * 24 * 60 * 60
hasher = PasswordHasher(type=Type.ID, time_cost=3, memory_cost=65536, parallelism=4)
# Random dummy hash equalizes unknown-email and inactive-user password work.
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
lock = Lock()
sessions = {}
session_versions = {}
session_started = {}
attempts = defaultdict(deque)
login_slots = BoundedSemaphore(2)


def hash_password(password):
    if not 12 <= len(password) <= 128 or len(password.encode('utf-8')) > 512:
        raise ValueError('New passwords must contain 12-128 characters, at most 512 UTF-8 bytes.')
    return hasher.hash(password)


def verify_password(encoded, password):
    if not isinstance(encoded, str) or not encoded.startswith('$argon2id$'):
        return False
    try:
        return hasher.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def user_by_email(email):
    with contextmanager(get_connection)() as db:
        return db.execute('''SELECT user_id,first_name,last_name,email,password_hash,role,is_active,credential_version
            FROM public.users WHERE email=%s''', (email,)).fetchone()


def user_by_id(user_id):
    with contextmanager(get_connection)() as db:
        return db.execute('SELECT user_id,first_name,last_name,email,role,is_active,credential_version FROM public.users WHERE user_id=%s', (user_id,)).fetchone()


def key_for(token):
    return sha256(token.encode('ascii')).hexdigest()


def remove_session(key):
    sessions.pop(key, None)
    session_versions.pop(key, None)
    session_started.pop(key, None)


def revoke(token):
    if token and token.isascii() and len(token) <= 128:
        with lock:
            remove_session(key_for(token))


def create_session(user_id, previous=None, *, credential_version=0, lifetime=SESSION_SECONDS):
    if session_store.enabled():
        token = secrets.token_urlsafe(32)
        previous_digest = key_for(previous) if previous and previous.isascii() and len(previous) == 43 else None
        session_store.create(key_for(token), user_id, credential_version, lifetime, previous_digest)
        return token
    now = time.monotonic()
    revoke(previous)
    token = secrets.token_urlsafe(32)
    key = key_for(token)
    with lock:
        for existing_key, value in list(sessions.items()):
            if value[1] <= now:
                remove_session(existing_key)
        if len(sessions) >= 10000:
            raise HTTPException(503, 'Authentication temporarily unavailable.')
        sessions[key] = (user_id, now + lifetime)
        session_versions[key] = credential_version
        session_started[key] = datetime.now(timezone.utc)
    return token


def revoke_user_sessions(user_id):
    with lock:
        for key, value in list(sessions.items()):
            if value[0] == user_id:
                remove_session(key)


def get_current_user(request: Request):
    token = request.cookies.get(COOKIE)
    if not token or not token.isascii() or len(token) != 43:
        raise HTTPException(401, 'Authentication required.')
    if session_store.enabled():
        session = session_store.get(key_for(token))
        if not session:
            raise HTTPException(401, 'Authentication required.')
        user = user_by_id(session['user_id'])
        if (not user or not user['is_active'] or user['role'] not in ROLES
                or user.get('credential_version', 0) != session['credential_version']):
            raise HTTPException(401, 'Authentication required.')
        if user['role'] == 'super_admin':
            request.state.store_admin_id = user['user_id']
        return user
    with lock:
        session = sessions.get(key_for(token))
        version = session_versions.get(key_for(token), 0)
        if session and session[1] <= time.monotonic():
            remove_session(key_for(token))
            session = None
    if not session:
        raise HTTPException(401, 'Authentication required.')
    # Re-read role and activation on every request: never trust client claims
    # or a stale role stored in a session.
    user = user_by_id(session[0])
    if (not user or not user['is_active'] or user['role'] not in ROLES
            or user.get('credential_version', 0) != version):
        revoke(token)
        raise HTTPException(401, 'Authentication required.')
    if user['role'] == 'super_admin':
        request.state.store_admin_id = user['user_id']
    return user


def require_permission(permission):
    def dependency(user=Depends(get_current_user)):
        if not has_permission(user['role'], permission):
            raise HTTPException(403, 'Access denied.')
        return user
    return dependency


def require_roles(*allowed):
    def dependency(user=Depends(get_current_user)):
        if user['role'] not in allowed:
            raise HTTPException(403, 'Access denied.')
        return user
    return dependency


def same_origin(request: Request):
    if request.query_params:
        raise HTTPException(422, 'Query parameters are not accepted here.')
    check_same_origin(request)


def check_same_origin(request: Request):
    origin = request.headers.get('origin')
    if origin is not None and origin != (https_origin() or str(request.base_url).rstrip('/')):
        raise HTTPException(403, 'Cross-origin authentication request denied.')
    if request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, 'Cross-site authentication request denied.')


def limit_login(request: Request, email):
    now = time.monotonic()
    peer = request.client.host
    account = sha256(email.encode('utf-8')).hexdigest()
    with lock:
        for key, times in list(attempts.items()):
            while times and times[0] <= now-300:
                times.popleft()
            if not times:
                del attempts[key]
        # Reserve counters BEFORE hashing, so concurrent requests are bounded.
        if len(attempts) >= 20000:
            raise HTTPException(429, 'Too many login attempts.', headers={'Retry-After': '300'})
        keys = [('peer', peer, 30), ('account', account, 5), ('global', 'local', 60)]
        if any(len(attempts[(kind, value)]) >= maximum for kind, value, maximum in keys):
            raise HTTPException(429, 'Too many login attempts.', headers={'Retry-After': '300'})
        for kind, value, _ in keys:
            attempts[kind, value].append(now)


router = APIRouter(prefix='/api/auth', tags=['authentication'], dependencies=[Depends(same_origin)])


@router.post('/login', response_model=AuthUser)
def login(payload: LoginRequest, request: Request, response: Response, background_tasks: BackgroundTasks):
    limit_login(request, payload.email)
    if not login_slots.acquire(blocking=False):
        raise HTTPException(429, 'Too many login attempts.', headers={'Retry-After': '1'})
    try:
        user = user_by_email(payload.email)
        encoded = user['password_hash'] if user and user['is_active'] else dummy_hash
        valid = verify_password(encoded, payload.password.get_secret_value())
        if not valid or not user or not user['is_active'] or user['role'] not in ROLES:
            raise HTTPException(401, 'Invalid email or password.')
        customer = user['role'] == 'customer'
        remember = customer and payload.remember_me
        lifetime = REMEMBERED_CUSTOMER_SESSION_SECONDS if remember else SESSION_SECONDS
        token = create_session(user['user_id'], request.cookies.get(COOKIE),
                               credential_version=user.get('credential_version', 0), lifetime=lifetime)
        max_age = None if customer and not remember else lifetime
        response.set_cookie(COOKIE, token, max_age=max_age, httponly=True,
                            secure=bool(https_origin()), samesite='strict', path='/api')
        if user['role'] in ENABLED_ROLES:
            background_tasks.add_task(
                notify_account_event,
                {'role': user['role'], 'email': user['email']}, 'login',
                occurred_at=datetime.now(timezone.utc))
            notification_logger.info('account_email login_task_scheduled')
        else:
            notification_logger.info('account_email skipped reason=role_not_enabled')
        return user
    finally:
        login_slots.release()


@router.get('/me', response_model=AuthUser)
def me(user=Depends(get_current_user)):
    return user


class ActiveSession(BaseModel):
    current: bool
    started_at: datetime | None
    expires_at: datetime


@router.get('/sessions', response_model=list[ActiveSession])
def active_sessions(request: Request, user=Depends(get_current_user)):
    current = key_for(request.cookies[COOKIE])
    if session_store.enabled():
        return session_store.list_for(user['user_id'], user.get('credential_version', 0), current)
    now = time.monotonic()
    wall_time = datetime.now(timezone.utc)
    with lock:
        rows = [
            {'current': key == current, 'started_at': session_started.get(key),
             'expires_at': wall_time + timedelta(seconds=expires - now)}
            for key, (owner, expires) in sessions.items()
            if owner == user['user_id'] and expires > now
            and session_versions.get(key, 0) == user.get('credential_version', 0)
        ]
    return sorted(rows, key=lambda row: (not row['current'], -row['expires_at'].timestamp()))


@router.post('/sessions/revoke-others', status_code=204)
def revoke_other_sessions(request: Request, user=Depends(get_current_user)):
    current = key_for(request.cookies[COOKIE])
    if session_store.enabled():
        session_store.revoke_others(user['user_id'], user.get('credential_version', 0), current)
        return
    with lock:
        for key, (owner, _) in list(sessions.items()):
            if key != current and owner == user['user_id']:
                remove_session(key)


class SecurityEvent(BaseModel):
    actor_id: str
    action: str
    entity_id: str
    occurred_at: datetime
    previous_role: str | None
    new_role: str | None


@router.get('/security-audit', response_model=list[SecurityEvent])
def security_audit(admin=Depends(require_roles('super_admin'))):
    if not session_store.enabled():
        raise HTTPException(503, 'Persistent security audit is not configured.')
    return session_store.audit_entries()


@router.post('/logout', status_code=204)
def logout(request: Request):
    # Idempotent, including an expired cookie. Hash is removed server-side;
    # replay of this token subsequently fails. Other sessions are unaffected.
    token = request.cookies.get(COOKIE)
    if session_store.enabled():
        if token and token.isascii() and len(token) == 43:
            session_store.revoke(key_for(token), audit=True)
    else:
        revoke(token)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path='/api', httponly=True,
                           secure=bool(https_origin()), samesite='strict')
    return response
