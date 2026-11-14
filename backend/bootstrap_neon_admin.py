"""Operator-only Neon bootstrap. No execution is authorized by installing this tool.

The fixed protected profile must be provisioned separately. This module never
creates credentials, roles or grants and never uses the runtime connection.
"""
import argparse
import base64
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from getpass import getpass, GetPassWarning
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import warnings

import psycopg
from psycopg.rows import dict_row

from .bootstrap_admin import BootstrapError as InputPolicyError, InputValidationError, input_require, validate_inputs
from .auth import hash_password, verify_password
from .bootstrap_diagnostics import (BootstrapDiagnostics, INPUT_GUIDANCE, diagnostic_destination,
                                    validate_record, write_diagnostic)

DATABASE = 'neondb'
BOOTSTRAP_ROLE = 'retail_neon_admin_bootstrap'
# Public pins from the verified restore endpoint and approved ISRG Root X1 PEM.
ENDPOINT_SHA256 = '991f7dff6ee17f8e5723d1ec0fc088770fe41a32eb7f791b80bfbfb0f9f146f9'
CA_SHA256 = '22b557a27055b33606b6559f37703928d3e4ad79f110b407d04986e1843543d1'
CONFIRMATION = 'CREATE FIRST SUPER_ADMIN IN NEON neondb'
INSERT_COLUMNS = frozenset(('first_name', 'last_name', 'email', 'password_hash', 'role', 'is_active'))
PROFILE_FORMAT = 'retail-neon-bootstrap-dpapi-v1'
STARTUP_OPTIONS = ('-c default_transaction_read_only=on -c search_path=pg_catalog '
                   '-c statement_timeout=10000 -c lock_timeout=3000 '
                   '-c idle_in_transaction_session_timeout=15000')


class NeonBootstrapError(RuntimeError):
    """Only static messages; do not attach SQL, operator inputs or driver errors."""

    def __init__(self, message, *, diagnostic=None):
        super().__init__(message)
        self.diagnostic = validate_record(diagnostic) if diagnostic is not None else None


class CommitOutcomeUnknown(NeonBootstrapError):
    """A commit was attempted. Reconcile read-only before doing anything else."""

    def __init__(self, message, *, diagnostic=None):
        if diagnostic is None:
            state = BootstrapDiagnostics(stage='commit', connection_attempted=True,
                                         insert_attempted=True, commit_attempted=True)
            state.fail()
            diagnostic = state.record()
        super().__init__(message, diagnostic=diagnostic)


def _classify_failure(state, exception):
    # Never format exception text, arguments, SQLSTATE details or operator values.
    expected = isinstance(exception, (NeonBootstrapError, InputPolicyError, psycopg.Error))
    expected |= state.stage == 'reporting' and isinstance(exception, OSError)
    expected |= state.stage == 'diagnostic_setup' and isinstance(exception, (OSError, ValueError))
    state.fail(expected=expected, cancelled=isinstance(exception, KeyboardInterrupt),
               interrupted=isinstance(exception, EOFError),
               insecure_input=isinstance(exception, GetPassWarning))
    if type(exception) is InputValidationError and state.stage == 'input_policy':
        state.code = exception.code if exception.code in INPUT_GUIDANCE else 'UNEXPECTED_FAILURE'


def require(condition, message):
    if not condition:
        raise NeonBootstrapError(message)


def _protected_directory():
    require(os.name == 'nt' and bool(os.getenv('APPDATA')), 'A Windows operator session is required.')
    return Path(os.environ['APPDATA']) / 'postgresql'


def _profile_path():
    return _protected_directory() / 'retail-neon-admin-bootstrap' / 'bootstrap.json'


def _ca_path():
    return _protected_directory() / 'neon-isrg-root-x1.pem'


def _ca_sha256():
    return hashlib.sha256(_ca_path().read_bytes()).hexdigest()


