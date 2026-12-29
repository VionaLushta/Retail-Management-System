"""Run locally: python -m backend.main (loopback only, no proxy headers)."""
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from ipaddress import ip_address
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .routes import public_catalog, router
from .reporting import router as reporting_router
from .expenses import router as expenses_router
from .schemas import ErrorResponse
from .auth import router as auth_router, sessions, attempts, session_versions, lock
from .accounts import router as accounts_router, account_attempts, rate_lock
from .orders import router as orders_router
from .orders import staff_router as staff_orders_router
from .finance import router as finance_router
from .logistics import router as logistics_router
from .communication import router as communication_router
from .product_pricing import router as pricing_router
from .operations import router as operations_router
from .customer_experience import router as experience_router
from . import product_movements  # Register movement routes on the lifecycle router.
from .order_lifecycle import router as lifecycle_router
from .bi_routes import router as bi_router
from .entity_profiles import router as profile_router
from .database import DatabaseAccessError, check_database_readiness, read_only_connection
from . import neon_runtime
from .email_service import configure_notification_logging
from .config import ConfigurationError
from .account_database import account_connection
from . import session_store
from .observability import observe, configure as configure_http_logging
from .https_profile import https_origin

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application):
    configure_notification_logging()
    configure_http_logging()
    origin = https_origin()
    environment = os.getenv('APP_ENV', 'development')
    if environment not in ('development', 'local', 'test', 'production'):
        raise RuntimeError('Unsupported application environment.')
    production = environment == 'production'
    if production and (not origin or os.getenv('DB_ENV') != 'neon_development'):
        raise RuntimeError('Production requires a canonical HTTPS origin and the protected Neon profile.')
    if production and not session_store.enabled():
        raise RuntimeError('Production requires persistent sessions.')
    neon = neon_runtime.required() or os.getenv('DB_ENV') == 'neon_development'
    try:
        if neon:
            try:
                expected_profile = ('retail-api' if production
                                    else neon_runtime.DEVELOPMENT_PROFILE)
                selected_profile = os.getenv('NEON_RUNTIME_PROFILE', expected_profile)
                if selected_profile != expected_profile:
                    raise RuntimeError('Local runtime must use the isolated development branch.')
                neon_runtime.activate(selected_profile)
                with contextmanager(read_only_connection)() as reader:
                    if production:
                        check_database_readiness(reader)
                        verify_payment_runtime(reader, writer=False)
                if production:
                    with account_connection() as writer:
                        verify_payment_runtime(writer, writer=True)
                        writer.execute('SELECT token_digest FROM public.user_sessions LIMIT 0')
            except Exception as exc:
                neon_runtime.report_failure('startup_readonly_preflight', exc)
                raise RuntimeError('Protected Neon startup rejected.') from None
        yield
    finally:
        if neon:
            neon_runtime.clear_credentials()
        # A restart loses all sessions and counters; no session survives it.
        with lock:
            sessions.clear()
            session_versions.clear()
            attempts.clear()
        with rate_lock:
            account_attempts.clear()


def verify_payment_runtime(db, *, writer):
    access = db.execute('''SELECT
      coalesce(has_function_privilege(current_user,
        to_regprocedure('public.collect_store_payment(bigint,bigint)'), 'EXECUTE'),false) AS legacy,
      coalesce(has_function_privilege(current_user,
        to_regprocedure('public.post_operational_payment(bigint,uuid,text,numeric,text,bigint)'), 'EXECUTE'),false) AS posting,
      coalesce(has_table_privilege(current_user,
        to_regclass('public.operational_payment_events'), 'INSERT,UPDATE,DELETE,TRUNCATE'),false) AS direct_write
    ''').fetchone()
    if access != dict(legacy=False, posting=writer, direct_write=False):
        raise RuntimeError('Production payment privileges rejected.')


app = FastAPI(title='Retail Management System', version='0.2.0', lifespan=lifespan,
              swagger_ui_oauth2_redirect_url=None,
              responses={404: {'model': ErrorResponse}, 422: {'model': ErrorResponse},
                         503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})
