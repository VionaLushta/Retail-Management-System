"""Prepare the branch-pinned read-only runtime profile using Neon CLI auth."""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

PROJECT_ID = 'little-grass-18289362'
BRANCH_ID = 'br-wild-bread-ba82ry1g'
PROFILE_NAME = 'retail-dev-repair'
HOST_PIN = '1eb8a22a74e3cb6aeb2f13646d29d28f92edfa63c44e44fc5cc69c228e683306'
CA_PIN = '22b557a27055b33606b6559f37703928d3e4ad79f110b407d04986e1843543d1'
_stage = 'startup'


class DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def protect(password):
    raw = bytearray(password.encode('utf-8'))
    source = ctypes.create_string_buffer(bytes(raw))
    incoming = DataBlob(len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = DataBlob()
    try:
        function = ctypes.windll.crypt32.CryptProtectData
        function.argtypes = [ctypes.POINTER(DataBlob), wintypes.LPCWSTR, ctypes.c_void_p,
                             ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                             ctypes.POINTER(DataBlob)]
        function.restype = wintypes.BOOL
        if not function(ctypes.byref(incoming), 'Retail Studio Neon development runtime',
                        None, None, None, 1, ctypes.byref(outgoing)):
            raise RuntimeError('dpapi')
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        for index in range(len(raw)):
            raw[index] = 0
        if outgoing.pbData:
            ctypes.windll.kernel32.LocalFree(outgoing.pbData)


def create_acl(directory):
    identity = subprocess.run(['whoami.exe', '/user', '/fo', 'csv', '/nh'],
                              check=True, capture_output=True, text=True, timeout=10).stdout.strip()
    sid = identity.rsplit(',', 1)[-1].strip().strip('"')
    if not re.fullmatch(r'S-1-[0-9-]+', sid):
        raise RuntimeError('sid')
    commands = (
        ['/inheritance:r'],
        ['/remove:g', '*S-1-5-32-544'],
        ['/remove:d', '*S-1-5-32-544'],
        ['/grant:r', f'*{sid}:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'],
        ['/setowner', f'*{sid}'],
    )
    for arguments in commands:
        subprocess.run(['icacls.exe', str(directory), *arguments], check=True,
                       capture_output=True, text=True, timeout=10)


def prepare():
    global _stage
    _stage = 'platform'
    if os.name != 'nt' or not os.environ.get('APPDATA'):
        raise RuntimeError('platform')
    base = Path(os.environ['APPDATA']) / 'postgresql'
    directory = base / 'retail-development-runtime'
    profile = directory / 'runtime.json'
    ca = base / 'neon-isrg-root-x1.pem'
    _stage = 'certificate'
    if (not base.is_absolute() or base.resolve() != base or not ca.is_file()
            or ca.is_symlink() or ca.resolve() != ca
            or hashlib.sha256(ca.read_bytes()).hexdigest() != CA_PIN):
        raise RuntimeError('ca')
    if directory.exists() or directory.is_symlink():
        raise RuntimeError('exists')

    _stage = 'neon_cli_connection'
    command = ['npx.cmd', '--yes', 'neonctl', 'connection-string', BRANCH_ID,
               '--project-id', PROJECT_ID, '--role-name', 'retail_api_readonly',
               '--database-name', 'neondb', '--profile', PROFILE_NAME]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    if result.returncode != 0:
        raise RuntimeError('neon_cli')
    _stage = 'connection_validation'
    connection = result.stdout.strip()
    match = re.fullmatch(r'postgresql://([^:/?#]+):([^@/?#]+)@([^/:?#]+)(?::([0-9]+))?/([^?#]+)(?:\?[^#]*)?', connection)
    if not match:
        raise RuntimeError('connection')
    from urllib.parse import unquote
    user, password, host, port, database = (unquote(value or '') for value in match.groups())
    if (user != 'retail_api_readonly' or database != 'neondb' or port not in ('', '5432')
            or '-pooler' in host or hashlib.sha256(host.encode()).hexdigest() != HOST_PIN
            or len(password) > 4096 or '\x00' in password):
        raise RuntimeError('target')

    _stage = 'secure_directory_create'
    directory.mkdir(mode=0o700)
    _stage = 'secure_directory_acl'
    create_acl(directory)
    _stage = 'dpapi_encrypt'
    payload = {
        'format': 'retail-runtime-dpapi-v1',
        'password_protection': 'Windows DPAPI CurrentUser',
        'environment': {
            'DB_ENV': 'neon_development', 'APP_ENV': 'development',
            'NEON_PGHOST': host, 'NEON_PGPORT': '5432', 'NEON_PGDATABASE': 'neondb',
            'NEON_API_PGUSER': 'retail_api_readonly', 'NEON_PGSSLMODE': 'verify-full',
            'NEON_PGSSLROOTCERT': str(ca),
        },
        'NEON_API_PGPASSWORD_DPAPI': base64.b64encode(protect(password)).decode('ascii'),
    }
    data = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    _stage = 'profile_write'
    descriptor = os.open(profile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
    except BaseException:
        try:
            profile.unlink()
        except OSError:
            pass
        raise
    _stage = 'complete'
    return profile


if __name__ == '__main__':
    try:
        prepare()
        print('NEON_RETAIL_DEVELOPMENT_RUNTIME_PREPARED')
    except Exception as exc:
        reason = str(exc)
        allowed = {'platform', 'ca', 'exists', 'neon_cli', 'connection', 'target', 'sid', 'dpapi'}
        print(reason if reason in allowed else 'NEON_RETAIL_DEVELOPMENT_RUNTIME_FAILED stage=' + _stage
              + ' error_type=' + type(exc).__name__)
        raise SystemExit(1)