def _ntfs_metadata():
    # Fixed PowerShell source; no password, path interpolation or visible window.
    script = r"""$ErrorActionPreference='Stop';
$p=Join-Path $env:APPDATA 'postgresql/retail-neon-admin-bootstrap';
$f=Join-Path $p 'bootstrap.json';
$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value;
$result=@{sid=$sid;protected=(Get-Acl -LiteralPath $p).AreAccessRulesProtected};
foreach($name in @('directory','file')) {
 $path=if($name -eq 'directory'){$p}else{$f}; $acl=Get-Acl -LiteralPath $path;
 $result[$name]=@{owner=$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;
 rules=@($acl.Access|ForEach-Object{@{sid=$_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value;type=$_.AccessControlType.ToString();rights=[int]$_.FileSystemRights}})}
}; $result|ConvertTo-Json -Depth 5 -Compress"""
    result = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, text=True, timeout=10,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0, 'Unable to verify protected profile permissions.')
    return json.loads(result.stdout)


def _verify_ntfs():
    metadata = _ntfs_metadata()
    allowed = {metadata['sid'], 'S-1-5-18'}
    require(metadata['protected'] is True, 'Protected directory inheritance must be disabled.')
    for name in ('directory', 'file'):
        item = metadata[name]
        require(item['owner'] in allowed and bool(item['rules']), 'Unapproved profile owner or access rules.')
        require(all(rule['sid'] in allowed and rule['type'] == 'Allow' for rule in item['rules']),
                'Profile access must be limited to the operator and SYSTEM.')
        require(any(rule['sid'] == metadata['sid'] and rule['rights'] & 1 for rule in item['rules']),
                'The operator must be able to read the protected profile.')


def _decrypt_password(encoded):
    require(os.name == 'nt', 'Windows DPAPI CurrentUser is required.')
    raw = base64.b64decode(encoded, validate=True)

    class Blob(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    decrypt = ctypes.windll.crypt32.CryptUnprotectData
    decrypt.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    decrypt.restype = wintypes.BOOL
    require(decrypt(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)),
            'Unable to decrypt the protected bootstrap credential.')
    try:
        return ctypes.string_at(output.pbData, output.cbData).decode('utf-8')
    finally:
        ctypes.memset(output.pbData, 0, output.cbData)
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(output.pbData)


def validate_target(kwargs):
    """Pin host, database, role, port and CA. No libpq URI/service/fallback input."""
    allowed = {'host', 'port', 'dbname', 'user', 'password', 'sslmode', 'sslrootcert', 'connect_timeout'}
    require(isinstance(kwargs, dict) and set(kwargs) == allowed, 'Unexpected bootstrap connection fields.')
    host = kwargs['host']
    require(isinstance(host, str) and re.fullmatch(r'ep-[a-z0-9-]+(?:\.[a-z0-9-]+)*\.neon\.tech', host)
            and '-pooler' not in host and hashlib.sha256(host.encode()).hexdigest() == ENDPOINT_SHA256,
            'The approved direct Neon endpoint is required.')
    require(kwargs['dbname'] == DATABASE and kwargs['user'] == BOOTSTRAP_ROLE,
            'Only the dedicated Neon bootstrap identity is permitted.')
    require(str(kwargs['port']) == '5432' and kwargs['sslmode'] == 'verify-full'
            and type(kwargs['connect_timeout']) is int and kwargs['connect_timeout'] == 5,
            'Verified TLS and the approved connection limits are required.')
    require(isinstance(kwargs['sslrootcert'], str)
            and Path(kwargs['sslrootcert']).resolve() == _ca_path().resolve() and _ca_sha256() == CA_SHA256,
            'The approved protected CA is required.')
    require(isinstance(kwargs['password'], str) and len(kwargs['password']) >= 32
            and '\x00' not in kwargs['password'], 'A dedicated strong bootstrap credential is required.')