app.include_router(router)
from . import store_extras
app.include_router(store_extras.router)
app.include_router(public_catalog)
app.include_router(reporting_router)
app.include_router(expenses_router)
app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(orders_router)
app.include_router(staff_orders_router)
app.include_router(finance_router)
app.include_router(logistics_router)
app.include_router(communication_router)
app.include_router(pricing_router)
app.include_router(bi_router)
app.include_router(profile_router)
app.include_router(operations_router)
app.include_router(experience_router)
app.include_router(lifecycle_router)
from . import stream_api
app.include_router(stream_api.router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '::1'])


@app.get('/api/live', tags=['status'], summary='Check application liveness')
def liveness() -> dict[str, Literal['alive']]:
    return {'status': 'alive'}

@app.get('/api/ready', tags=['status'], summary='Check read-only database readiness')
def readiness() -> dict[str, Literal['ready']]:
    with contextmanager(read_only_connection)() as connection:
        check_database_readiness(connection)
    return {'status': 'ready'}


@app.middleware('http')
async def local_requests_only(request: Request, call_next):
    # Inspect the socket peer, never a client-supplied role or forwarded header.
    try:
        local = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if not local:
        return error(403, 'local_only', 'This API is available only on localhost during development.')
    try:
        response = await call_next(request)
    except Exception as exc:
        # Catch at middleware boundary too, so ASGI servers cannot log a raw
        # configuration/SQL traceback containing secrets after sending a 500.
        logger.error('Request failed (%s).', type(exc).__name__)
        response = error(500, 'internal_error', 'Unable to complete request.')
    actor = getattr(request.state, 'store_admin_id', None)
    if (actor and request.method in {'POST','PATCH','PUT','DELETE'} and response.status_code < 300
            and neon_runtime.required() and store_extras.local_enabled()
            and (request.url.path.startswith(('/api/staff/', '/api/inventory/'))
                 or request.url.path in {'/api/auth/accounts','/api/auth/accounts/role'})):
        try:
            from starlette.concurrency import run_in_threadpool
            await run_in_threadpool(store_extras.record, actor, request.method + ' ' + request.scope['route'].path)
        except Exception as exc:
            logger.error('Activity logging failed (%s).', type(exc).__name__)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if request.url.path.startswith('/api/auth/') and response.status_code == 200:
        response.headers['X-Retail-Stream'] = 'enabled' if os.getenv('RETAIL_STREAM_READER_DSN') else 'disabled'
    return response


@app.middleware('http')
async def request_telemetry(request: Request, call_next):
    return await observe(request, call_next)

def error(status, code, message, headers=None):
    return JSONResponse(status_code=status, content={'error': {'code': code, 'message': message}}, headers=headers)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return error(exc.status_code, {401: 'unauthenticated', 403: 'forbidden', 404: 'not_found',
        405: 'method_not_allowed', 429: 'rate_limited'}.get(exc.status_code, 'http_error'), str(exc.detail), exc.headers)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return error(422, 'validation_error', 'Invalid request parameters or body.')


@app.exception_handler(DatabaseAccessError)
async def database_access_error(request: Request, exc: DatabaseAccessError):
    logger.warning('Restricted API database credentials are required.')
    return error(503, 'database_unavailable', 'Database temporarily unavailable.')


@app.exception_handler(ConfigurationError)
async def database_configuration_error(request: Request, exc: ConfigurationError):
    # Never interpolate the exception or configuration values into logs/responses.
    logger.warning('Database configuration unavailable. Local profile: check root .env '
                   '(PGDATABASE, API_PGUSER, API_PGPASSWORD). '
                   'Neon profile: use backend.neon_development_local with the branch-pinned runtime artifact. '
                   'backend/.env is for SMTP and the optional account writer.')
    return error(503, 'database_unavailable', 'Database temporarily unavailable.')


@app.exception_handler(DatabaseError)
async def database_error(request: Request, exc: DatabaseError):
    # Never log exception messages, SQL, credentials or returned customer data.
    logger.warning('Database operation failed (%s).', type(exc).__name__)
    return error(503, 'database_unavailable', 'Database temporarily unavailable.')


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    logger.error('Request failed (%s).', type(exc).__name__)
    return error(500, 'internal_error', 'Unable to complete request.')


if __name__ == '__main__':
    import uvicorn
    port = 0 if os.getenv('APP_ENV') == 'test' and os.getenv('RETAIL_EPHEMERAL_TEST_PORT') == '1' else 8000
    uvicorn.run(app, host='127.0.0.1', port=port, proxy_headers=False, access_log=False)
