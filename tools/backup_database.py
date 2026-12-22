"""Create an immutable PostgreSQL logical backup using an explicit libpq service."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import psycopg

ROLE = 'retail_backup_reader'
AUDIT = """
    SELECT current_database(),session_user,current_user,current_setting('transaction_read_only'),
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user
             AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit)),
           EXISTS (SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)),
           EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname='public' AND c.relkind IN ('r','p','S')
              AND CASE WHEN c.relkind='S' THEN NOT has_sequence_privilege(c.oid,'SELECT')
                           OR has_sequence_privilege(c.oid,'USAGE,UPDATE')
                       ELSE NOT has_table_privilege(c.oid,'SELECT')
                           OR has_table_privilege(c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,MAINTAIN')
                           OR has_any_column_privilege(c.oid,'INSERT,UPDATE,REFERENCES') END)
"""


def backup(service, database, directory, binaries):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', service):
        raise ValueError('Invalid libpq service name.')
    if any(key.upper().startswith('PG') and key.upper() not in ('PGSERVICEFILE','PGPASSFILE')
           for key in os.environ):
        raise ValueError('Remove ambient libpq overrides before using the reviewed service.')
    directory = directory.resolve(strict=True)
    if directory.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError('Store application backups outside the checkout.')
    executable = '.exe' if os.name=='nt' else ''
    conninfo = f'service={service} sslmode=verify-full'
    with psycopg.connect(conninfo,connect_timeout=5,
                         options='-c default_transaction_read_only=on') as db:
        actual = db.execute(AUDIT).fetchone()
        if not db.pgconn.ssl_in_use or tuple(actual) != (database,ROLE,ROLE,'on',False,False,False):
            raise RuntimeError('Backup database identity or grants rejected.')
    now = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    with TemporaryDirectory(prefix='partial-',dir=directory) as temp:
        work = Path(temp)
        archive = work/'database.dump'
        manifest = work/'manifest.json'
        env = {key:value for key,value in os.environ.items()
               if not key.upper().startswith('PG') or key.upper() in ('PGSERVICEFILE','PGPASSFILE')}
        # Explicit service; no connection URL or password in process arguments.
        subprocess.run([str(binaries/('pg_dump'+executable)),'--no-password','--format=custom','--lock-wait-timeout=5000',
                        '--file',str(archive),'--dbname',conninfo],
                       check=True,env=env,timeout=1800,capture_output=True)
        reviewed = subprocess.run([str(binaries/('pg_restore'+executable)),'--list',str(archive)],
                                  check=True,timeout=60,capture_output=True,text=True)
        if ' SEQUENCE SET ' not in reviewed.stdout:
            raise RuntimeError('Backup archive is missing sequence state.')
        with archive.open('rb') as handle:
            sha256 = hashlib.file_digest(handle,'sha256').hexdigest()
        manifest.write_text(json.dumps({'created_utc':now,'sha256':sha256,'bytes':archive.stat().st_size},indent=2))
        target = directory/now
        target.mkdir(mode=0o700)
        archive.rename(target/archive.name)
        manifest.rename(target/manifest.name)
    return target


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service',required=True)
    parser.add_argument('--database',required=True)
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--postgres-bin',type=Path,required=True)
    args=parser.parse_args()
    try:
        print(backup(args.service,args.database,args.directory,args.postgres_bin))
    except (psycopg.Error,OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        parser.exit(1,f'Backup failed ({type(exc).__name__}). Check approved service and backup storage.\n')
