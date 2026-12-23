"""Protected Windows runtime profile; no network connections or writes at import.

Only the existing runtime artifact is read. No bootstrap/owner credentials,
provisioning modules, application .env, fallback targets, or credential output.
"""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile

ENDPOINT_SHA256 = '991f7dff6ee17f8e5723d1ec0fc088770fe41a32eb7f791b80bfbfb0f9f146f9'
DEVELOPMENT_ENDPOINT_SHA256 = '1eb8a22a74e3cb6aeb2f13646d29d28f92edfa63c44e44fc5cc69c228e683306'
DEVELOPMENT_BRANCH_ID = 'br-wild-bread-ba82ry1g'
DEVELOPMENT_PROFILE = 'retail-development'
CA_SHA256 = '22b557a27055b33606b6559f37703928d3e4ad79f110b407d04986e1843543d1'
ROLE = 'retail_api_readonly'
TABLES = frozenset({'users','customers','products','invoices','invoice_items'})
BI_ORDER_COLUMNS = {'order_id', 'created_at', 'status', 'items', 'total'}
ORDER_HISTORY_COLUMNS = {'order_id', 'user_id', 'request_id', 'items', 'total', 'created_at', 'payment_method'}
EXPENSE_READ_COLUMNS = {'expense_id', 'category', 'description', 'amount', 'expense_date', 'cancelled_at'}
_required = False
_cached = None
_active_profile = 'retail-api'
logger = logging.getLogger(__name__)


def report_failure(stage, exc):
    """Log only code-owned stage, exception class and a validated SQLSTATE."""
    state = getattr(exc, 'sqlstate', None)
    safe_state = state if isinstance(state, str) and len(state) == 5 and all(
        c in '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ' for c in state) else 'unavailable'
    logger.warning('neon_startup failed stage=%s error_type=%s sqlstate=%s',
                   stage, type(exc).__name__, safe_state)


class NeonRuntimeError(RuntimeError):
    def __init__(self):
        super().__init__('Protected Neon read-only configuration or session rejected.')


def require(condition, check=None):
    if not condition:
        if check:
            logger.warning('neon_startup rejected check=%s', check)
        raise NeonRuntimeError()


def required():
    return _required


def active_profile():
    """Return the profile selected for this process without loading credentials."""
    return _active_profile


def paths(profile=None):
    require(os.name == 'nt' and bool(os.environ.get('APPDATA')))
    selected = profile or _active_profile
    directories = {
        'retail-api': 'retail-api-runtime',
        DEVELOPMENT_PROFILE: 'retail-development-runtime',
    }
    require(selected in directories)
    base = Path(os.environ['APPDATA'])/'postgresql'
    require(base.is_absolute() and base.resolve() == base)
    return base/directories[selected]/'runtime.json', base/'neon-isrg-root-x1.pem'


def ordinary(path):
    require(not path.is_symlink() and not (getattr(path.lstat(),'st_file_attributes',0) & 0x400))