def load_profile():
    """Read only the separately approved fixed artifact; never read runtime secrets."""
    try:
        path = _profile_path()
        for item in (path, path.parent):
            require(not item.is_symlink() and not (getattr(item.lstat(), 'st_file_attributes', 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT), 'Linked bootstrap profiles are forbidden.')
        require(not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]),
                'Bootstrap credentials must remain outside the repository.')
        _verify_ntfs()
        require(path.stat().st_size <= 65536, 'Bootstrap profile is too large.')
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
        require(set(data) == {'format', 'connection', 'password_dpapi'} and data['format'] == PROFILE_FORMAT,
                'Unexpected protected bootstrap profile format.')
        connection = data['connection']
        require(isinstance(connection, dict) and 'password' not in connection,
                'Plaintext credentials are forbidden in the profile.')
        kwargs = dict(connection, password=_decrypt_password(data['password_dpapi']))
        validate_target(kwargs)
        return kwargs
    except Exception:
        raise NeonBootstrapError('Protected bootstrap profile validation failed; no connection attempted.') from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate profile fields are forbidden.')
        result[key] = value
    return result


@contextmanager
def _without_libpq_environment():
    """Standalone operator process only; restore environment after the handshake."""
    saved = {key: value for key, value in os.environ.items() if key.startswith('PG')}
    try:
        for key in saved:
            del os.environ[key]
        yield
    finally:
        for key in list(os.environ):
            if key.startswith('PG'):
                del os.environ[key]
        os.environ.update(saved)


def audit_target(connection):
    require(connection.pgconn.ssl_in_use, 'Client TLS is required.')
    identity = connection.execute('SELECT current_database() AS db,current_user AS role,session_user AS login').fetchone()
    require(identity == dict(db=DATABASE, role=BOOTSTRAP_ROLE, login=BOOTSTRAP_ROLE),
            'Connected database or login does not match the approved target.')


def audit_privileges(connection):
    c = connection
    flags = c.execute('''SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit,
        NOT rolcanlogin AS no_login,rolconnlimit<>1 AS bad_limit,
        (rolvaliduntil IS NULL OR rolvaliduntil<=now() OR rolvaliduntil>now()+interval '30 minutes') AS bad_expiry
        FROM pg_roles WHERE rolname=current_user''').fetchone()
    require(flags is not None and not any(flags.values()), 'Bootstrap role attributes or activation window are unsafe.')
    relationships = c.execute('''SELECT pg_get_userbyid(member) AS member,pg_get_userbyid(roleid) AS granted_role,
        admin_option,inherit_option,set_option FROM pg_auth_members
        WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)
           OR roleid=(SELECT oid FROM pg_roles WHERE rolname=current_user)''').fetchall()
    require(relationships == [dict(member='neondb_owner', granted_role=BOOTSTRAP_ROLE,
            admin_option=True, inherit_option=False, set_option=False)], 'Unexpected bootstrap role memberships.')
    checks = c.execute('''SELECT
        EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>current_user AND
            (pg_has_role(current_user,oid,'SET') OR pg_has_role(current_user,oid,'USAGE'))) AS role_access,
        EXISTS(SELECT 1 FROM pg_shdepend WHERE refclassid='pg_authid'::regclass
            AND refobjid=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND deptype='o') AS owns_objects,
        NOT has_database_privilege(current_user,current_database(),'CONNECT') AS missing_connect,
        has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS database_create,
        NOT has_schema_privilege(current_user,'public','USAGE') AS missing_usage,
        EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege(current_user,oid,'CREATE')) AS schema_create,
        EXISTS(SELECT 1 FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname<>'information_schema'
            AND nspname<>'public' AND has_schema_privilege(current_user,oid,'USAGE')) AS other_schema,
        EXISTS(SELECT 1 FROM pg_class WHERE CASE WHEN relkind='S'
            THEN has_sequence_privilege(current_user,oid,'SELECT,USAGE,UPDATE') ELSE false END) AS sequences,
        EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
            AND has_function_privilege(current_user,p.oid,'EXECUTE')) AS custom_functions,
        EXISTS(SELECT 1 FROM pg_shdepend WHERE refclassid='pg_authid'::regclass
            AND refobjid=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND deptype='a'
            AND classid NOT IN ('pg_class'::regclass,'pg_namespace'::regclass,'pg_database'::regclass)) AS other_grants
        ''').fetchone()
    require(checks is not None and not any(checks.values()), 'Unexpected effective bootstrap privileges.')
    relations = c.execute('''WITH objects AS MATERIALIZED (
        SELECT t.oid,n.nspname,t.relname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND t.relkind IN ('r','p','v','m','f'))
        SELECT nspname,relname,has_table_privilege(current_user,oid,'SELECT') AS table_read,
        has_any_column_privilege(current_user,oid,'SELECT') AS column_read,
        has_table_privilege(current_user,oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS table_write,
        has_any_column_privilege(current_user,oid,'INSERT,UPDATE,REFERENCES') AS column_write FROM objects''').fetchall()
    users = [r for r in relations if r['nspname'] == 'public' and r['relname'] == 'users']
    require(len(users) == 1 and users[0]['table_read'] and not users[0]['table_write'],
            'Users requires table SELECT and column-only INSERT.')
    require(all(not any(r[k] for k in ('table_read', 'column_read', 'table_write', 'column_write'))
                for r in relations if r not in users), 'Unrelated relation privileges are forbidden.')
    columns = c.execute('''SELECT attname,has_column_privilege(current_user,attrelid,attname,'INSERT') AS insert_allowed,
        has_column_privilege(current_user,attrelid,attname,'UPDATE,REFERENCES') AS forbidden
        FROM pg_attribute WHERE attrelid='public.users'::regclass AND attnum>0 AND NOT attisdropped''').fetchall()
    require({r['attname'] for r in columns if r['insert_allowed']} == INSERT_COLUMNS
            and not any(r['forbidden'] for r in columns), 'Users column privileges differ from the approved set.')
    for catalog, acl in (('pg_class', 'relacl'), ('pg_attribute', 'attacl'), ('pg_namespace', 'nspacl'),
                         ('pg_database', 'datacl'), ('pg_proc', 'proacl')):
        # Identifiers here are source constants, never operator input.
        count = c.execute(f'''SELECT count(*) AS n FROM {catalog} t CROSS JOIN LATERAL aclexplode(t.{acl}) a
            WHERE (a.grantee=0 OR a.grantee=(SELECT oid FROM pg_roles WHERE rolname=current_user)) AND a.is_grantable''').fetchone()['n']
        require(count == 0, 'Bootstrap grant options are forbidden.')


