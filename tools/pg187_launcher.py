"""Permanent, opt-in launcher for a separately prepared disposable Windows lab.

No downloads, initdb, service registration, deletion or production entry points.
--check-config is offline; --execute additionally needs real terminal approval.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
from unittest.mock import patch
import warnings
from getpass import getpass, GetPassWarning

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import pg187_lab as lab
from tools import pg187_process as process

CONFIRMATION = 'START ONE DISPOSABLE PG187 LAB ATTEMPT'
CORE = ('postgres.exe', 'initdb.exe', 'pg_ctl.exe', 'pg_controldata.exe')


def read_json(path):
    lab.require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 32768)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            lab.require(key not in result)
            result[key] = value
        return result
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def prepared_config(manifest):
    """Same manifest as the lab runner, but no running PID is required yet."""
    manifest = Path(manifest)
    config = lab.validate_config(read_json(manifest))
    lab.require(manifest.resolve() == config.data_directory.parent/'approval.json')
    lab.require(config.host == '127.0.0.1')
    lab.require((config.data_directory/'PG_VERSION').read_text().strip() == '18')
    return config


def ps_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


class VerifiedLab:
    def __init__(self, config, manifest, password):
        self.config = config
        self.manifest = Path(manifest)
        self.password = password  # Memory only; never serialized or passed to a subprocess.
        self.install = config.data_directory.parent.parent/('retail-pg187-install-'+config.token)
        self.binary = self.install/'portable/pgsql/bin'
        self.counter = 0

    def command(self, args, label):
        self.counter += 1
        output = self.config.data_directory.parent/(str(self.counter)+'-'+label+'.log')
        result = process.run_bounded([str(a) for a in args], output, timeout=10, kill_timeout=2)
        lab.require(result.code == 'LAB_PROCESS_OK' and result.exited)
        lab.require(output.stat().st_size <= 32768)
        return output.read_text(encoding='utf-8-sig')

    def powershell(self, source, label):
        import base64
        encoded = base64.b64encode(source.encode('utf-16-le')).decode('ascii')
        executable = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        return json.loads(self.command([executable,'-NoProfile','-NonInteractive','-EncodedCommand',encoded], label))

    def publisher_and_acl(self, phase):
        # Independent Windows trust validation; the JSON hash record alone is not proof.
        source = "$ErrorActionPreference='Stop'; $sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; $allowed=@($sid,'S-1-5-18'); $ok=$true; "
        for directory in (self.install, self.config.data_directory.parent):
            source += "$a=Get-Acl -LiteralPath "+ps_literal(directory)+"; $ok=$ok -and $a.AreAccessRulesProtected -and ($allowed -contains $a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value); foreach($r in $a.Access){$ok=$ok -and ($r.AccessControlType.ToString() -eq 'Allow') -and ($allowed -contains $r.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value)}; "
        source += "$b=@(); "
        for name in CORE:
            source += "$p="+ps_literal(self.binary/name)+"; $s=Get-AuthenticodeSignature -LiteralPath $p; $b+=@{valid=($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'CN=EnterpriseDB Corporation,'); version_ok=((Get-Item -LiteralPath $p).VersionInfo.FileVersion -eq '18.7')}; "
        source += "@{acl_ok=$ok; binaries=$b}|ConvertTo-Json -Depth 4 -Compress"
        result = self.powershell(source, 'publisher-'+phase)
        return (result.get('acl_ok') is True and len(result.get('binaries',[])) == len(CORE)
                and all(row.get('valid') is True and row.get('version_ok') is True for row in result['binaries']))

    def os_state(self):
        pidfile = self.config.data_directory/'postmaster.pid'
        pid = 0
        if pidfile.exists():
            lines = pidfile.read_text().splitlines()
            lab.require(len(lines) >= 6 and lines[0].isdigit() and int(lines[0]) > 0
                and Path(lines[1]).resolve() == self.config.data_directory
                and lines[3] == str(self.config.port) and lines[5] == '127.0.0.1')
            pid = int(lines[0])
        source = "$ErrorActionPreference='Stop'; $all=@(Get-CimInstance Win32_Process -Filter \"Name='postgres.exe'\"); $mine=@($all|Where-Object {$_.ExecutablePath -eq "+ps_literal(self.binary/'postgres.exe')+"}); "
        source += "$p=@($all|Where-Object {$_.ProcessId -eq "+str(pid)+"}); $ports=@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object {$_.LocalPort -eq "+str(self.config.port)+"}); "
        source += "@{lab_process_count=$mine.Count;port_count=$ports.Count;port_local_only=(@($ports|Where-Object {$_.LocalAddress -ne '127.0.0.1'}).Count -eq 0);port_pid_matches=(@($ports|Where-Object {$_.OwningProcess -ne "+str(pid)+"}).Count -eq 0);pid_exists=($p.Count -eq 1);pid_executable_matches=($p.Count -eq 1 -and $p[0].ExecutablePath -eq "+ps_literal(self.binary/'postgres.exe')+")}|ConvertTo-Json -Compress"
        result = self.powershell(source, 'os-state')
        result['pidfile_exists'] = pidfile.exists()
        return result

    def disk(self, phase):
        lab.require(os.name == 'nt' and phase in ('start','cleanup'))
        lab.require(prepared_config(self.manifest) == self.config)
        lab.require(self.install.resolve() == self.install and self.binary.resolve() == self.binary)
        evidence = read_json(self.install/'binary_verification.json')
        lab.require(type(evidence) is list and len(evidence) == len(CORE)
                    and {r['binary'] for r in evidence} == set(CORE))
        for row in evidence:
            path = self.binary/row['binary']
            lab.require(path.resolve() == path and not path.is_symlink()
                        and row['version'] == '18.7' and row['signature_status'] == 'Valid'
                        and 'CN=EnterpriseDB Corporation,' in row['publisher']
                        and hashlib.sha256(path.read_bytes()).hexdigest().upper() == row['sha256'].upper())
            raw = path.read_bytes()
            offset = struct.unpack_from('<I',raw,0x3c)[0]
            lab.require(raw[:2] == b'MZ' and raw[offset:offset+4] == b'PE\0\0'
                        and struct.unpack_from('<H',raw,offset+4)[0] == 0x8664)
        lab.require(self.publisher_and_acl(phase))
        control = self.command([self.binary/'pg_controldata.exe','-D',self.config.data_directory], 'control-'+phase)
        identity = re.search(r'^Database system identifier:\s*(\d+)',control,re.M)
        lab.require(identity is not None and identity.group(1) == self.config.system_identifier)
        # Do not accept a trust-authenticated substitute for the approved SCRAM lab.
        hba = [line.split() for line in (self.config.data_directory/'pg_hba.conf').read_text().splitlines()
               if line.strip() and not line.lstrip().startswith('#')]
        lab.require(bool(hba) and all(row[-1] == 'scram-sha-256' for row in hba))
        state = self.os_state()
        if phase == 'start':
            lab.require(not state['pidfile_exists'] and state['lab_process_count'] == 0 and state['port_count'] == 0)
            lab.require(re.search(r'^Database cluster state:\s*shut down\s*$', control, re.M) is not None)
        elif state['pidfile_exists']:
            lab.require(state['pid_exists'] is True and state['pid_executable_matches'] is True
                        and state['port_local_only'] is True and state['port_pid_matches'] is True)
        else:
            lab.require(state['lab_process_count'] == 0 and state['port_count'] == 0)
        return True

    def stopped(self):
        state = self.os_state()
        return not state['pidfile_exists'] and state['lab_process_count'] == 0 and state['port_count'] == 0

    def ready(self):
        """Verify actual 180007 identity READ ONLY before any lab database creation."""
        import psycopg
        from psycopg import sql
        from psycopg.rows import dict_row
        c = self.config
        clean = {key:value for key,value in os.environ.items() if not key.startswith('PG')}
        with patch.dict(os.environ,clean,clear=True):
            db = psycopg.connect(host=c.host,hostaddr=c.host,port=c.port,dbname='postgres',user=c.owner,
                password=self.password,passfile=str(c.data_directory.parent/'unused-passfile'),service='',
                sslmode='disable',gssencmode='disable',connect_timeout=5,autocommit=True,row_factory=dict_row,
                options='-c default_transaction_read_only=on -c statement_timeout=10000 -c lock_timeout=3000 -c transaction_timeout=30000')
        try:
            db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
            row = db.execute("""SELECT current_database() AS db,current_user AS role,session_user AS login,
                current_setting('server_version_num') AS version,current_setting('data_directory') AS directory,
                current_setting('cluster_name') AS cluster,current_setting('transaction_read_only') AS readonly,
                inet_server_addr()::text AS address,inet_server_port() AS port,
                (SELECT system_identifier::text FROM pg_control_system()) AS system_id""").fetchone()
            lab.require(row is not None and row['db'] == 'postgres' and row['role'] == c.owner
                and row['login'] == c.owner and row['version'] == '180007'
                and Path(row['directory']).resolve() == c.data_directory and row['cluster'] == c.cluster_name
                and row['readonly'] == 'on' and row['address'] == c.host and row['port'] == c.port
                and row['system_id'] == c.system_identifier)
            databases = {r['datname'] for r in db.execute('SELECT datname FROM pg_database').fetchall()}
            lab.require(databases in ({'postgres','template0','template1'}, {'postgres','template0','template1',c.database}))
            lab.require({r['rolname'] for r in db.execute("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'").fetchall()} == {c.owner})
            lab.require(db.execute("SELECT count(*) AS n FROM pg_class WHERE relnamespace='public'::regnamespace").fetchone()['n'] == 0)
            lab.require(db.execute("SELECT count(*) AS n FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname NOT IN ('public','information_schema')").fetchone()['n'] == 0)
            lab.require(db.execute("SELECT count(*) AS n FROM pg_extension WHERE extname<>'plpgsql'").fetchone()['n'] == 0)
            lab.require(db.execute('SELECT count(*) AS n FROM pg_foreign_server').fetchone()['n'] == 0)
            lab.require(db.execute('SELECT count(*) AS n FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND datname IS NOT NULL').fetchone()['n'] == 0)
            db.rollback()
            if c.database not in databases:
                db.execute('SET default_transaction_read_only=off')
                db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(c.database)))
        finally:
            db.close()
        with lab.connect_lab(c,self.password) as target:
            lab.verify_fresh_cluster(target,c)
        return True

    def tests(self):
        return lab.main(['--execute','--manifest',str(self.manifest)]) == 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check-config',action='store_true')
    mode.add_argument('--execute',action='store_true')
    args = parser.parse_args(argv)
    try:
        config = prepared_config(args.manifest)
        if args.check_config:
            print('LAB_PREPARED_CONFIG_VALIDATED_NO_EXECUTION')
            return 0
        lab.require(sys.stdin.isatty() and sys.stdout.isatty())
        lab.require(input('Type '+CONFIRMATION+' to confirm isolated startup: ') == CONFIRMATION)
        with warnings.catch_warnings():
            warnings.simplefilter('error',GetPassWarning)
            password = getpass('Disposable cluster owner password (hidden): ')
        lab.require(type(password) is str and bool(password))
        verified = VerifiedLab(config,args.manifest,password)
        try:
            report = process.run_prepared_attempt(config,verified.binary/'pg_ctl.exe',execute=True,
                verify_disk=verified.disk,verify_ready=verified.ready,verify_stopped=verified.stopped,
                run_tests=verified.tests)
        finally:
            verified.password = None
            password = None
        print(json.dumps(report,sort_keys=True))
        return 0 if report['succeeded'] else 1
    except (Exception,KeyboardInterrupt):
        print('LAB_LAUNCHER_STOPPED_NO_RETRY')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