def verify_acl(profile=None):
    # Separate stderr prevents Windows CLIXML progress from corrupting JSON.
    selected = profile or _active_profile
    directories = {'retail-api': 'retail-api-runtime', DEVELOPMENT_PROFILE: 'retail-development-runtime'}
    require(selected in directories)
    directory = directories[selected]
    script = r"""$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';
$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value;
$allowed=@($sid,'S-1-5-18');$p=Join-Path $env:APPDATA 'postgresql/PROFILE_DIRECTORY';
$ok=$true;foreach($path in @($p,(Join-Path $p 'runtime.json'))){
$a=Get-Acl -LiteralPath $path;$rules=@($a.Access);
$ok=$ok -and ($allowed -contains $a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value) -and ($rules.Count -gt 0);
if($path -eq $p){$ok=$ok -and $a.AreAccessRulesProtected};
foreach($r in $rules){$ok=$ok -and ($r.AccessControlType.ToString() -eq 'Allow') -and ($allowed -contains $r.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value)}};
@{valid=$ok}|ConvertTo-Json -Compress"""
    script = script.replace('PROFILE_DIRECTORY', directory)
    executable = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    # Wait for the direct process, never for pipe EOF held by a descendant.
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen([str(executable),'-NoProfile','-NonInteractive','-Command',script],
            stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,close_fds=True,
            shell=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            code = process.wait(timeout=10)
        except BaseException:
            try:process.kill()
            except BaseException:pass
            try:process.wait(timeout=2)
            except BaseException:pass
            raise NeonRuntimeError() from None
        require(code == 0)
        output.seek(0)
        raw = output.read(8193)
        require(len(raw) <= 8192)
        checked = json.loads(raw.decode('utf-8-sig'))
        require(type(checked) is dict and set(checked) == {'valid'} and checked['valid'] is True)


def decrypt(encoded):
    require(os.name == 'nt' and type(encoded) is str)
    cipher = base64.b64decode(encoded,validate=True)
    require(0 < len(cipher) <= 65536)
    class Blob(ctypes.Structure):
        _fields_ = [('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(cipher)
    incoming = Blob(len(cipher),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    unprotect = ctypes.windll.crypt32.CryptUnprotectData
    unprotect.argtypes = [ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,
                          ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    unprotect.restype = wintypes.BOOL
    require(unprotect(ctypes.byref(incoming),None,None,None,None,1,ctypes.byref(outgoing)))
    try:
        return ctypes.string_at(outgoing.pbData,outgoing.cbData).decode('utf-8')
    finally:
        ctypes.memset(outgoing.pbData,0,outgoing.cbData)
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p];free.restype = ctypes.c_void_p
        free(outgoing.pbData)


def validate_connection(kwargs, profile=None):
    selected = profile or _active_profile
    pins = {'retail-api': ENDPOINT_SHA256, DEVELOPMENT_PROFILE: DEVELOPMENT_ENDPOINT_SHA256}
    require(selected in pins)
    _, ca = paths(selected)
    require(set(kwargs) == {'host','port','dbname','user','password','sslmode','sslrootcert'})
    require(type(kwargs['host']) is str and '-pooler' not in kwargs['host']
            and hashlib.sha256(kwargs['host'].encode()).hexdigest() == pins[selected], 'endpoint_pin')
    require(type(kwargs['port']) is int and kwargs['port'] == 5432
            and kwargs['dbname'] == 'neondb' and kwargs['user'] == ROLE
            and kwargs['sslmode'] == 'verify-full', 'port_database_role_tls_configuration')
    require(type(kwargs['password']) is str and 0 < len(kwargs['password']) <= 4096
            and '\x00' not in kwargs['password'])
    ordinary(ca)
    require(Path(kwargs['sslrootcert']).resolve() == ca
            and hashlib.sha256(ca.read_bytes()).hexdigest() == CA_SHA256, 'ca_path_or_hash')


def load_runtime_config(profile=None):
    global _cached
    selected = profile or _active_profile
    stage = 'runtime_paths'
    try:
        if _cached is None:
            profile_path, _ = paths(selected)
            stage = 'profile_file'
            ordinary(profile_path.parent);ordinary(profile_path)
            require(profile_path.resolve() == profile_path and profile_path.stat().st_size <= 65536)
            stage = 'profile_ntfs_acl'
            verify_acl(selected)
            def unique(pairs):
                result = {}
                for key,value in pairs:
                    require(key not in result)
                    result[key] = value
                return result
            stage = 'profile_json'
            data = json.loads(profile_path.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
            stage = 'profile_envelope'
            require(set(data) == {'format','password_protection','environment','NEON_API_PGPASSWORD_DPAPI'}
                and data['format'] == 'retail-runtime-dpapi-v1'
                and data['password_protection'] == 'Windows DPAPI CurrentUser')
            env = data['environment']
            require(type(env) is dict and set(env) == {'DB_ENV','APP_ENV','NEON_PGHOST','NEON_PGPORT',
                'NEON_PGDATABASE','NEON_API_PGUSER','NEON_PGSSLMODE','NEON_PGSSLROOTCERT'}
                and all(type(value) is str for value in env.values()))
            require(env['DB_ENV'] == 'neon_development' and env['APP_ENV'] in ('local','development','test')
                    and env['NEON_PGPORT'] == '5432')
            stage = 'dpapi_current_windows_user'
            password = decrypt(data['NEON_API_PGPASSWORD_DPAPI'])
            candidate = dict(host=env['NEON_PGHOST'],port=5432,dbname=env['NEON_PGDATABASE'],
                user=env['NEON_API_PGUSER'],password=password,
                sslmode=env['NEON_PGSSLMODE'],sslrootcert=env['NEON_PGSSLROOTCERT'])
            stage = 'target_role_tls_ca_validation'
            validate_connection(candidate, selected)
            _cached = candidate
        # Recheck host/role/TLS and actual CA bytes before every connection.
        stage = 'cached_target_role_tls_ca_validation'
        validate_connection(_cached, selected)
        return dict(_cached)
    except Exception as exc:
        report_failure(stage, exc)
        raise NeonRuntimeError() from None


def activate(profile='retail-api'):
    global _required, _cached, _active_profile
    # Latch BEFORE loading: failure must never allow local fallback in this process.
    _required = True
    if profile not in ('retail-api', DEVELOPMENT_PROFILE):
        report_failure('profile_selection', NeonRuntimeError())
        raise NeonRuntimeError()
    if profile != _active_profile:
        _cached = None
    _active_profile = profile
    return load_runtime_config()


def clear_credentials():
    global _cached, _active_profile
    _cached = None  # Keep the Neon-only latch; Python strings cannot guarantee zeroization.
    _active_profile = 'retail-api'


def verify_session(db, kwargs):
    stage = 'session_tls_endpoint'
    try:
        require(db.pgconn.ssl_in_use and db.info.host == kwargs['host'] and db.info.port == 5432)
        stage = 'session_database_role_readonly'
        identity = db.execute("SELECT current_database() AS db,current_user AS role,session_user AS login,current_setting('transaction_read_only') AS readonly").fetchone()
        require(identity == dict(db='neondb',role=ROLE,login=ROLE,readonly='on'))
        if _active_profile == DEVELOPMENT_PROFILE:
            stage = 'development_branch_identity'
            branch = db.execute("SELECT current_setting('neon.branch_id',true) AS branch").fetchone()
            require(branch and branch['branch'] == DEVELOPMENT_BRANCH_ID, 'development_branch_identity')
        stage = 'role_attributes'
        flags = db.execute('SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit FROM pg_roles WHERE rolname=current_user').fetchone()
        require(flags and flags['rolcanlogin'] is True and not any(value for key,value in flags.items() if key != 'rolcanlogin'))
        stage = 'table_privilege_query'
        access = db.execute("""SELECT n.nspname,c.relname,
            has_table_privilege(current_user,c.oid,'SELECT') AS sel,
            has_any_column_privilege(current_user,c.oid,'SELECT') AS colsel,
            has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
             OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE,REFERENCES') AS writes
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')""").fetchall()
        stage = 'required_table_select_set'
        require({(r['nspname'],r['relname']) for r in access if r['sel']} == {('public',t) for t in TABLES})
        stage = 'unexpected_table_or_column_privileges'
        extra = {(r['nspname'], r['relname']) for r in access
                 if r['colsel'] and (r['nspname'] != 'public' or r['relname'] not in TABLES)}
        approved = {('public', 'customer_orders'): (ORDER_HISTORY_COLUMNS, ORDER_HISTORY_COLUMNS | {'status'},
                                                   ORDER_HISTORY_COLUMNS | {'status', 'currency'},
                                                   BI_ORDER_COLUMNS, BI_ORDER_COLUMNS | {'currency'}),
                    ('public', 'expenses'): (EXPENSE_READ_COLUMNS,),
                    ('public', 'inventory_adjustments'): ({
                        'adjustment_id','product_id','stock_code','description','previous_quantity',
                        'new_quantity','changed_at','operation','previous_operational_status','new_operational_status'},),
                    ('public', 'order_returns'): ({'order_id','product_id','quantity','restock','received_at'},)}
        require(not any(r['writes'] for r in access) and extra <= approved.keys())
        for schema, table in sorted(extra):
            columns = db.execute("""SELECT attname FROM pg_attribute
                WHERE attrelid=to_regclass(%s) AND attnum>0 AND NOT attisdropped
                AND has_column_privilege(current_user,attrelid,attnum,'SELECT')""",
                (f'{schema}.{table}',)).fetchall()
            require({row['attname'] for row in columns} in approved[(schema, table)])
        stage = 'forbidden_privilege_query'
        forbidden = db.execute("""SELECT has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS db_create,
            EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege(current_user,oid,'CREATE')) AS schema_create,
            EXISTS(SELECT 1 FROM pg_class WHERE CASE WHEN relkind='S' THEN has_sequence_privilege(current_user,oid,'SELECT,USAGE,UPDATE') ELSE false END) AS sequences,
            EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>current_user AND (pg_has_role(current_user,oid,'SET') OR pg_has_role(current_user,oid,'USAGE'))) AS role_access,
            EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)) AS memberships""").fetchone()
        stage = 'forbidden_database_schema_sequence_membership_privileges'
        if forbidden is not None:
            for key in ('db_create', 'schema_create', 'sequences', 'role_access', 'memberships'):
                require(not forbidden.get(key), 'forbidden_' + key)
        require(forbidden is not None and not any(forbidden.values()))
    except Exception as exc:
        report_failure(stage, exc)
        raise NeonRuntimeError() from None