def audit_schema(connection):
    columns = connection.execute('''SELECT column_name,data_type,character_maximum_length,is_nullable,
        column_default,is_identity,identity_generation FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' ''').fetchall()
    expected = {
        'user_id': ('bigint', None), 'first_name': ('character varying', 100),
        'last_name': ('character varying', 100), 'email': ('character varying', 255),
        'password_hash': ('text', None), 'role': ('character varying', 30),
        'is_active': ('boolean', None), 'created_at': ('timestamp with time zone', None),
    }
    require(len(columns) == len(expected) and {r['column_name'] for r in columns} == set(expected),
            'Users schema differs from the reviewed schema.')
    for row in columns:
        name = row['column_name']
        require((row['data_type'], row['character_maximum_length']) == expected[name]
                and row['is_nullable'] == 'NO', 'Unexpected users column definition.')
        require(row['is_identity'] == ('YES' if name == 'user_id' else 'NO'), 'Unexpected users identity definition.')
        if name == 'user_id':
            require(row['identity_generation'] == 'ALWAYS' and row['column_default'] is None,
                    'GENERATED ALWAYS identity is required; no sequence grants are allowed.')
        else:
            default = {'created_at': 'now()', 'role': "'customer'::character varying", 'is_active': 'true'}.get(name)
            require(row['column_default'] == default, 'Unexpected users default expression.')
    unsafe = connection.execute('''SELECT relrowsecurity,relforcerowsecurity,
        EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.users'::regclass AND NOT tgisinternal) AS triggers,
        EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class='public.users'::regclass) AS rules,
        NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.users'::regclass AND contype='p'
            AND convalidated AND conkey=ARRAY[(SELECT attnum FROM pg_attribute
                WHERE attrelid='public.users'::regclass AND attname='user_id')]::smallint[]) AS missing_primary_key,
        NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.users'::regclass AND contype='u'
            AND convalidated AND conkey=ARRAY[(SELECT attnum FROM pg_attribute
                WHERE attrelid='public.users'::regclass AND attname='email')]::smallint[]) AS missing_email_unique
        FROM pg_class WHERE oid='public.users'::regclass''').fetchone()
    require(unsafe is not None and not any(unsafe.values()), 'Unreviewed users keys, policies, triggers or rules.')


