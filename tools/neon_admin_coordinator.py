"""Reviewed operator coordinator. Import-safe; execution needs separate live approval.

Never run this module as a test. The --execute gate does not itself authorize a
live attempt. Supply a fresh, already protected metadata directory.
"""
import argparse
from pathlib import Path
import os
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
REFERENCE=Path.home()/'Documents/Retail-Database-Verification/neon_restore_20261108_064331/neon_restore_report.json'


# Codes and stages are fixed source constants; never serialize exception messages.
PREFLIGHT_STAGES = {'PREFLIGHT_ENDPOINT_REJECTED': 'readonly_endpoint',
 'PREFLIGHT_TARGET_SETTINGS_REJECTED': 'readonly_target_settings',
 'PREFLIGHT_CA_REJECTED': 'readonly_ca',
 'PREFLIGHT_PROFILE_LOCATION_REJECTED': 'readonly_profile_location',
 'PREFLIGHT_METADATA_LOCATION_REJECTED': 'readonly_metadata_location',
 'PREFLIGHT_PROFILE_IDENTITY_REJECTED': 'readonly_profile_identity',
 'PREFLIGHT_CONNECTION_TLS_REJECTED': 'readonly_connection_tls',
 'PREFLIGHT_CONNECTION_IDENTITY_REJECTED': 'readonly_connection_identity',
 'PREFLIGHT_TARGET_TLS_REJECTED': 'readonly_target_tls',
 'PREFLIGHT_DATABASE_IDENTITY_REJECTED': 'readonly_database_identity',
 'PREFLIGHT_USERS_NOT_EMPTY': 'readonly_users_empty',
 'PREFLIGHT_BOOTSTRAP_ROLE_PRESENT': 'readonly_bootstrap_absent',
 'PREFLIGHT_LOGIN_ROLES_REJECTED': 'readonly_login_roles',
 'PREFLIGHT_DATABASE_GRANTS_REJECTED': 'readonly_database_grants',
 'PREFLIGHT_TABLE_INVENTORY_REJECTED': 'readonly_table_inventory',
 'PREFLIGHT_PUBLIC_SCHEMA_REJECTED': 'readonly_public_schema',
 'PREFLIGHT_PUBLIC_RELATION_GRANTS_REJECTED': 'readonly_public_relation_grants',
 'PREFLIGHT_RUNTIME_ATTRIBUTES_REJECTED': 'readonly_runtime_attributes',
 'PREFLIGHT_RUNTIME_SELECT_REJECTED': 'readonly_runtime_select',
 'PREFLIGHT_RUNTIME_FORBIDDEN_ACCESS': 'readonly_runtime_forbidden_access',
 'PREFLIGHT_SERVER_VERSION_REJECTED': 'readonly_server_version',
 'PREFLIGHT_CONNECT_FAILED': 'readonly_connect'}


class CoordinatorPreflightError(RuntimeError):
    def __init__(self, code):
        if type(code) is not str or code not in PREFLIGHT_STAGES:
            raise ValueError('Unknown coordinator diagnostic code.')
        self.code = code
        self.stage = PREFLIGHT_STAGES[code]
        super().__init__(code)


class PreflightDiagnostics:
    def __init__(self):
        self.code = None
        self.stage = None
        self.connection_attempted = False
        self.connection_established = False

    def check(self, code, predicate):
        error = CoordinatorPreflightError(code)
        self.stage = error.stage
        try:
            accepted = predicate()
        except Exception:
            accepted = False
        if not accepted:
            self.code = code
            raise error from None

    def record(self):
        return dict(coordinator_preflight_code=self.code, coordinator_preflight_stage=self.stage,
                    coordinator_connection_attempted=self.connection_attempted,
                    coordinator_connection_established=self.connection_established)


