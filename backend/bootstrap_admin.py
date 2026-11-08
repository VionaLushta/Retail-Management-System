"""Operator-only bootstrap; no role creation, defaults, links or schema changes.

Preparation is safe to import. Real execution requires separate approval and
`--execute`, an interactive terminal and a pre-provisioned restricted DB role.
"""
import argparse
from getpass import getpass, GetPassWarning
import os
import re
import sys
import warnings

import psycopg
from psycopg.rows import dict_row

from .auth import hash_password, verify_password

BOOTSTRAP_ROLE = 'retail_admin_bootstrap'
DATABASE = 'retail_management_db'
INSERT_COLUMNS = frozenset(('first_name','last_name','email','password_hash','role','is_active'))


class BootstrapError(RuntimeError):
    """Only static safe error messages; never include operator inputs."""


def require(condition, message):
    if not condition:
        raise BootstrapError(message)


def validate_inputs(first_name, last_name, email, password, confirmation):
    for name in (first_name,last_name):
        require(isinstance(name,str) and name==name.strip() and 1<=len(name)<=100
                and not any(ord(c)<32 or ord(c)==127 for c in name), 'Name fields must contain 1-100 characters without surrounding whitespace or control characters.')
    require(isinstance(email,str) and len(email)<=255 and email==email.strip(), 'Invalid email format.')
    require(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+",email) is not None, 'Invalid email format.')
    local,domain=email.split('@')
    require(len(local)<=64 and not local.startswith('.') and not local.endswith('.') and '..' not in local
            and all(len(label)<=63 for label in domain.split('.')), 'Invalid email format.')
    require(isinstance(password,str) and 12<=len(password)<=128
            and not any(ord(c)<32 or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF for c in password),
            'Password must contain 12-128 characters without control characters.')
    require(len(password.encode('utf-8'))<=512, 'Password exceeds the supported UTF-8 limit.')
    require(password==confirmation, 'Password confirmation does not match.')


def audit_bootstrap(connection):
    c=connection
    identity=c.execute('SELECT current_database() AS db,current_user AS role,session_user AS login').fetchone()
    require(identity==dict(db=DATABASE,role=BOOTSTRAP_ROLE,login=BOOTSTRAP_ROLE), 'Use a direct restricted bootstrap login on the approved database.')
    flags=c.execute('''SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit
        FROM pg_roles WHERE rolname=current_user''').fetchone()
    require(flags is not None and not any(flags.values()), 'Elevated or inheriting bootstrap credentials are forbidden.')
    require(c.execute("SELECT count(*) AS n FROM pg_roles WHERE rolname<>current_user AND pg_has_role(current_user,oid,'SET')").fetchone()['n']==0, 'Role switching is forbidden.')
    require(c.execute('SELECT count(*) AS n FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=current_user)').fetchone()['n']==0, 'Bootstrap memberships are forbidden.')
    require(not c.execute("SELECT has_schema_privilege(current_user,'public','CREATE') OR has_database_privilege(current_user,current_database(),'CREATE,TEMP') AS bad").fetchone()['bad'], 'Bootstrap must not create objects.')
    require(c.execute('''SELECT (SELECT count(*) FROM pg_class WHERE relowner=r.oid)+
        (SELECT count(*) FROM pg_namespace WHERE nspowner=r.oid)+
        (SELECT count(*) FROM pg_database WHERE datdba=r.oid) AS n
        FROM pg_roles r WHERE rolname=current_user''').fetchone()['n']==0, 'Bootstrap must not own objects.')
    require(c.execute("SELECT has_table_privilege(current_user,'public.users','SELECT') AS ok").fetchone()['ok'], 'Bootstrap SELECT on users is required.')
    require(not c.execute("SELECT has_table_privilege(current_user,'public.users','INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') OR has_any_column_privilege(current_user,'public.users','UPDATE,REFERENCES') AS bad").fetchone()['bad'], 'Only column-scoped INSERT is permitted.')
    columns=c.execute('''SELECT a.attname,has_column_privilege(current_user,a.attrelid,a.attname,'INSERT') AS allowed
        FROM pg_attribute a WHERE a.attrelid='public.users'::regclass AND a.attnum>0 AND NOT a.attisdropped''').fetchall()
    require({r['attname'] for r in columns if r['allowed']}==INSERT_COLUMNS, 'Bootstrap INSERT columns do not match the approved set.')
    require(not c.execute('''SELECT EXISTS(SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relkind='r' AND t.relname<>'users'
        AND (has_any_column_privilege(current_user,t.oid,'SELECT,INSERT,UPDATE,REFERENCES')
        OR has_table_privilege(current_user,t.oid,'DELETE,TRUNCATE,TRIGGER,MAINTAIN'))) AS bad''').fetchone()['bad'], 'Bootstrap has unrelated table privileges.')
    require(not c.execute('''SELECT EXISTS(SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relkind='S' AND has_sequence_privilege(current_user,t.oid,'SELECT,USAGE,UPDATE')) AS bad''').fetchone()['bad'], 'Sequence grants are not approved for identity bootstrap.')
    require(not c.execute('''SELECT EXISTS(SELECT 1 FROM pg_class t CROSS JOIN LATERAL aclexplode(t.relacl) a
        WHERE a.grantee=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND a.is_grantable)
        OR EXISTS(SELECT 1 FROM pg_attribute x CROSS JOIN LATERAL aclexplode(x.attacl) a
        WHERE a.grantee=(SELECT oid FROM pg_roles WHERE rolname=current_user) AND a.is_grantable) AS bad''').fetchone()['bad'], 'Grant options are forbidden.')
    identity_column=c.execute("SELECT is_identity,identity_generation FROM information_schema.columns WHERE table_schema='public' AND table_name='users' AND column_name='user_id'").fetchone()
    require(identity_column==dict(is_identity='YES',identity_generation='ALWAYS'), 'Expected existing GENERATED ALWAYS identity.')


def create_first_admin(kwargs,first_name,last_name,email,password,confirmation,*,execute=False):
    require(execute is True, 'Explicit execution approval is required; no database operation performed.')
    require(kwargs.get('user')==BOOTSTRAP_ROLE and kwargs.get('dbname')==DATABASE,
            'Only dedicated bootstrap credentials are allowed; runtime/admin credentials are forbidden.')
    require(set(kwargs)<= {'host','port','dbname','user','password','sslmode','connect_timeout'}, 'Unsupported connection options.')
    validate_inputs(first_name,last_name,email,password,confirmation)
    # Separate write connection; never reuse the API READ ONLY dependency.
    with psycopg.connect(**kwargs,row_factory=dict_row,options='-c default_transaction_read_only=off') as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE, READ WRITE')
        c.execute("SET LOCAL statement_timeout='10s'")
        audit_bootstrap(c)
        require(c.execute('SELECT count(*) AS n FROM public.users').fetchone()['n']==0,
                'Bootstrap refused: users is not empty. No retry or overwrite is allowed.')
        encoded=hash_password(password)
        require(encoded.startswith('$argon2id$') and len(encoded)<=255, 'Unsupported password hash.')
        row=c.execute('''INSERT INTO public.users(first_name,last_name,email,password_hash,role,is_active)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING user_id''',
            (first_name,last_name,email,encoded,'super_admin',True)).fetchone()
        stored=c.execute('SELECT user_id,first_name,last_name,email,password_hash,role,is_active FROM public.users').fetchall()
        require(len(stored)==1 and stored[0]['user_id']==row['user_id'] and stored[0]['role']=='super_admin'
                and stored[0]['is_active'] is True and stored[0]['first_name']==first_name
                and stored[0]['last_name']==last_name and stored[0]['email']==email
                and stored[0]['password_hash']==encoded and verify_password(stored[0]['password_hash'],password),
                'Post-insert verification failed; transaction will roll back.')
    return row['user_id']


def main():
    require(sys.argv[1:] in ([],['--execute'],['--help'],['-h']),
            'Unsupported CLI arguments; never put credentials on the command line.')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true',help='Use only after separate approval for real bootstrap.')
    args=parser.parse_args()
    require(args.execute, 'Preparation only. Real execution requires separate approval and --execute.')
    require(sys.stdin.isatty(), 'Use an interactive local terminal.')
    warnings.simplefilter('error',GetPassWarning)
    first=input('Administrator first name: ')
    last=input('Administrator last name: ')
    email=input('Administrator email: ')
    password=getpass('New application password (hidden, 12-128 characters): ')
    confirmation=getpass('Confirm application password (hidden): ')
    validate_inputs(first,last,email,password,confirmation)
    db_password=getpass('Dedicated PostgreSQL bootstrap role password (hidden): ')
    require(db_password and db_password!=password, 'Use separate database and application credentials.')
    kwargs=dict(host=os.getenv('BOOTSTRAP_PGHOST',os.getenv('PGHOST','127.0.0.1')),
                port=os.getenv('BOOTSTRAP_PGPORT',os.getenv('PGPORT','5432')),
                dbname=DATABASE,user=BOOTSTRAP_ROLE,password=db_password,connect_timeout=5)
    if os.getenv('PGSSLMODE'):kwargs['sslmode']=os.environ['PGSSLMODE']
    require(input('Type CREATE FIRST SUPER_ADMIN to confirm approved execution: ')=='CREATE FIRST SUPER_ADMIN', 'Execution not confirmed.')
    uid=create_first_admin(kwargs,first,last,email,password,confirmation,execute=True)
    print('First administrator created and verified. User ID:',uid)
    print('Close this tool and follow the approved bootstrap privilege revocation procedure.')


if __name__=='__main__':
    try:
        main()
    except BootstrapError as exc:
        print('Bootstrap stopped:',str(exc))
        raise SystemExit(1)
    except (Exception,KeyboardInterrupt):
        print('Bootstrap stopped safely; no credentials displayed. Review transaction state before any retry.')
        raise SystemExit(1)