def _begin(connection, *, write):
    mode = 'SERIALIZABLE READ WRITE' if write else 'REPEATABLE READ READ ONLY'
    connection.execute('BEGIN ISOLATION LEVEL ' + mode)
    connection.execute("SET LOCAL transaction_timeout='30s'")


def _preflight(connection, diagnostics=None, *, write=False):
    state = diagnostics if diagnostics is not None else BootstrapDiagnostics()
    prefix = 'serializable' if write else 'readonly'
    state.enter(prefix + '_identity')
    audit_target(connection)
    state.enter(prefix + '_privileges')
    audit_privileges(connection)
    state.enter(prefix + '_schema')
    audit_schema(connection)
    state.enter(prefix + '_empty')
    require(connection.execute('SELECT count(*) AS n FROM public.users').fetchone()['n'] == 0,
            'Users is not empty. Do not retry, overwrite or delete accounts.')


def create_first_admin(kwargs, first_name, last_name, email, password, confirmation, *,
                       execute=False, operation_confirmation=None, diagnostics=None):
    """One INSERT; explicit commit; uncertain commit never triggers automatic retry."""
    connection = None
    commit_attempted = False
    state = diagnostics if diagnostics is not None else BootstrapDiagnostics()
    try:
        state.enter('execution_gate')
        require(execute is True,
                'Explicit Neon execution and operation confirmation are required.')
        state.enter('confirmation')
        require(operation_confirmation == CONFIRMATION,
                'Explicit Neon execution and operation confirmation are required.')
        state.enter('terminal')
        require(sys.stdin.isatty(), 'An interactive operator terminal is required.')
        state.enter('target_validation')
        validate_target(kwargs)
        state.enter('input_policy')
        validate_inputs(first_name, last_name, email, password, confirmation)
        input_require(password != kwargs['password'], 'PASSWORD_SEPARATION_REJECTED')
        state.enter('password_hash')
        encoded = hash_password(password)
        require(isinstance(encoded, str) and encoded.startswith('$argon2id$') and len(encoded) <= 255,
                'Unsupported application password hash.')
        state.enter('db_connect')
        with _without_libpq_environment():
            state.connection_attempted = True
            connection = psycopg.connect(**kwargs, row_factory=dict_row, autocommit=True,
                                         options=STARTUP_OPTIONS, gssencmode='disable')
        state.enter('readonly_begin')
        _begin(connection, write=False)
        _preflight(connection, state)
        state.enter('readonly_rollback')
        connection.rollback()
        state.enter('serializable_begin')
        _begin(connection, write=True)
        _preflight(connection, state, write=True)
        state.enter('insert')
        state.insert_attempted = True
        row = connection.execute('''INSERT INTO public.users(first_name,last_name,email,password_hash,role,is_active)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING user_id''',
            (first_name, last_name, email, encoded, 'super_admin', True)).fetchone()
        state.enter('post_insert_verification')
        stored = connection.execute('''SELECT user_id,first_name,last_name,email,password_hash,role,is_active
            FROM public.users''').fetchall()
        require(row is not None and type(row['user_id']) is int and row['user_id'] > 0 and len(stored) == 1,
                'Post-insert row count or identity verification failed.')
        require(stored[0] == dict(user_id=row['user_id'], first_name=first_name, last_name=last_name,
                email=email, password_hash=encoded, role='super_admin', is_active=True)
                and verify_password(stored[0]['password_hash'], password), 'Post-insert administrator verification failed.')
        commit_attempted = True
        state.enter('commit')
        state.commit_attempted = True
        connection.commit()
        state.commit_acknowledged = True
        state.succeeded()
        return row['user_id']
    except (Exception, KeyboardInterrupt) as exception:
        _classify_failure(state, exception)
        if connection is not None and not commit_attempted:
            try:
                connection.rollback()
            except Exception:
                pass
        if commit_attempted:
            raise CommitOutcomeUnknown('Commit outcome requires read-only reconciliation. Do not rerun provisioning.',
                                       diagnostic=state.record()) from None
        raise NeonBootstrapError('Provisioning stopped before commit. Verify state and retire bootstrap access; do not retry automatically.',
                                 diagnostic=state.record()) from None
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def main(argv=None, *, diagnostics=None):
    state = diagnostics if diagnostics is not None else BootstrapDiagnostics()
    state.enter('arguments')
    arguments = sys.argv[1:] if argv is None else argv
    require(arguments in ([], ['--execute'], ['--help'], ['-h']),
            'Unsupported arguments. Never put credentials or personal information on the command line.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Only after separate live provisioning approval.')
    args = parser.parse_args(arguments)
    require(args.execute, 'Preparation only; live execution requires separate approval and --execute.')
    state.enter('terminal')
    require(sys.stdin.isatty() and sys.stdout.isatty(), 'An interactive operator terminal is required.')
    state.enter('protected_profile')
    kwargs = load_profile()
    state.enter('identity_input')
    first = input('Administrator first name (1-100 characters; no surrounding whitespace/control characters): ')
    last = input('Administrator last name (1-100 characters; no surrounding whitespace/control characters): ')
    email = input('Administrator email (case-sensitive; valid address, max 255 characters; no surrounding spaces): ')
    state.enter('password_input')
    with warnings.catch_warnings():
        warnings.simplefilter('error', GetPassWarning)
        password = getpass('New application password (hidden; 12-128 characters, max 512 UTF-8 bytes; no control/surrogate characters; different from database password): ')
        confirmation = getpass('Confirm application password (hidden; must match exactly): ')
    state.enter('confirmation_input')
    operation = input('Type ' + CONFIRMATION + ' to confirm: ')
    uid = create_first_admin(kwargs, first, last, email, password, confirmation,
                             execute=True, operation_confirmation=operation, diagnostics=state)
    state.enter('reporting')
    print('Neon administrator committed and verified. User ID:', uid)
    print('Retire temporary bootstrap access immediately using the separately approved procedure.')
    state.succeeded()


