"""Validated read-only targets. Neon never inherits local connection settings."""
from dataclasses import dataclass, field
import os
import re
from . import neon_runtime


class ConfigurationError(RuntimeError):
    """Static messages only: configuration values may contain secrets."""


@dataclass(frozen=True, repr=False)
class DatabaseConfig:
    profile: str
    kwargs: dict = field(repr=False)


def database_config(environ=None):
    env = os.environ if environ is None else environ

    def fail():
        raise ConfigurationError('Invalid or incomplete read-only database configuration.')

    profile = 'neon_development' if neon_runtime.required() else env.get('DB_ENV', 'local')
    if profile not in ('local', 'neon_development'):
        fail()
    environment = env.get('APP_ENV', 'development')
    if environment not in ('development', 'local', 'test', 'production'):
        fail()
    if environment == 'production' and (profile != 'neon_development' or env.get('DB_ENV') != 'neon_development'):
        fail()
    # These libpq overrides could redirect a validated host or alter sessions.
    if any(env.get(key) for key in ('PGSERVICE', 'PGSERVICEFILE', 'PGHOSTADDR', 'PGOPTIONS')):
        fail()
    if profile == 'neon_development':
        # All entry points use the same protected loader; plaintext passwords and
        # conflicting legacy overrides cannot redirect an approved Neon session.
        if env.get('NEON_API_PGPASSWORD'):
            fail()
        # A dedicated launcher may already have latched a non-default profile.
        # Loading it here must not silently reset the process to the default target.
        expected_runtime = ('retail-api' if environment == 'production'
                            else neon_runtime.DEVELOPMENT_PROFILE)
        if neon_runtime.required():
            if neon_runtime.active_profile() != expected_runtime:
                fail()
            kwargs = neon_runtime.load_runtime_config(expected_runtime)
        else:
            kwargs = neon_runtime.activate(expected_runtime)
        fields = {'NEON_PGHOST':'host', 'NEON_PGPORT':'port', 'NEON_PGDATABASE':'dbname',
                  'NEON_API_PGUSER':'user', 'NEON_PGSSLMODE':'sslmode', 'NEON_PGSSLROOTCERT':'sslrootcert'}
        if any(env.get(key) and env[key] != str(kwargs[field]) for key,field in fields.items()):
            fail()
        return DatabaseConfig(profile, kwargs)
    host = env.get('PGHOST', '127.0.0.1')
    database = env.get('PGDATABASE', '')
    port = env.get('PGPORT', '5432')
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        fail()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', database):
        fail()
    if host not in ('127.0.0.1', 'localhost', '::1'):
        fail()
    user, password = env.get('API_PGUSER'), env.get('API_PGPASSWORD')
    if bool(user) != bool(password):
        fail()
    # Preserve the existing local fallback; the privilege gate still applies.
    if not user:
        user, password = env.get('PGUSER'), env.get('PGPASSWORD')
    mode = env.get('PGSSLMODE') or 'prefer'
    if mode not in ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full'):
        fail()
    tls = dict(sslmode=mode)
    if not user or not password or user != user.strip():
        fail()
    return DatabaseConfig(profile, dict(host=host, port=int(port), dbname=database,
                                       user=user, password=password, **tls))
