"""Run locally: python -m backend.main (loopback only, no proxy headers)."""
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from ipaddress import ip_address

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .routes import router
from .schemas import ErrorResponse
from .auth import router as auth_router, sessions, attempts, lock
from .database import DatabaseAccessError, read_only_connection
from . import neon_runtime

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application):
    if os.getenv('APP_ENV', 'development') not in ('development', 'local', 'test'):
        raise RuntimeError('This API supports local single-process development only.')
    neon = neon_runtime.required() or os.getenv('DB_ENV') == 'neon_development'
    try:
        if neon:
            try:
                neon_runtime.activate()
                with contextmanager(read_only_connection)():
                    pass
            except Exception:
                raise RuntimeError('Protected Neon local startup rejected.') from None
        yield
    finally:
        if neon:
            neon_runtime.clear_credentials()
        # A restart loses all sessions and counters; no session survives it.
        with lock:
            sessions.clear()
            attempts.clear()


app = FastAPI(title='Retail Management System', version='0.2.0', lifespan=lifespan,
              swagger_ui_oauth2_redirect_url=None,
              responses={404: {'model': ErrorResponse}, 422: {'model': ErrorResponse},
                         503: {'model': ErrorResponse}, 500: {'model': ErrorResponse}})
app.include_router(router)
app.include_router(auth_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '::1'])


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
    uvicorn.run(app, host='127.0.0.1', port=8000, proxy_headers=False, access_log=False)