def _safe_print(message):
    try:
        print(message)
    except (Exception, KeyboardInterrupt):
        # An unavailable output stream must never expose a traceback or trigger retry.
        pass


def run_cli(argv=None, *, diagnostic_path=None):
    state = BootstrapDiagnostics()
    destination = None
    arguments = sys.argv[1:] if argv is None else argv
    try:
        requested = diagnostic_path if diagnostic_path is not None else os.getenv('RETAIL_BOOTSTRAP_DIAGNOSTIC_PATH')
        if requested and arguments == ['--execute']:
            state.enter('diagnostic_setup')
            destination = diagnostic_destination(requested)
        main(argv, diagnostics=state)
        result = 0
    except CommitOutcomeUnknown as exception:
        state = BootstrapDiagnostics(**{k: v for k, v in exception.diagnostic.items() if k != 'version'})
        _safe_print('Commit outcome unknown. Reconcile read-only; do not rerun. Retire temporary bootstrap access.')
        result = 2
    except (Exception, KeyboardInterrupt) as exception:
        if isinstance(exception, NeonBootstrapError) and exception.diagnostic is not None:
            state = BootstrapDiagnostics(**{k: v for k, v in exception.diagnostic.items() if k != 'version'})
        else:
            _classify_failure(state, exception)
        if state.code in INPUT_GUIDANCE:
            _safe_print(INPUT_GUIDANCE[state.code])
        _safe_print('Neon bootstrap stopped. Verify state and retire temporary bootstrap access; do not retry automatically.')
        result = 1
    record = state.record()
    if destination is not None:
        try:
            if not write_diagnostic(destination, record):
                _safe_print('Bootstrap diagnostic destination already exists; it was not overwritten.')
        except (Exception, KeyboardInterrupt):
            _safe_print('Bootstrap diagnostic file unavailable; use the sanitized diagnostic below.')
    _safe_print('BOOTSTRAP_DIAGNOSTIC ' + json.dumps(record, sort_keys=True))
    return result


if __name__ == '__main__':
    raise SystemExit(run_cli())
