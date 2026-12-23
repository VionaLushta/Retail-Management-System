"""Synthetic protected runtime/startup checks. No real artifact, DPAPI or DB access."""
import ast
import asyncio
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import json
import os
import subprocess
import signal
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import psycopg
from fastapi.testclient import TestClient
from . import neon_runtime as secure
from . import neon_local, neon_development_local
from . import database, config, main

HOST='ep-synthetic.us-east-2.aws.neon.tech'
SECRET='SYNTHETIC_RUNTIME_PASSWORD_NEVER_PRINT'


class SafeDiagnosticTests(unittest.TestCase):
    def test_logs_stage_class_and_sqlstate_without_exception_text(self):
        failure = psycopg.errors.InvalidPassword(SECRET)
        with self.assertLogs(secure.logger, level='WARNING') as logs:
            secure.report_failure('postgresql_connect_tls_authenticate', failure)
        self.assertIn('stage=postgresql_connect_tls_authenticate', logs.output[0])
        self.assertIn('error_type=InvalidPassword sqlstate=28P01', logs.output[0])
        self.assertNotIn(SECRET, str(logs.output))

    def test_untrusted_sqlstate_is_not_logged(self):
        failure = RuntimeError(SECRET)
        failure.sqlstate = SECRET
        with self.assertLogs(secure.logger, level='WARNING') as logs:
            secure.report_failure('profile_json', failure)
        self.assertIn('sqlstate=unavailable', logs.output[0])
        self.assertNotIn(SECRET, str(logs.output))


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.driver=self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Live DB forbidden')))
        self.enterContext(patch.object(secure,'_cached',None))
        self.enterContext(patch.object(secure,'_required',False))
        self.enterContext(patch.object(secure,'_active_profile','retail-api'))
        self.endpoint_pin = secure.ENDPOINT_SHA256
        self.development_pin = secure.DEVELOPMENT_ENDPOINT_SHA256
        root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix='neon-profile-offline-'))).resolve()
        self.path_builder = secure.paths
        self.profile=root/'runtime.json';self.ca=root/'ca.pem';self.ca.write_bytes(b'SYNTHETIC_CA')
        self.enterContext(patch.object(secure,'paths',return_value=(self.profile,self.ca)))
        self.enterContext(patch.object(secure,'ENDPOINT_SHA256',hashlib.sha256(HOST.encode()).hexdigest()))
        self.enterContext(patch.object(secure,'DEVELOPMENT_ENDPOINT_SHA256',hashlib.sha256(HOST.encode()).hexdigest()))
        self.enterContext(patch.object(secure,'CA_SHA256',hashlib.sha256(self.ca.read_bytes()).hexdigest()))
        self.acl=self.enterContext(patch.object(secure,'verify_acl'))
        self.decrypt=self.enterContext(patch.object(secure,'decrypt',return_value=SECRET))
        self.data=dict(format='retail-runtime-dpapi-v1',password_protection='Windows DPAPI CurrentUser',
            environment=dict(DB_ENV='neon_development',APP_ENV='development',NEON_PGHOST=HOST,NEON_PGPORT='5432',
                NEON_PGDATABASE='neondb',NEON_API_PGUSER='retail_api_readonly',NEON_PGSSLMODE='verify-full',
                NEON_PGSSLROOTCERT=str(self.ca)),NEON_API_PGPASSWORD_DPAPI='SYNTHETIC_CIPHER')
        self.write()

    def write(self):self.profile.write_text(json.dumps(self.data),encoding='utf-8')

    def test_success_loads_only_protected_source_and_hides_configuration_repr(self):
        kwargs=secure.load_runtime_config()
        self.assertEqual(kwargs['user'],'retail_api_readonly')
        self.assertEqual(kwargs['password'],SECRET)
        self.acl.assert_called_once();self.decrypt.assert_called_once()
        self.assertNotIn(SECRET,repr(config.DatabaseConfig('neon_development',kwargs)))
        self.driver.assert_not_called()

    def test_each_target_role_tls_and_profile_rejection_is_static(self):
        for key,value in (('NEON_PGHOST','ep-other.neon.tech'),('NEON_PGPORT','5433'),
            ('NEON_PGDATABASE','retail_management_db'),('NEON_API_PGUSER','neondb_owner'),
            ('NEON_PGSSLMODE','require'),('NEON_PGSSLROOTCERT',str(self.ca.parent/'other.pem'))):
            original=self.data['environment'][key];self.data['environment'][key]=value;self.write()
            with self.subTest(field=key), self.assertRaises(secure.NeonRuntimeError) as error:
                secure.load_runtime_config()
            self.assertNotIn(SECRET,str(error.exception))
            self.data['environment'][key]=original
        self.driver.assert_not_called()

    def test_missing_credentials_bad_protection_and_duplicate_fields_fail_closed(self):
        self.decrypt.return_value='';self.write()
        with self.assertRaises(secure.NeonRuntimeError):secure.load_runtime_config()
        self.decrypt.side_effect=RuntimeError(SECRET)
        with self.assertRaises(secure.NeonRuntimeError) as error:secure.load_runtime_config()
        self.assertNotIn(SECRET,str(error.exception))
        self.profile.write_text('{"format":"one","format":"two"}')
        with self.assertRaises(secure.NeonRuntimeError):secure.load_runtime_config()
        self.profile.unlink()
        with self.assertRaises(secure.NeonRuntimeError):secure.load_runtime_config()

    def test_bad_acl_and_ca_change_are_rejected(self):
        self.acl.side_effect=RuntimeError(SECRET)
        with self.assertRaises(secure.NeonRuntimeError):secure.load_runtime_config()
        self.decrypt.assert_not_called()
        self.acl.side_effect=None
        secure.load_runtime_config()
        self.ca.write_bytes(b'CHANGED_CA')
        with self.assertRaises(secure.NeonRuntimeError):secure.load_runtime_config()

    def test_normal_configuration_and_latched_launcher_cannot_fall_back(self):
        with patch.dict(os.environ,{'DB_ENV':'neon_development'},clear=True):
            self.assertEqual(config.database_config().kwargs['user'],'retail_api_readonly')
            self.assertEqual(secure.active_profile(),secure.DEVELOPMENT_PROFILE)
        secure.activate(secure.DEVELOPMENT_PROFILE)
        with patch.dict(os.environ,{'DB_ENV':'local','PGDATABASE':'retail_management_db'},clear=True):
            self.assertEqual(config.database_config().profile,'neon_development')
        secure.clear_credentials();self.profile.unlink()
        with patch.dict(os.environ,{'DB_ENV':'local'},clear=True), self.assertRaises(config.ConfigurationError):
            config.database_config()

    def test_plaintext_and_target_overrides_cannot_bypass_profile(self):
        for changes in ({'NEON_API_PGPASSWORD':SECRET},{'NEON_PGHOST':'ep-other.neon.tech'},
                        {'PGSERVICE':'redirect'},{'PGHOSTADDR':'192.0.2.1'},{'PGOPTIONS':'unsafe'}):
            with patch.dict(os.environ,dict(DB_ENV='neon_development',**changes),clear=True), self.assertRaises(config.ConfigurationError):
                config.database_config()

    def test_failed_normal_neon_selection_latches_without_local_fallback(self):
        self.profile.unlink()
        with patch.dict(os.environ,{'DB_ENV':'neon_development'},clear=True):
            with self.assertRaises(secure.NeonRuntimeError):config.database_config()
            os.environ['DB_ENV']='local'
            with self.assertRaises(secure.NeonRuntimeError):config.database_config()
        self.driver.assert_not_called()

    def test_runtime_pins_match_approved_pins_without_importing_bootstrap(self):
        tree=ast.parse((Path(__file__).parent/'bootstrap_neon_admin.py').read_text())
        pins={n.targets[0].id:ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
              and isinstance(n.targets[0],ast.Name) and n.targets[0].id in {'ENDPOINT_SHA256','CA_SHA256'}}
        # This test's synthetic monkeypatches are not the actual module constants.
        source=ast.parse((Path(__file__).parent/'neon_runtime.py').read_text())
        actual={n.targets[0].id:ast.literal_eval(n.value) for n in source.body if isinstance(n,ast.Assign)
                and isinstance(n.targets[0],ast.Name) and n.targets[0].id in pins}
        self.assertEqual(actual,pins)

    def test_development_runtime_has_a_separate_profile_path_and_branch_pin(self):
        self.assertEqual(secure.DEVELOPMENT_BRANCH_ID, 'br-wild-bread-ba82ry1g')
        self.assertNotEqual(self.development_pin, self.endpoint_pin)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='neon-dev-profile-path-'))).resolve()
        with patch.dict(os.environ, {'APPDATA': str(root)}, clear=True):
            dev_profile, dev_ca = self.path_builder(secure.DEVELOPMENT_PROFILE)
            default_profile, default_ca = self.path_builder('retail-api')
        self.assertEqual(dev_profile.parent.name, 'retail-development-runtime')
        self.assertEqual(default_profile.parent.name, 'retail-api-runtime')
        self.assertEqual(dev_ca, default_ca)
        self.assertNotEqual(dev_profile, default_profile)


class ACLHelperTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'SystemRoot':'C:/Windows'}))

    def test_json_stdout_is_separate_and_no_pipe_drain_is_used(self):
        process=Mock();process.wait.return_value=0
        def start(*args, **kwargs):
            kwargs['stdout'].write(b'{"valid":true}')
            self.assertEqual(kwargs['stderr'],subprocess.DEVNULL)
            self.assertNotEqual(kwargs['stdout'],subprocess.PIPE)
            self.assertIn("$ProgressPreference='SilentlyContinue'", args[0][-1])
            return process
        with patch.object(secure.subprocess,'Popen',side_effect=start):secure.verify_acl()
        process.wait.assert_called_once_with(timeout=10)
        process.communicate.assert_not_called()

    def test_timeout_has_bounded_kill_reap_and_static_error(self):
        process=Mock();process.wait.side_effect=[subprocess.TimeoutExpired(SECRET,10),-9]
        with patch.object(secure.subprocess,'Popen',return_value=process), self.assertRaises(secure.NeonRuntimeError) as error:
            secure.verify_acl()
        process.kill.assert_called_once();process.communicate.assert_not_called()
        self.assertEqual([c.kwargs for c in process.wait.call_args_list],[{'timeout':10},{'timeout':2}])
        self.assertNotIn(SECRET,str(error.exception))


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(secure,'_required',False))
        self.enterContext(patch.object(secure,'_active_profile','retail-api'))
        self.db=Mock();self.db.pgconn.ssl_in_use=True;self.db.info.host=HOST;self.db.info.port=5432
        self.identity=dict(db='neondb',role=secure.ROLE,login=secure.ROLE,readonly='on')
        self.flags=dict(rolcanlogin=True,rolsuper=False,rolcreatedb=False,rolcreaterole=False,
                        rolreplication=False,rolbypassrls=False,rolinherit=False)
        self.access=[dict(nspname='public',relname=t,sel=True,colsel=True,writes=False) for t in secure.TABLES]
        self.order_columns = secure.ORDER_HISTORY_COLUMNS
        self.forbidden=dict(schema_create=False,sequences=False,role_access=False,memberships=False)
        self.db.execute.side_effect=self.execute
        self.kwargs=dict(host=HOST,port=5432,dbname='neondb',user=secure.ROLE,password=SECRET,
                         sslmode='verify-full',sslrootcert='synthetic-ca')

    def execute(self,query,params=None):
        cursor=Mock()
        if 'current_database() AS db' in query:cursor.fetchone.return_value=self.identity
        elif 'SELECT rolcanlogin' in query:cursor.fetchone.return_value=self.flags
        elif 'SELECT n.nspname,c.relname' in query:cursor.fetchall.return_value=self.access
        elif 'SELECT attname FROM pg_attribute' in query:
            cursor.fetchall.return_value = [{'attname': column} for column in self.order_columns]
        elif 'current_setting(\'neon.branch_id\',true)' in query:
            cursor.fetchone.return_value={'branch':secure.DEVELOPMENT_BRANCH_ID}
        else:cursor.fetchone.return_value=self.forbidden
        return cursor

    def test_successful_read_only_session(self):secure.verify_session(self.db,self.kwargs)

    def test_development_profile_requires_exact_branch_identity(self):
        with patch.object(secure,'_active_profile',secure.DEVELOPMENT_PROFILE):
            secure.verify_session(self.db,self.kwargs)
            self.db.execute.side_effect = lambda query, params=None: (
                Mock(fetchone=Mock(return_value={'branch':'br-unapproved'}))
                if 'current_setting(\'neon.branch_id\',true)' in query else self.execute(query, params))
            with self.assertRaises(secure.NeonRuntimeError):
                secure.verify_session(self.db,self.kwargs)

    def test_optional_order_status_grant_does_not_allow_customer_contact_columns(self):
        self.access.append(dict(nspname='public', relname='customer_orders',
                                sel=False, colsel=True, writes=False))
        for columns in (secure.ORDER_HISTORY_COLUMNS, secure.ORDER_HISTORY_COLUMNS | {'status'},
                        secure.ORDER_HISTORY_COLUMNS | {'status','currency'}, secure.BI_ORDER_COLUMNS,
                        secure.BI_ORDER_COLUMNS | {'currency'}):
            self.order_columns = columns
            secure.verify_session(self.db, self.kwargs)
        self.order_columns |= {'phone'}
        with self.assertRaises(secure.NeonRuntimeError):
            secure.verify_session(self.db, self.kwargs)

    def test_inventory_ledger_grants_exclude_personal_fields_and_writes(self):
        ledger = dict(nspname='public',relname='inventory_adjustments',sel=False,colsel=True,writes=False)
        self.access.append(ledger)
        self.order_columns = {
            'adjustment_id','product_id','stock_code','description','previous_quantity',
            'new_quantity','changed_at','operation','previous_operational_status','new_operational_status',
        }
        secure.verify_session(self.db,self.kwargs)
        for field in ('administrator','request_hash','reason'):
            self.order_columns.add(field)
            with self.assertRaises(secure.NeonRuntimeError):
                secure.verify_session(self.db,self.kwargs)
            self.order_columns.remove(field)
        ledger['sel']=True
        with self.assertRaises(secure.NeonRuntimeError):
            secure.verify_session(self.db,self.kwargs)

    def test_tls_identity_role_and_read_only_rejections(self):
        self.db.pgconn.ssl_in_use=False
        with self.assertRaises(secure.NeonRuntimeError):secure.verify_session(self.db,self.kwargs)
        self.db.pgconn.ssl_in_use=True
        for key,value in (('db','wrong'),('role','neondb_owner'),('login','other'),('readonly','off')):
            original=self.identity[key];self.identity[key]=value
            with self.subTest(field=key), self.assertRaises(secure.NeonRuntimeError):secure.verify_session(self.db,self.kwargs)
            self.identity[key]=original

    def test_privilege_drift_and_driver_errors_are_redacted(self):
        self.access[0]['writes']=True
        with self.assertRaises(secure.NeonRuntimeError):secure.verify_session(self.db,self.kwargs)
        self.db.execute.side_effect=RuntimeError(SECRET)
        with self.assertRaises(secure.NeonRuntimeError) as error:secure.verify_session(self.db,self.kwargs)
        self.assertNotIn(SECRET,str(error.exception))

    def test_database_generator_cannot_skip_neon_session_checks_and_closes_failure(self):
        driver=MagicMock();driver.return_value.__enter__.return_value=self.db
        with patch.object(database,'database_config',return_value=config.DatabaseConfig('neon_development',self.kwargs)), \
             patch.object(database.psycopg,'connect',driver), \
             patch.object(secure,'verify_session',side_effect=secure.NeonRuntimeError()) as verifier:
            with self.assertRaises(database.DatabaseAccessError):
                with contextmanager(database.read_only_connection)(verify_privileges=False):pass
        verifier.assert_called_once();driver.return_value.__exit__.assert_called_once()
        self.assertIn('transaction_timeout=30000',driver.call_args.kwargs['options'])


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.windows_environment=dict(os.environ)
        self.windows_root=os.environ.get('SystemRoot')
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Real DB forbidden')))
        self.enterContext(patch.object(secure,'_required',False))
        self.enterContext(patch.object(secure,'_cached',None))
        self.enterContext(patch.dict(os.environ,{'APP_ENV':'test','DB_ENV':'local'},clear=True))

    def test_dedicated_startup_is_loopback_single_process_and_clears_secrets(self):
        from . import account_database
        @contextmanager
        def writer():
            yield Mock()
        with patch.object(secure,'activate') as activate,patch('uvicorn.run') as run, \
             patch.object(account_database,'account_connection',writer), \
             patch.object(secure,'clear_credentials') as clear:
            self.assertEqual(neon_local.main([]),0)
        activate.assert_called_once_with(secure.DEVELOPMENT_PROFILE);clear.assert_called_once()
        self.assertEqual(run.call_args.kwargs,dict(host='127.0.0.1',port=8000,proxy_headers=False,
            access_log=False,workers=1,reload=False))

    def test_development_launcher_selects_the_branch_pinned_runtime_and_writer_preflight(self):
        from . import account_database
        account_calls = []
        @contextmanager
        def writer():
            account_calls.append(True)
            yield Mock()
        selected_profile = []
        def run_server(*args, **kwargs):
            selected_profile.append(os.environ.get('NEON_RUNTIME_PROFILE'))
        with patch.object(secure,'activate') as activate, \
             patch.object(secure,'clear_credentials') as clear, \
             patch.object(account_database,'account_connection',writer), \
             patch('uvicorn.run',side_effect=run_server) as run:
            self.assertEqual(neon_development_local.main([]),0)
        activate.assert_called_once_with(secure.DEVELOPMENT_PROFILE)
        clear.assert_called_once()
        self.assertEqual(account_calls, [True])
        self.assertEqual(selected_profile, [secure.DEVELOPMENT_PROFILE])
        self.assertEqual(run.call_args.kwargs,dict(host='127.0.0.1',port=8000,proxy_headers=False,
            access_log=False,workers=1,reload=False))

    def test_configuration_failure_never_starts_server_or_prints_secret(self):
        with patch.object(secure,'activate',side_effect=RuntimeError(SECRET)),patch('uvicorn.run') as run,redirect_stdout(io.StringIO()) as output:
            self.assertEqual(neon_local.main([]),1)
        run.assert_not_called();self.assertNotIn(SECRET,output.getvalue())

    def test_normal_app_neon_lifespan_preflights_and_safely_shuts_down(self):
        events=[]
        def session():
            events.append('opened')
            try:yield Mock()
            finally:events.append('closed')
        with patch.dict(os.environ,{'DB_ENV':'neon_development'}),patch.object(secure,'activate'), \
             patch.object(main,'read_only_connection',side_effect=session),patch.object(secure,'clear_credentials') as clear:
            with TestClient(main.app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)):
                self.assertEqual(events,['opened','closed'])
            clear.assert_called_once()

    def test_normal_app_rejects_failed_tls_or_identity_before_serving(self):
        def rejected():raise RuntimeError(SECRET);yield
        with patch.dict(os.environ,{'DB_ENV':'neon_development'}),patch.object(secure,'activate'), \
             patch.object(main,'read_only_connection',side_effect=rejected),patch.object(secure,'clear_credentials') as clear:
            with self.assertRaises(RuntimeError) as error:
                with TestClient(main.app):pass
            self.assertNotIn(SECRET,str(error.exception));clear.assert_called_once()

    def test_local_app_rejects_production_runtime_profile_before_connecting(self):
        with patch.dict(os.environ,{'APP_ENV':'development','DB_ENV':'neon_development',
                                    'NEON_RUNTIME_PROFILE':'retail-api'}), \
             patch.object(secure,'activate') as activate:
            with self.assertRaises(RuntimeError):
                with TestClient(main.app):pass
        activate.assert_not_called()

    def test_server_failure_or_cancellation_clears_cached_credentials(self):
        from . import account_database
        @contextmanager
        def writer():
            yield Mock()
        for error,code in ((RuntimeError(SECRET),1),(KeyboardInterrupt(),0)):
            with patch.object(secure,'activate'),patch('uvicorn.run',side_effect=error), \
                 patch.object(account_database,'account_connection',writer), \
                 patch.object(secure,'clear_credentials') as clear,redirect_stdout(io.StringIO()) as output:
                self.assertEqual(neon_local.main([]),code)
            clear.assert_called_once();self.assertNotIn(SECRET,output.getvalue())

    def test_uvicorn_loop_survives_stdin_eof_until_explicit_stop(self):
        # Exercise the installed server's loop without startup, sockets or DB.
        # EOF is not a shutdown request; preserve normal signal-driven shutdown.
        import uvicorn
        cfg=uvicorn.Config(main.app,host='127.0.0.1',workers=1,reload=False)
        cfg.encoded_headers=[]
        server=uvicorn.Server(cfg)
        ticks=[]
        async def tick(_):
            self.assertFalse(server.should_exit)
            ticks.append(1)
            if len(ticks)==3:
                server.handle_exit(signal.SIGINT,None)
        with patch('sys.stdin',io.StringIO('')),patch('uvicorn.server.asyncio.sleep',side_effect=tick):
            asyncio.run(server.main_loop())
        self.assertEqual(len(ticks),3)
        self.assertTrue(server.should_exit)
        self.assertEqual(server._captured_signals,[signal.SIGINT])
        self.assertIsNone(cfg.limit_max_requests)

    @unittest.skipUnless(os.name=='nt','Windows PowerShell foreground process test')
    def test_powershell_helper_waits_for_child_even_with_closed_stdin(self):
        # Substitute only the live listener inspection and Neon child command.
        # Exercise the real helper's foreground invocation/finally/exit handling.
        root=Path(__file__).resolve().parents[1]
        source=(root/'tools/neon_local.ps1').read_text()
        begin=source.index('    $listeners = @(')
        end=source.index('\n} catch',begin)
        source=source[:begin]+'    $listeners = @()'+source[end:]
        source=source.replace('$project = Split-Path -Parent $PSScriptRoot',
            "$project = '"+str(root).replace("'","''")+"'")
        invocation='& $python -B -m backend.neon_development_local'
        self.assertEqual(source.count(invocation),1)
        source=source.replace(invocation,
            "& $python -B -c 'import time; time.sleep(1); print(12345)'")
        shell=Path(self.windows_root)/'System32/WindowsPowerShell/v1.0/powershell.exe'
        started=time.monotonic()
        result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-Command',
            '& {\n'+source+'\n} -Mode Start'],stdin=subprocess.DEVNULL,
            capture_output=True,text=True,timeout=10,env=self.windows_environment)
        self.assertEqual(result.returncode,0)
        self.assertGreaterEqual(time.monotonic()-started,1)
        self.assertIn('12345',result.stdout)
        self.assertIn('NEON_DEVELOPMENT_PROCESS_EXITED: exit_code=0',result.stdout)


if __name__ == '__main__':unittest.main()
