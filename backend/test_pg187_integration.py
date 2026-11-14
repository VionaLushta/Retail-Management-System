"""Disposable 18.7 integration cases. SKIPPED unless the dedicated runner opts in.

No production bootstrap/coordinator main or application configuration is imported.
Only synthetic lab rows are written. The harness does not start/stop clusters.
"""
import ast
import hashlib
import json
from pathlib import Path
import threading
import unittest

from psycopg import sql
from tools.pg187_lab import ROOT, connect_lab, require, verify_fresh_cluster


def reviewed_catalog_functions():
    """Load ONLY read-only functions; never execute module imports or launchers."""
    tree = ast.parse((ROOT/'tools/neon_admin_coordinator.py').read_text())
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    names = {'schema_state', 'acl_state', 'db_acl', 'roles', 'memberships'}
    functions = [n for n in main.body if isinstance(n, ast.FunctionDef) and n.name in names]
    require({n.name for n in functions} == names)
    namespace = {}
    exec(compile(ast.Module(body=functions, type_ignores=[]), '<reviewed-readonly-catalogs>', 'exec'), namespace)
    return {name: namespace[name] for name in names}


def schema_statements():
    """Reviewed schema only; omit psql wrappers and dump SET/session overrides."""
    text = '\n'.join(line for line in (ROOT/'database/schema.sql').read_text().splitlines()
                     if not line.startswith(('\\', '--')))
    statements = []
    for statement in text.split(';'):
        statement = statement.strip()
        if not statement or statement.startswith(('SET ', 'SELECT pg_catalog.set_config(')):
            continue
        require(statement.startswith(('CREATE TABLE public.', 'ALTER TABLE public.',
                'ALTER TABLE ONLY public.', 'CREATE INDEX ', 'CREATE UNIQUE INDEX ')))
        statements.append(statement)
    require(bool(statements))
    return statements