def main(argv=None):
 diagnostics=PreflightDiagnostics()
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--execute',action='store_true')
 parser.add_argument('--metadata-directory',type=Path,required=True)
 args=parser.parse_args(argv)
 if not __debug__:parser.error('Optimization must remain disabled for reviewed assertions.')
 if not args.execute:parser.error('Separate approval and --execute required.')
 metadata_directory=args.metadata_directory.resolve()
 repository=Path(__file__).resolve().parents[1]
 protected=Path(os.environ['APPDATA'])/'postgresql'
 if (not metadata_directory.is_dir() or args.metadata_directory.is_symlink()
     or metadata_directory.is_relative_to(repository)
     or metadata_directory.is_relative_to(protected.resolve())
     or any(metadata_directory.iterdir())):
  parser.error('A fresh protected metadata directory outside the repository is required.')
 # Verify owner and all access rules before any credential read or connection.
 import subprocess,json
 script=r"""$ErrorActionPreference='Stop'; $p=$env:RETAIL_PREFLIGHT_METADATA;
 $sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value;
 $a=Get-Acl -LiteralPath $p;
 @{sid=$sid;owner=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;
 protected=$a.AreAccessRulesProtected;rules=@($a.Access|ForEach-Object{
 @{sid=$_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value;type=$_.AccessControlType.ToString()}})}|ConvertTo-Json -Depth 5 -Compress"""
 checked=subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',script],
  env=dict(os.environ,RETAIL_PREFLIGHT_METADATA=str(metadata_directory)),capture_output=True,
  text=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
 if checked.returncode:parser.error('Cannot verify metadata protection.')
 access=json.loads(checked.stdout);allowed={access['sid'],'S-1-5-18'}
 if not (access['protected'] and access['owner'] in allowed and access['rules']
  and all(r['sid'] in allowed and r['type']=='Allow' for r in access['rules'])):
  parser.error('Metadata directory permissions rejected.')
 import configparser,ctypes,hashlib,json,subprocess
 from ctypes import wintypes
 from unittest.mock import patch
 import psycopg
 from psycopg import sql
 from psycopg.rows import dict_row
 from backend.fingerprint_preflight import PreflightError

 REPO=Path(__file__).resolve().parents[1]
 base=Path(os.environ['APPDATA'])/'postgresql';service=base/'.pg_service.conf';ca=base/'neon-isrg-root-x1.pem'
 outdir=base/'retail-neon-admin-bootstrap';outfile=outdir/'bootstrap.json'
 role='retail_neon_admin_bootstrap'
 columns={'first_name','last_name','email','password_hash','role','is_active'}
 keys={'customers':'customer_id','products':'product_id','invoices':'invoice_id','invoice_items':'invoice_item_id','payments':'payment_id','payment_documents':'document_id','retail_import':'source_row_number','users':'user_id'}
 c=configparser.ConfigParser(interpolation=None);c.read(service);s=c['retail_neon_verify']
 diagnostics.check('PREFLIGHT_ENDPOINT_REJECTED', lambda: hashlib.sha256(s['host'].encode()).hexdigest()=='991f7dff6ee17f8e5723d1ec0fc088770fe41a32eb7f791b80bfbfb0f9f146f9')
 diagnostics.check('PREFLIGHT_TARGET_SETTINGS_REJECTED', lambda: s['dbname']=='neondb' and s['user']=='neondb_owner' and s['sslmode']=='verify-full' and str(s['port'])=='5432' and '-pooler' not in s['host'])
 diagnostics.check('PREFLIGHT_CA_REJECTED', lambda: Path(s['sslrootcert']).resolve()==ca.resolve() and hashlib.sha256(ca.read_bytes()).hexdigest()=='22b557a27055b33606b6559f37703928d3e4ad79f110b407d04986e1843543d1')
 diagnostics.check('PREFLIGHT_PROFILE_LOCATION_REJECTED', lambda: outdir.is_dir() and outfile.is_file() and not outdir.resolve().is_relative_to(REPO))
 protected=[service,ca,base/'pgpass.conf',base/'retail-api-runtime/runtime.json',REPO/'.env']
 protected_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
 git_before=subprocess.check_output(['git','diff','HEAD','--binary']);status_before=subprocess.check_output(['git','status','--porcelain'])
 expected={(g,p,False) for g,ps in [('PUBLIC',['CONNECT']),('neon_superuser',['CONNECT','CREATE','TEMPORARY']),('neondb_owner',['CONNECT','CREATE','TEMPORARY']),('retail_api_readonly',['CONNECT'])] for p in ps}

 def db_acl(db):
  return {tuple(x.values()) for x in db.execute('''SELECT CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS grantee,a.privilege_type,a.is_grantable
  FROM pg_database d,LATERAL aclexplode(COALESCE(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database()''').fetchall()}

 def roles(db):
  return db.execute('''SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit,rolvaliduntil,rolconfig FROM pg_roles ORDER BY oid''').fetchall()

 def memberships(db):
  return db.execute('SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY roleid,member,grantor').fetchall()

 def acl_state(db,exclude=-1):
  return db.execute('''SELECT 'relation' AS kind,t.oid,0 AS subid,a.grantee,a.grantor,a.privilege_type,a.is_grantable
  FROM pg_class t CROSS JOIN LATERAL aclexplode(COALESCE(t.relacl,acldefault(CASE WHEN t.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,t.relowner))) a
  WHERE t.relnamespace='public'::regnamespace AND t.relkind IN ('r','p','S','v','m','f') AND a.grantee<>%s
  UNION ALL SELECT 'column',t.attrelid,t.attnum,a.grantee,a.grantor,a.privilege_type,a.is_grantable FROM pg_attribute t
  JOIN pg_class r ON r.oid=t.attrelid CROSS JOIN LATERAL aclexplode(t.attacl) a WHERE r.relnamespace='public'::regnamespace AND a.grantee<>%s
  UNION ALL SELECT 'schema',t.oid,0,a.grantee,a.grantor,a.privilege_type,a.is_grantable FROM pg_namespace t
  CROSS JOIN LATERAL aclexplode(COALESCE(t.nspacl,acldefault('n',t.nspowner))) a WHERE t.nspname='public' AND a.grantee<>%s
  ORDER BY 1,2,3,4,5,6''',(exclude,exclude,exclude)).fetchall()

 def fingerprints(db, *, expected=None):
  from backend.fingerprint_preflight import run_preflight
  snapshot=db.execute('SELECT pg_export_snapshot() AS snapshot').fetchone()['snapshot']
  name='fingerprint-preflight' if expected is None else 'fingerprint-final'
  directory=OPDIR/name
  directory.mkdir()
  config={'connection':dict(host=s['host'],port=5432,dbname='neondb',user='neondb_owner',
   sslmode='verify-full',sslrootcert=str(ca),passfile=str(base/'pgpass.conf')),
   'snapshot':snapshot,'reference':str(REFERENCE),'expected':expected}
  return run_preflight(config,directory)

 def schema_state(db):
  return [
  db.execute("SELECT oid,relname,relkind,relowner,relfilenode,reltablespace,relpersistence,relrowsecurity,relforcerowsecurity,reloptions,relreplident FROM pg_class WHERE relnamespace='public'::regnamespace ORDER BY oid").fetchall(),
  db.execute("SELECT a.attrelid,a.attnum,a.attname,a.atttypid,a.atttypmod,a.attnotnull,a.attidentity,a.attgenerated,a.attcollation,a.attisdropped,pg_get_expr(d.adbin,d.adrelid) AS default_expression FROM pg_attribute a JOIN pg_class t ON t.oid=a.attrelid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE t.relnamespace='public'::regnamespace ORDER BY a.attrelid,a.attnum").fetchall(),
  db.execute("SELECT oid,conname,contype,conrelid,confrelid,convalidated,pg_get_constraintdef(oid) AS definition FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY oid").fetchall(),
  db.execute("SELECT indexrelid,pg_get_indexdef(indexrelid) AS definition FROM pg_index WHERE indrelid IN(SELECT oid FROM pg_class WHERE relnamespace='public'::regnamespace) ORDER BY indexrelid").fetchall(),
  db.execute("SELECT * FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename").fetchall(),
  db.execute("SELECT * FROM pg_default_acl ORDER BY oid").fetchall(),
  db.execute("SELECT n.oid,n.nspname,n.nspowner FROM pg_namespace n WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY oid").fetchall(),
  db.execute("SELECT t.oid,t.tgrelid,t.tgname,t.tgfoid,t.tgenabled,t.tgisinternal,pg_get_triggerdef(t.oid) AS definition FROM pg_trigger t JOIN pg_class r ON r.oid=t.tgrelid WHERE r.relnamespace='public'::regnamespace ORDER BY t.oid").fetchall(),
  db.execute("SELECT p.oid,p.proname,p.proowner,p.prolang,p.prosecdef,p.proconfig,p.prosrc,p.probin FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY p.oid").fetchall()
  ]

 def preflight(db):
  diagnostics.check('PREFLIGHT_TARGET_TLS_REJECTED', lambda: db.pgconn.ssl_in_use and db.info.host==s['host'] and db.info.port==5432)
  diagnostics.check('PREFLIGHT_DATABASE_IDENTITY_REJECTED', lambda: db.execute("SELECT current_database()='neondb' AND current_user='neondb_owner' AND session_user='neondb_owner' AS yes").fetchone()['yes'])
  diagnostics.check('PREFLIGHT_SERVER_VERSION_REJECTED', lambda: db.execute("SELECT current_setting('server_version_num')='180006' AS yes").fetchone()['yes'])
  diagnostics.check('PREFLIGHT_USERS_NOT_EMPTY', lambda: db.execute('SELECT count(*) AS n FROM public.users').fetchone()['n']==0)
  diagnostics.check('PREFLIGHT_BOOTSTRAP_ROLE_PRESENT', lambda: not db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS yes',(role,)).fetchone()['yes'])
  diagnostics.check('PREFLIGHT_LOGIN_ROLES_REJECTED', lambda: {x['rolname'] for x in db.execute('SELECT rolname FROM pg_roles WHERE rolcanlogin').fetchall()}=={'cloud_admin','neon_service','neondb_owner','retail_api_readonly'})
  diagnostics.check('PREFLIGHT_DATABASE_GRANTS_REJECTED', lambda: db_acl(db)==expected)
  diagnostics.check('PREFLIGHT_TABLE_INVENTORY_REJECTED', lambda: {x['relname'] for x in db.execute("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'").fetchall()}==set(keys))
  public_schema=db.execute('''SELECT n.nspname,a.privilege_type,a.is_grantable FROM pg_namespace n,
  LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND a.grantee=0''').fetchall()
  diagnostics.check('PREFLIGHT_PUBLIC_SCHEMA_REJECTED', lambda: public_schema==[dict(nspname='public',privilege_type='USAGE',is_grantable=False)])
  diagnostics.check('PREFLIGHT_PUBLIC_RELATION_GRANTS_REJECTED', lambda: not any(x['grantee']==0 and x['kind'] in ('relation','column') for x in acl_state(db)))

 def audit_new_role(db):
  r=db.execute('''SELECT oid,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit,rolconnlimit,rolvaliduntil
  FROM pg_roles WHERE rolname=%s''',(role,)).fetchone();oid=r['oid']
  assert r['rolcanlogin'] is False and r['rolconnlimit']==1 and r['rolvaliduntil'] is None
  assert not any(r[k] for k in ('rolsuper','rolcreatedb','rolcreaterole','rolreplication','rolbypassrls','rolinherit'))
  assert db.execute('SELECT count(*) AS n FROM pg_auth_members WHERE member=%s',(oid,)).fetchone()['n']==0
  assert db.execute("SELECT count(*) AS n FROM pg_roles WHERE oid<>%s AND (pg_has_role(%s,oid,'SET') OR pg_has_role(%s,oid,'USAGE'))",(oid,role,role)).fetchone()['n']==0
  assert db.execute("SELECT count(*) AS n FROM pg_shdepend WHERE refclassid='pg_authid'::regclass AND refobjid=%s AND deptype='o'",(oid,)).fetchone()['n']==0
  assert db.execute("SELECT has_database_privilege(%s,'neondb','CONNECT') AS yes",(role,)).fetchone()['yes']
  assert not db.execute("SELECT has_database_privilege(%s,'neondb','CREATE,TEMP') AS yes",(role,)).fetchone()['yes']
  assert db.execute("SELECT has_schema_privilege(%s,'public','USAGE') AS yes",(role,)).fetchone()['yes']
  assert db.execute("SELECT count(*) AS n FROM pg_namespace WHERE has_schema_privilege(%s,oid,'CREATE')",(role,)).fetchone()['n']==0
  assert db.execute("SELECT count(*) AS n FROM pg_class WHERE CASE WHEN relkind='S' THEN has_sequence_privilege(%s,oid,'SELECT,USAGE,UPDATE') ELSE false END",(role,)).fetchone()['n']==0
  assert db.execute("""SELECT count(*) AS n FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND has_function_privilege(%s,p.oid,'EXECUTE')""",(role,)).fetchone()['n']==0
  access=db.execute('''WITH objects AS MATERIALIZED(SELECT t.oid,n.nspname,t.relname FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND t.relkind IN ('r','p','v','m','f'))
  SELECT nspname,relname,has_table_privilege(%s,oid,'SELECT') AS table_select,
  has_any_column_privilege(%s,oid,'SELECT') AS column_select,
  has_table_privilege(%s,oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS table_write,
  has_any_column_privilege(%s,oid,'INSERT,UPDATE,REFERENCES') AS column_write FROM objects ORDER BY nspname,relname''',(role,role,role,role)).fetchall()
  user_rows=[x for x in access if x['nspname']=='public' and x['relname']=='users']
  assert len(user_rows)==1 and user_rows[0]['table_select'] and not user_rows[0]['table_write']
  assert not any(any(x[k] for k in ('table_select','column_select','table_write','column_write')) for x in access if x not in user_rows)
  cols=db.execute("""SELECT attname,has_column_privilege(%s,attrelid,attname,'INSERT') AS ins,
  has_column_privilege(%s,attrelid,attname,'UPDATE,REFERENCES') AS forbidden FROM pg_attribute WHERE attrelid='public.users'::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum""",(role,role)).fetchall()
  assert {x['attname'] for x in cols if x['ins']}==columns and not any(x['forbidden'] for x in cols)
  for catalog,col in [('pg_class','relacl'),('pg_attribute','attacl'),('pg_namespace','nspacl'),('pg_database','datacl'),('pg_proc','proacl')]:
   assert db.execute(sql.SQL('SELECT count(*) AS n FROM {} t CROSS JOIN LATERAL aclexplode(t.{}) a WHERE (a.grantee=0 OR a.grantee=%s) AND a.is_grantable').format(sql.Identifier(catalog),sql.Identifier(col)),(oid,)).fetchone()['n']==0
  assert db.execute("""SELECT count(*) AS n FROM pg_shdepend WHERE refclassid='pg_authid'::regclass AND refobjid=%s AND deptype='a'
  AND classid NOT IN ('pg_class'::regclass,'pg_namespace'::regclass,'pg_database'::regclass)""",(oid,)).fetchone()['n']==0
  return oid,cols


 import time
 import sys
 sys.path.insert(0, str(REPO))
 OPDIR=metadata_directory
 diagnostics.check('PREFLIGHT_METADATA_LOCATION_REJECTED', lambda: not OPDIR.is_relative_to(REPO))
 protected_hashes[str(outfile)]=hashlib.sha256(outfile.read_bytes()).hexdigest()
 source_files=[REPO/'backend'/name for name in ('bootstrap_neon_admin.py','bootstrap_diagnostics.py','bootstrap_admin.py','auth.py','database.py','config.py','schemas.py','permissions.py','fingerprint_preflight.py')]
 source_files += [REPO/'tools/neon_admin_coordinator.py',REPO/'tools/neon_admin_operator_console.py']
 source_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
 def write_state(name,value):
  p=OPDIR/name;tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(value));tmp.replace(p)
 def connect_owner():
  clean={k:v for k,v in os.environ.items() if not k.startswith('PG')}
  clean['PGSERVICEFILE']=str(service)
  diagnostics.connection_attempted=True
  diagnostics.stage=PREFLIGHT_STAGES['PREFLIGHT_CONNECT_FAILED']
  try:
   with patch.dict(os.environ,clean,clear=True):
    db=psycopg.connect(service='retail_neon_verify',host=s['host'],port=5432,dbname='neondb',user='neondb_owner',
     sslmode='verify-full',sslrootcert=str(ca),options='-c default_transaction_read_only=on -c statement_timeout=30000 -c lock_timeout=3000 -c transaction_timeout=930000 -c idle_in_transaction_session_timeout=930000',connect_timeout=10,row_factory=dict_row,autocommit=True)
  except Exception:
   diagnostics.code='PREFLIGHT_CONNECT_FAILED'
   raise CoordinatorPreflightError('PREFLIGHT_CONNECT_FAILED') from None
  diagnostics.connection_established=True
  try:
   diagnostics.check('PREFLIGHT_CONNECTION_TLS_REJECTED', lambda: db.pgconn.ssl_in_use and db.info.host==s['host'] and db.info.port==5432)
   diagnostics.check('PREFLIGHT_CONNECTION_IDENTITY_REJECTED', lambda: db.execute("SELECT current_database()='neondb' AND current_user='neondb_owner' AND session_user='neondb_owner' AS yes").fetchone()['yes'])
  except BaseException:
   try:
    db.close()
   except Exception:
    pass
   raise
  return db
 def audit_runtime(db):
  runtime=db.execute("SELECT rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit FROM pg_roles WHERE rolname='retail_api_readonly'").fetchone()
  diagnostics.check('PREFLIGHT_RUNTIME_ATTRIBUTES_REJECTED', lambda: runtime and runtime['rolcanlogin'] and not any(v for k,v in runtime.items() if k!='rolcanlogin'))
  access=db.execute("""WITH objects AS MATERIALIZED(SELECT oid,relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r')
  SELECT relname,has_table_privilege('retail_api_readonly',oid,'SELECT') AS sel,has_table_privilege('retail_api_readonly',oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS writes,
  has_any_column_privilege('retail_api_readonly',oid,'INSERT,UPDATE,REFERENCES') AS column_writes FROM objects""").fetchall()
  diagnostics.check('PREFLIGHT_RUNTIME_SELECT_REJECTED', lambda: {x['relname'] for x in access if x['sel']}=={'users','customers','products','invoices','invoice_items'} and not any(x['writes'] or x['column_writes'] for x in access))
  forbidden=db.execute("""SELECT has_database_privilege('retail_api_readonly','neondb','CREATE,TEMP') AS database_create,
  EXISTS(SELECT 1 FROM pg_namespace WHERE has_schema_privilege('retail_api_readonly',oid,'CREATE')) AS schema_create,
  EXISTS(SELECT 1 FROM pg_class WHERE CASE WHEN relkind='S' THEN has_sequence_privilege('retail_api_readonly',oid,'SELECT,USAGE,UPDATE') ELSE false END) AS sequences,
  EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>'retail_api_readonly' AND (pg_has_role('retail_api_readonly',oid,'SET') OR pg_has_role('retail_api_readonly',oid,'USAGE'))) AS role_access,
  EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname='retail_api_readonly')) AS memberships""").fetchone()
  diagnostics.check('PREFLIGHT_RUNTIME_FORBIDDEN_ACCESS', lambda: not any(forbidden.values()))
  print('Runtime SELECT-only privilege baseline verified.',flush=True)

 def baseline(db):
  assert source_hashes=={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
  assert db.execute('SELECT count(*) AS n FROM public.users').fetchone()['n']==0
  oid,cols=audit_new_role(db)
  assert db_acl(db)==expected|{(role,'CONNECT',False)}
  relations=db.execute("""SELECT pg_get_userbyid(member) AS member,pg_get_userbyid(roleid) AS granted_role,admin_option,inherit_option,set_option
  FROM pg_auth_members WHERE roleid=%s OR member=%s""",(oid,oid)).fetchall()
  assert relations==[dict(member='neondb_owner',granted_role=role,admin_option=True,inherit_option=False,set_option=False)]
  return oid
 def process_running(handle):
  return ctypes.windll.kernel32.WaitForSingleObject(handle,0)==258
 def retire():
  # Disable first in its own acknowledged transaction. All statements target only this role.
  db=connect_owner()
  try:
   if not db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS present',(role,)).fetchone()['present']:
    return
   db.execute('BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE')
   db.execute(sql.SQL('ALTER ROLE {} NOLOGIN PASSWORD NULL').format(sql.Identifier(role)))
   db.commit()
   remaining=db.execute("SELECT pid FROM pg_stat_activity WHERE datname='neondb' AND usename=%s AND pid<>pg_backend_pid()",(role,)).fetchall()
   for row in remaining:
    assert db.execute('SELECT pg_terminate_backend(%s) AS stopped',(row['pid'],)).fetchone()['stopped']
   for _ in range(20):
    n=db.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname='neondb' AND usename=%s",(role,)).fetchone()['n']
    if n==0:break
    time.sleep(.25)
   assert n==0
   db.execute('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE')
   oid=db.execute('SELECT oid FROM pg_roles WHERE rolname=%s',(role,)).fetchone()['oid']
   assert db.execute("SELECT count(*) AS n FROM pg_shdepend WHERE refclassid='pg_authid'::regclass AND refobjid=%s AND deptype='o'",(oid,)).fetchone()['n']==0
   db.execute(sql.SQL('REVOKE INSERT(first_name,last_name,email,password_hash,role,is_active) ON public.users FROM {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('REVOKE SELECT ON public.users FROM {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('REVOKE USAGE ON SCHEMA public FROM {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('REVOKE CONNECT ON DATABASE neondb FROM {}').format(sql.Identifier(role)))
   assert db.execute("SELECT count(*) AS n FROM pg_shdepend WHERE refclassid='pg_authid'::regclass AND refobjid=%s AND deptype='a'",(oid,)).fetchone()['n']==0
   db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
   db.commit()
   assert not db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS present',(role,)).fetchone()['present']
  finally:db.close()

 phase='read-only preflight';retirement_required=False;handle=None;tool_code=None
 full_preflight_completed=False
 before_data=None  # Published only after the complete initial fingerprint baseline.
 summary={'retirement_succeeded':False,'account_commit_acknowledged':False,
          'final_verification_attempted':False,'final_verification_succeeded':False,
          'workflow_succeeded':False}
 try:
  from backend import bootstrap_neon_admin as tool
  from backend.bootstrap_diagnostics import validate_record
  profile=tool.load_profile()
  diagnostics.check('PREFLIGHT_PROFILE_IDENTITY_REJECTED', lambda: profile['host']==s['host'] and profile['user']==role)
  db=connect_owner()
  try:
   db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
   preflight(db)
   audit_runtime(db)
   initial_roles=roles(db);initial_members=memberships(db);initial_acls=acl_state(db)
   before_roles=initial_roles;before_members=initial_members;before_acls=initial_acls;boot_oid=None
   before_schema=schema_state(db);before_data=fingerprints(db)
   full_preflight_completed=True
   db.rollback()
   print('Absent role, empty users, exact target/TLS, protected artifact and original grants verified.',flush=True)
   phase='single approved role recreation'
   if not full_preflight_completed:raise RuntimeError('Required preflight incomplete')
   db.execute('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE')
   db.execute("SET LOCAL transaction_timeout='60s'")
   preflight(db)
   assert roles(db)==initial_roles and memberships(db)==initial_members and acl_state(db)==initial_acls and schema_state(db)==before_schema
   retirement_required=True
   db.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1 PASSWORD {}').format(sql.Identifier(role),sql.Literal(profile['password'])))
   db.execute(sql.SQL('GRANT CONNECT ON DATABASE neondb TO {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('GRANT SELECT ON public.users TO {}').format(sql.Identifier(role)))
   db.execute(sql.SQL('GRANT INSERT(first_name,last_name,email,password_hash,role,is_active) ON public.users TO {}').format(sql.Identifier(role)))
   boot_oid=baseline(db)
   before_roles=roles(db);before_members=memberships(db);before_acls=acl_state(db,boot_oid)
   added=[m for m in before_members if m not in initial_members]
   assert len(added)==1 and added[0]['roleid']==boot_oid and added[0]['member']==next(r['oid'] for r in initial_roles if r['rolname']=='neondb_owner')
   assert added[0]['admin_option'] and not added[0]['inherit_option'] and not added[0]['set_option']
   assert [m for m in before_members if m not in added]==initial_members
   assert [r for r in before_roles if r['rolname']!=role]==initial_roles and before_acls==initial_acls and schema_state(db)==before_schema
   db.commit()
   print('Recreated restricted NOLOGIN role using the unchanged protected credential; exact grants and creator membership verified.',flush=True)
  finally:db.close()
  del profile
  print('Full read-only baseline, protected artifact and all eight fingerprints verified. Role remains NOLOGIN.',flush=True)
  phase='opening secure operator terminal'
  launch_env=dict(os.environ,RETAIL_PYTHON=str(REPO/'.venv/Scripts/python.exe'),RETAIL_OPERATOR_CHILD=str(REPO/'tools/neon_admin_operator_console.py'))
  launch_env['RETAIL_OPERATOR_METADATA']=str(OPDIR)
  launch_env['RETAIL_OPERATOR_COMMAND']="$Host.UI.RawUI.WindowTitle='Retail Neon administrator - diagnostic attempt'; & $env:RETAIL_PYTHON -B $env:RETAIL_OPERATOR_CHILD"
  launcher="$p=Start-Process -FilePath powershell.exe -ArgumentList @('-NoProfile','-Command',$env:RETAIL_OPERATOR_COMMAND) -WindowStyle Normal -PassThru; $p.Id"
  launched=subprocess.run(['powershell','-NoProfile','-Command',launcher],env=launch_env,capture_output=True,text=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
  assert launched.returncode==0
  pid=int(launched.stdout.strip())
  openprocess=ctypes.windll.kernel32.OpenProcess;openprocess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];openprocess.restype=wintypes.HANDLE
  handle=openprocess(0x00100000,False,pid);assert handle
  write_state('coordinator_status.json',{'phase':'awaiting_terminal_readiness','role_login_enabled':False,'console_pid':pid})
  print('Visible operator terminal opened. Waiting for your Enter key there; LOGIN remains disabled.',flush=True)
  phase='awaiting terminal readiness'
  deadline=time.monotonic()+300
  while not (OPDIR/'ready.json').exists():
   if not process_running(handle) or (OPDIR/'tool_result.json').exists():
    retirement_required=True
    raise RuntimeError('Operator console closed before activation')
   if time.monotonic()>deadline:
    retirement_required=True
    raise RuntimeError('Operator readiness timed out')
   time.sleep(.5)
  phase='activation preflight'
  if not full_preflight_completed:raise RuntimeError('Required preflight incomplete')
  db=connect_owner()
  try:
   db.execute('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE')
   assert baseline(db)==boot_oid
   assert roles(db)==before_roles and memberships(db)==before_members and acl_state(db,boot_oid)==before_acls and schema_state(db)==before_schema
   expires=db.execute("SELECT clock_timestamp()+interval '10 minutes' AS expires").fetchone()['expires']
   retirement_required=True
   db.execute(sql.SQL('ALTER ROLE {} LOGIN VALID UNTIL {} CONNECTION LIMIT 1').format(sql.Identifier(role),sql.Literal(expires.isoformat())))
   db.commit()
  finally:db.close()
  write_state('activated.json',{'activated':True})
  write_state('coordinator_status.json',{'phase':'interactive_reviewed_tool','role_login_enabled':True})
  print('Short-lived LOGIN activated. Reviewed --execute tool now requires your real terminal input and named confirmation.',flush=True)
  phase='waiting for reviewed tool'
  deadline=time.monotonic()+600
  while not (OPDIR/'tool_result.json').exists():
   if not process_running(handle):raise RuntimeError('Operator console closed')
   if time.monotonic()>deadline:
    subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True)
    raise RuntimeError('Approved activation window ended')
   time.sleep(.5)
  tool_result=json.loads((OPDIR/'tool_result.json').read_text());tool_code=tool_result['code']
  summary['tool_exit_code']=tool_code
  if 'diagnostic' in tool_result:
   summary['bootstrap_diagnostic']=validate_record(tool_result['diagnostic'])
  else:
   summary['bootstrap_diagnostic_missing']=True
  print('Reviewed provisioning tool exited; beginning immediate retirement.',flush=True)
 except (Exception,KeyboardInterrupt) as exc:
  summary['stopped_phase']=phase;summary['failure_class']=type(exc).__name__
  if isinstance(exc,PreflightError):summary['coordinator_failure_code']=str(exc)
  print('Stopped safely at phase:',phase,'; class:',type(exc).__name__,flush=True)
 finally:
  if retirement_required:
   try:
    retire();summary['retirement_succeeded']=True
    print('Bootstrap LOGIN disabled, own sessions closed, grants revoked and role dropped.',flush=True)
   except (Exception,KeyboardInterrupt) as exc:
    summary['retirement_failure_class']=type(exc).__name__
    print('STOP: bootstrap retirement failed; remaining access needs immediate review. No HTTP testing will occur.',flush=True)
  if full_preflight_completed:
   summary['final_verification_attempted']=True
   try:
    assert before_data is not None
    db=connect_owner()
    try:
     db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
     aggregate=db.execute("""SELECT count(*) AS users_count,count(*) FILTER(WHERE role='super_admin' AND is_active AND password_hash LIKE '$argon2id$%') AS expected_accounts FROM public.users""").fetchone()
     summary.update(aggregate)
     acknowledged=tool_code==0 or summary.get('bootstrap_diagnostic',{}).get('commit_acknowledged') is True
     summary['account_commit_acknowledged']=acknowledged and aggregate['users_count']==1 and aggregate['expected_accounts']==1
     summary['read_only_reconciliation_required']=not summary['account_commit_acknowledged'] and aggregate['users_count']!=0
     current_data=fingerprints(db,expected=before_data);current_schema=schema_state(db)
     summary['business_data_preserved']=all(current_data[t]==before_data[t] for t in keys if t!='users')
     summary['schema_indexes_preserved']=all(current_schema[i]==before_schema[i] for i in range(len(before_schema)) if i!=4)
     summary['business_sequences_preserved']=[x for x in current_schema[4] if x['sequencename']!='users_user_id_seq']==[x for x in before_schema[4] if x['sequencename']!='users_user_id_seq']
     summary['bootstrap_role_exists']=db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS present',(role,)).fetchone()['present']
     if summary['retirement_succeeded']:
      summary['existing_role_attributes_preserved']=roles(db)==[x for x in before_roles if x['rolname']!=role]
      summary['existing_memberships_preserved']=memberships(db)==[x for x in before_members if x['member']!=boot_oid and x['roleid']!=boot_oid]
      summary['existing_object_grants_preserved']=acl_state(db)==before_acls
      summary['database_grants_preserved']=db_acl(db)==expected
     runtime=db.execute("""SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit FROM pg_roles WHERE rolname='retail_api_readonly'""").fetchone()
     summary['runtime_attributes_restricted']=runtime is not None and not any(runtime.values())
     read_access=db.execute("""WITH t AS MATERIALIZED(SELECT oid,relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r')
     SELECT relname,has_table_privilege('retail_api_readonly',oid,'SELECT') AS sel,
     has_table_privilege('retail_api_readonly',oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS writes,
     has_any_column_privilege('retail_api_readonly',oid,'INSERT,UPDATE,REFERENCES') AS column_writes FROM t""").fetchall()
     summary['runtime_exact_select_only']= {x['relname'] for x in read_access if x['sel']}=={'users','customers','products','invoices','invoice_items'} and not any(x['writes'] or x['column_writes'] for x in read_access)
     audit_runtime(db)
     db.rollback()
     required=('business_data_preserved','schema_indexes_preserved','business_sequences_preserved',
               'existing_role_attributes_preserved','existing_memberships_preserved',
               'existing_object_grants_preserved','database_grants_preserved',
               'runtime_attributes_restricted','runtime_exact_select_only')
     assert all(summary.get(name) is True for name in required)
     assert summary['bootstrap_role_exists'] is False
     summary['final_verification_succeeded']=True
    finally:db.close()
   except (Exception,KeyboardInterrupt) as exc:
    summary['final_verification_succeeded']=False
    summary['verification_failure_class']=type(exc).__name__
    print('STOP: final verification requires review; no further actions will run.',flush=True)
  summary.update(diagnostics.record())
  summary['protected_files_unchanged']=protected_hashes=={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}|{str(outfile):hashlib.sha256(outfile.read_bytes()).hexdigest()}
  summary['application_source_unchanged']=source_hashes=={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files}
  summary['git_diff_status_unchanged']=git_before==subprocess.check_output(['git','diff','HEAD','--binary']) and status_before==subprocess.check_output(['git','status','--porcelain'])
  summary['workflow_succeeded']=(summary['final_verification_succeeded']
   and summary['retirement_succeeded'] and summary['account_commit_acknowledged']
   and summary['protected_files_unchanged'] and summary['application_source_unchanged']
   and summary['git_diff_status_unchanged'] and 'stopped_phase' not in summary)
  write_state('finished.json',summary)
  write_state('coordinator_status.json',{'phase':'finished','role_login_enabled':False if summary['retirement_succeeded'] else 'not confirmed'})
  print('FINAL SAFE SUMMARY:',json.dumps(summary),flush=True)
  print('FastAPI and HTTP endpoint tests were not started.',flush=True)
  if handle:
   close=ctypes.windll.kernel32.CloseHandle;close.argtypes=[wintypes.HANDLE];close(handle)
 return 0 if summary['workflow_succeeded'] else 1


if __name__ == '__main__':
 try:
  raise SystemExit(main())
 except CoordinatorPreflightError as error:
  # Only setup checks outside the managed workflow reach this boundary.
  import json
  print('COORDINATOR_PREFLIGHT_DIAGNOSTIC '+json.dumps(dict(
   coordinator_preflight_code=error.code,coordinator_preflight_stage=error.stage,
   coordinator_connection_attempted=False,coordinator_connection_established=False)))
  raise SystemExit(1)
