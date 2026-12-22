"""Run locally: python -m backend.main (loopback only, no proxy headers)."""
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from ipaddress import IPv4Address, ip_address, ip_network

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .routes import public_catalog, router
from . import store_extras
from starlette.concurrency import run_in_threadpool
from .store_operations import router as store_router
from .schemas import ErrorResponse
from .auth import router as auth_router, sessions, attempts, session_versions, lock
from .accounts import router as accounts_router, account_attempts, rate_lock
from .orders import router as orders_router
from .orders import staff_router as staff_orders_router
from .database import DatabaseAccessError, read_only_connection
from . import neon_runtime
from .email_service import configure_notification_logging
from .config import ConfigurationError

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application):
    configure_notification_logging()
    if os.getenv('APP_ENV', 'development') not in ('development', 'local', 'test'):
        raise RuntimeError('This API supports local single-process development only.')
    neon = neon_runtime.required() or os.getenv('DB_ENV') == 'neon_development'
    try:
        if neon:
            try:
                neon_runtime.activate()
                with contextmanager(read_only_connection)():
                    pass
            except Exception as exc:
                neon_runtime.report_failure('startup_readonly_preflight', exc)
                raise RuntimeError('Protected Neon local startup rejected.') from None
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


app = FastAPI(title='Retail Management System', version='0.2.0', lifespan=lifespan,
              swagger_ui_oauth2_redirect_url=None,
              responses={404: {'model': ErrorResponse}, 422: {'model': ErrorResponse},
                         503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})
app.include_router(router)
app.include_router(store_router)
app.include_router(store_extras.router)
app.include_router(public_catalog)
app.include_router(auth_router)
app.include_router(accounts_router)
app.include_router(orders_router)
app.include_router(staff_orders_router)
trusted_hosts = ['127.0.0.1', 'localhost', '::1']
if lan_host := os.getenv('RETAIL_LAN_HOST'):
    address = IPv4Address(lan_host)
    if not any(address in ip_network(network)
               for network in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise RuntimeError('RETAIL_LAN_HOST must be a private IPv4 address.')
    trusted_hosts.append(str(address))
app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)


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
    actor = getattr(request.state, 'admin_id', None)
    if (actor and request.method in {'POST', 'PATCH', 'PUT', 'DELETE'}
            and response.status_code < 300 and neon_runtime.required()
            and (request.url.path.startswith(('/api/staff/', '/api/inventory/'))
                 or request.url.path in {'/api/auth/accounts', '/api/auth/accounts/role'})):
        try:
            await run_in_threadpool(store_extras.record, actor, request.method + ' ' + request.scope['route'].path)
        except Exception as exc:
            logger.error('Activity logging failed (%s).', type(exc).__name__)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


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
                   'Neon profile: use backend.neon_local with the existing protected runtime artifact. '
                   'backend/.env is SMTP-only.')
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


def serve(port: int = 8000):
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=port, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    serve()