class PG187IntegrationTests(unittest.TestCase):
    lab = None  # Never populated by environment variables or ordinary discovery.

    @classmethod
    def setUpClass(cls):
        if cls.lab is None:
            raise unittest.SkipTest('Approved disposable PostgreSQL 18.7 environment required.')
        cls.config, cls.password = cls.lab
        cls.db = cls.enterClassContext(connect_lab(cls.config, cls.password))
        verify_fresh_cluster(cls.db, cls.config)
        cls.catalogs = reviewed_catalog_functions()
        cls.addClassCleanup(cls.cleanup)
        with cls.db.transaction():
            cls.db.execute('SET TRANSACTION READ WRITE')
            for statement in schema_statements():
                cls.db.execute(statement)
            for role in (cls.config.runtime, cls.config.bootstrap):
                cls.db.execute(sql.SQL('CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB '
                    'NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS').format(sql.Identifier(role)))
            cls.db.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            cls.db.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(cls.config.database)))
            for role in (cls.config.runtime, cls.config.bootstrap):
                cls.db.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(
                    sql.Identifier(cls.config.database), sql.Identifier(role)))
                cls.db.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(sql.Identifier(role)))
            cls.db.execute(sql.SQL('GRANT SELECT ON public.users,public.customers,public.products,'
                'public.invoices,public.invoice_items TO {}').format(sql.Identifier(cls.config.runtime)))
            cls.db.execute(sql.SQL('GRANT SELECT ON public.users TO {}').format(sql.Identifier(cls.config.bootstrap)))
            cls.db.execute(sql.SQL('GRANT INSERT(first_name,last_name,email,password_hash,role,is_active) '
                'ON public.users TO {}').format(sql.Identifier(cls.config.bootstrap)))
            cls.db.execute("INSERT INTO public.customers(source_customer_id,first_name,last_name,created_at) VALUES ('SYNTHETIC','Synthetic','Fixture','2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.products(stock_code,description,unit_price,created_at) VALUES ('SYNTHETIC','Unicode fixture: ' || chr(233),12.34,'2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.invoices(invoice_no,customer_id,invoice_date,created_at) VALUES ('SYNTHETIC',1,'2020-01-01 12:34:56','2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.invoice_items(invoice_id,product_id,quantity,unit_price,created_at) VALUES (1,1,2,12.34,'2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.payments(invoice_id,amount,paid_at,created_at) VALUES (1,24.68,'2020-01-01T00:00:00Z','2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.payment_documents(payment_id,file_name,file_path,uploaded_at) VALUES (1,'synthetic.txt','synthetic-only','2020-01-01T00:00:00Z')")
            cls.db.execute("INSERT INTO public.retail_import(invoice_no,description) VALUES ('SYNTHETIC','null/numeric fixture')")

    @classmethod
    def cleanup(cls):
        # Only known objects in the verified disposable cluster. No CASCADE/DROP OWNED.
        cls.db.rollback()
        with cls.db.transaction():
            cls.db.execute('SET TRANSACTION READ WRITE')
            for table in ('invoice_items','payment_documents','payments','invoices','customers','products','retail_import','users'):
                cls.db.execute(sql.SQL('DROP TABLE IF EXISTS public.{}').format(sql.Identifier(table)))
            for role in (cls.config.bootstrap, cls.config.runtime):
                if cls.db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS yes', (role,)).fetchone()['yes']:
                    cls.db.execute(sql.SQL('REVOKE USAGE ON SCHEMA public FROM {}').format(sql.Identifier(role)))
                    cls.db.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM {}').format(sql.Identifier(cls.config.database), sql.Identifier(role)))
                    cls.db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        require(cls.db.execute('SELECT count(*) AS n FROM pg_roles WHERE rolname=ANY(%s)',
            ([cls.config.bootstrap, cls.config.runtime],)).fetchone()['n'] == 0)
        require(cls.db.execute('SELECT count(*) AS n FROM pg_stat_activity WHERE usename=ANY(%s)',
            ([cls.config.bootstrap, cls.config.runtime],)).fetchone()['n'] == 0)

    def test_catalog_and_users_schema_queries(self):
        for name, function in self.catalogs.items():
            result = function(self.db)
            self.assertIsNotNone(result)
            if name == 'schema_state': self.assertEqual(len(result), 9)
        tree = ast.parse((ROOT/'backend/bootstrap_neon_admin.py').read_text())
        audit = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'audit_schema')
        namespace = {'require': lambda condition, message: require(condition)}
        exec(compile(ast.Module(body=[audit], type_ignores=[]), '<reviewed-schema-audit>', 'exec'), namespace)
        namespace['audit_schema'](self.db)

    def test_exact_lab_role_privileges_and_negative_writes(self):
        import psycopg
        runtime, bootstrap = self.config.runtime, self.config.bootstrap
        for role in (runtime, bootstrap):
            flags = self.db.execute('SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls,rolinherit,rolcanlogin FROM pg_roles WHERE rolname=%s', (role,)).fetchone()
            self.assertFalse(any(flags.values()))
            self.assertEqual(self.db.execute('SELECT count(*) AS n FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=%s)', (role,)).fetchone()['n'], 0)
            self.assertFalse(self.db.execute("SELECT has_sequence_privilege(%s,'public.users_user_id_seq','SELECT,USAGE,UPDATE') AS yes", (role,)).fetchone()['yes'])
            forbidden = self.db.execute("""SELECT
                has_database_privilege(%s,current_database(),'CREATE,TEMP') AS db_create,
                has_schema_privilege(%s,'public','CREATE') AS schema_create,
                EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>%s AND
                    (pg_has_role(%s,oid,'SET') OR pg_has_role(%s,oid,'USAGE'))) AS role_access""",
                (role,role,role,role,role)).fetchone()
            self.assertFalse(any(forbidden.values()))
        for table in ('users','customers','products','invoices','invoice_items','payments','payment_documents','retail_import'):
            access = self.db.execute("SELECT has_table_privilege(%s,%s,'SELECT') AS sel,has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN') AS writes", (runtime,'public.'+table,runtime,'public.'+table)).fetchone()
            self.assertEqual(access['sel'], table in {'users','customers','products','invoices','invoice_items'})
            self.assertFalse(access['writes'])
        columns = self.db.execute("""SELECT attname,
            has_column_privilege(%s,attrelid,attname,'INSERT') AS ins,
            has_column_privilege(%s,attrelid,attname,'UPDATE,REFERENCES') AS forbidden
            FROM pg_attribute WHERE attrelid='public.users'::regclass
            AND attnum>0 AND NOT attisdropped""", (bootstrap,bootstrap)).fetchall()
        self.assertEqual({r['attname'] for r in columns if r['ins']},
                         {'first_name','last_name','email','password_hash','role','is_active'})
        self.assertFalse(any(r['forbidden'] for r in columns))
        for role, query in ((runtime,"INSERT INTO public.users(first_name) SELECT NULL WHERE FALSE"),
                            (bootstrap,"UPDATE public.users SET role=role WHERE FALSE"),
                            (bootstrap,"DELETE FROM public.users WHERE FALSE")):
            with self.db.transaction():
                self.db.execute('SET TRANSACTION READ WRITE')
                self.db.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(role)))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with self.db.transaction(): self.db.execute(query)

    def test_identity_insert_and_rollback_without_sequence_grant(self):
        self.db.execute('BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE')
        try:
            self.db.execute(sql.SQL('SET LOCAL ROLE {}').format(sql.Identifier(self.config.bootstrap)))
            identity = self.db.execute("INSERT INTO public.users(first_name,last_name,email,password_hash,role,is_active) VALUES ('Synthetic','Fixture','fixture@example.test','SYNTHETIC_NOT_A_LOGIN_HASH','customer',false) RETURNING user_id").fetchone()['user_id']
            self.assertGreater(identity, 0)
        finally:
            self.db.rollback()
        self.assertEqual(self.db.execute('SELECT count(*) AS n FROM public.users').fetchone()['n'], 0)

    def test_exported_snapshot_and_concurrent_commit(self):
        self.db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        try:
            snapshot = self.db.execute('SELECT pg_export_snapshot() AS snapshot').fetchone()['snapshot']
            before = self.db.execute('SELECT count(*) AS n FROM public.products').fetchone()['n']
            with connect_lab(self.config, self.password) as reader:
                reader.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
                reader.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(snapshot)))
                with connect_lab(self.config, self.password) as writer:
                    with writer.transaction():
                        writer.execute('SET TRANSACTION READ WRITE')
                        writer.execute("INSERT INTO public.products(stock_code) VALUES ('SYNTHETIC_SNAPSHOT')")
                self.assertEqual(reader.execute('SELECT count(*) AS n FROM public.products').fetchone()['n'], before)
                reader.rollback()
        finally:
            self.db.rollback()
            with self.db.transaction():
                self.db.execute('SET TRANSACTION READ WRITE')
                self.db.execute("DELETE FROM public.products WHERE stock_code='SYNTHETIC_SNAPSHOT'")

    def test_fingerprint_algorithms_and_mutation_rejection(self):
        from backend.fingerprint_preflight import TABLES, scan, PreflightError
        original = {'counts': {}, 'fingerprints': {}}
        self.db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        try:
            for table in TABLES:
                rows = self.db.execute(sql.SQL('SELECT * FROM public.{} ORDER BY 1').format(sql.Identifier(table))).fetchall()
                digest = hashlib.sha256()
                for row in rows:
                    digest.update((json.dumps(row, default=str, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n').encode())
                original['counts'][table] = len(rows)
                original['fingerprints'][table] = digest.hexdigest()
            baseline = scan(self.db, original, lambda *args: None, threading.Event())
            self.assertEqual(set(baseline), set(TABLES))
            self.assertTrue(scan(self.db, None, lambda *args: None, threading.Event(), expected=baseline) == baseline)
            changed = {t: dict(row) for t,row in baseline.items()}
            changed['products']['digest'] = '0'*64
            with self.assertRaises(PreflightError):
                scan(self.db, None, lambda *args: None, threading.Event(), expected=changed)
        finally:
            self.db.rollback()

    def test_statement_timeout_rolls_back_safely(self):
        import psycopg
        with self.db.transaction():
            with self.assertRaises(psycopg.errors.QueryCanceled):
                with self.db.transaction():
                    self.db.execute("SET LOCAL statement_timeout='50ms'")
                    self.db.execute('SELECT pg_sleep(0.2)')
            self.assertEqual(self.db.execute('SELECT 1 AS n').fetchone()['n'], 1)

    def test_bootstrap_role_retirement_without_login_or_sessions(self):
        probe = 'pg187_probe_' + self.config.token
        with self.db.transaction():
            self.db.execute('SET TRANSACTION READ WRITE')
            self.db.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(probe)))
            try:
                self.db.execute(sql.SQL('ALTER ROLE {} NOLOGIN PASSWORD NULL').format(sql.Identifier(probe)))
                self.assertEqual(self.db.execute('SELECT count(*) AS n FROM pg_stat_activity WHERE usename=%s', (probe,)).fetchone()['n'], 0)
            finally:
                self.db.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(probe)))
        self.assertFalse(self.db.execute('SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s) AS yes', (probe,)).fetchone()['yes'])
