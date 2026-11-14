"""Real launcher/control flow with synthetic processes/connections only."""
from contextlib import contextmanager, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import struct
import subprocess
import unittest
from unittest.mock import Mock, patch

import psycopg
from tools import pg187_launcher as launcher
from tools import pg187_process as process
from tools import pg187_lab as lab


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Real DB forbidden')))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix='pg187-launcher-offline-'))).resolve()
        token='c'*32
        directory=self.root/('retail-pg187-lab-'+token)/'data'
        directory.parent.mkdir()
        data=dict(format='retail-pg187-disposable-v1',token=token,host='127.0.0.1',port=55487,
                  data_directory=str(directory),system_identifier='123456789')
        self.config=lab.validate_config(data,temp_root=self.root)
        self.manifest=directory.parent/'approval.json'
        self.binary=self.root/('retail-pg187-install-'+token)/'portable/pgsql/bin/pg_ctl.exe'
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(b'SYNTHETIC_DUMMY_NOT_EXECUTED')
        self.enterContext(patch.object(process,'validate_config',side_effect=lambda value: lab.validate_config(value,temp_root=self.root)))
        self.prepared=self.enterContext(patch.object(launcher,'prepared_config',return_value=self.config))
        self.disk=self.enterContext(patch.object(launcher.VerifiedLab,'disk',return_value=True))
        self.ready=self.enterContext(patch.object(launcher.VerifiedLab,'ready',return_value=True))
        self.stopped=self.enterContext(patch.object(launcher.VerifiedLab,'stopped',side_effect=[False,True]))
        self.tests=self.enterContext(patch.object(launcher.VerifiedLab,'tests',return_value=True))
        self.run=self.enterContext(patch.object(process,'run_bounded',return_value=process.ProcessResult('LAB_PROCESS_OK',True,0)))
        self.enterContext(patch.object(launcher.sys.stdin,'isatty',return_value=True))
        self.enterContext(patch.object(launcher.sys.stdout,'isatty',return_value=True))
        self.enterContext(patch('builtins.input',return_value=launcher.CONFIRMATION))
        self.secret=self.enterContext(patch.object(launcher,'getpass',return_value='SYNTHETIC_LAB_PASSWORD'))

    def launch(self,mode='--execute'):
        with redirect_stdout(io.StringIO()) as output, patch.object(launcher.sys.stdout,'isatty',return_value=True):
            code=launcher.main([mode,'--manifest',str(self.manifest)])
        self.assertNotIn('SYNTHETIC_LAB_PASSWORD',output.getvalue())
        return code

    def test_real_entry_point_calls_corrected_controller_for_start_and_shutdown(self):
        with patch.object(process,'run_prepared_attempt',wraps=process.run_prepared_attempt) as controller:
            self.assertEqual(self.launch(),0)
        controller.assert_called_once()
        callbacks=controller.call_args.kwargs
        self.assertTrue(callbacks['execute'])
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])
        self.assertEqual([c.args[0] for c in self.disk.call_args_list],['start','cleanup'])
        self.ready.assert_called_once();self.tests.assert_called_once()
        self.assertIs(callbacks['verify_ready'],self.ready)

    def test_readiness_rejection_prevents_synthetic_writes_and_still_cleans_up(self):
        self.ready.return_value=False
        self.assertEqual(self.launch(),1)
        self.tests.assert_not_called()
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])

    def test_start_timeout_does_not_test_or_retry_and_uses_corrected_shutdown(self):
        self.run.side_effect=[process.ProcessResult('LAB_PROCESS_TIMEOUT',True,-9),process.ProcessResult('LAB_PROCESS_OK',True,0)]
        self.assertEqual(self.launch(),1)
        self.tests.assert_not_called();self.ready.assert_not_called()
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])

    def test_unverified_cleanup_never_stops_unknown_cluster(self):
        self.disk.side_effect=[True,False]
        self.assertEqual(self.launch(),1)
        self.assertEqual(self.run.call_count,1)

    def test_offline_mode_never_requests_secret_or_starts_controller(self):
        self.assertEqual(self.launch('--check-config'),0)
        self.secret.assert_not_called();self.run.assert_not_called();self.disk.assert_not_called()

    def test_failing_manifest_or_cancelled_prompt_never_starts(self):
        self.prepared.side_effect=lab.LabRejected('SYNTHETIC_SECRET')
        self.assertEqual(self.launch(),1)
        self.run.assert_not_called()

    def test_cancelled_terminal_confirmation_never_starts(self):
        with patch('builtins.input',side_effect=KeyboardInterrupt()):
            self.assertEqual(self.launch(),1)
        self.secret.assert_not_called();self.run.assert_not_called()

    def test_prestart_disk_rejection_never_reaches_start_or_tests(self):
        self.disk.return_value=False
        self.assertEqual(self.launch(),1)
        self.run.assert_not_called();self.tests.assert_not_called()

    def test_unexpected_readiness_error_runs_cleanup_without_retry(self):
        self.ready.side_effect=RuntimeError('SYNTHETIC_SECRET')
        self.assertEqual(self.launch(),1)
        self.tests.assert_not_called()
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])


class ReadinessIdentityTests(unittest.TestCase):
    def setUp(self):
        self.driver=self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Real DB forbidden')))
        root=Path(tempfile.gettempdir()).resolve()
        self.config=lab.validate_config(dict(format='retail-pg187-disposable-v1',token='d'*32,
            host='127.0.0.1',port=55487,data_directory=str(root/('retail-pg187-lab-'+'d'*32)/'data'),system_identifier='123456789'))
        self.verified=launcher.VerifiedLab(self.config,self.config.data_directory.parent/'approval.json','SYNTHETIC_SECRET')
        c=self.config
        self.row=dict(db='postgres',role=c.owner,login=c.owner,version='180007',directory=str(c.data_directory),
                      cluster=c.cluster_name,readonly='on',address=c.host,port=c.port,system_id=c.system_identifier)
        self.db=Mock();self.db.execute.side_effect=self.execute
        self.databases={'postgres','template0','template1'}
        self.foreign_objects=False
        @contextmanager
        def target(*args): yield Mock()
        self.enterContext(patch.object(lab,'connect_lab',side_effect=target))
        self.fresh=self.enterContext(patch.object(lab,'verify_fresh_cluster'))

    def execute(self,query,params=None):
        cursor=Mock()
        if not isinstance(query,str): return cursor
        if 'current_database()' in query:cursor.fetchone.return_value=self.row
        elif 'SELECT datname' in query:cursor.fetchall.return_value=[dict(datname=name) for name in self.databases]
        elif 'SELECT rolname' in query:cursor.fetchall.return_value=[dict(rolname=self.config.owner)]
        else:cursor.fetchone.return_value={'n':int(self.foreign_objects)}
        return cursor

    def test_independent_sql_identity_rejects_each_mismatch_before_database_creation(self):
        for field,value in (('version','180006'),('db','neondb'),('role','neondb_owner'),('login','other'),
            ('directory',str(launcher.ROOT)),('cluster','production'),('readonly','off'),
            ('address','192.0.2.1'),('port',5432),('system_id','999')):
            original=self.row[field];self.row[field]=value
            self.db.reset_mock()
            with self.subTest(field=field), patch.object(psycopg,'connect',return_value=self.db):
                with self.assertRaises(lab.LabRejected):launcher.VerifiedLab.ready(self.verified)
            self.assertFalse(any(not isinstance(c.args[0],str) for c in self.db.execute.call_args_list))
            self.assertFalse(any(c.args[0].startswith('SET default_transaction_read_only=off') for c in self.db.execute.call_args_list))
            self.db.close.assert_called_once();self.fresh.assert_not_called()
            self.row[field]=original

    def test_verified_readiness_precedes_lab_database_creation_and_fresh_inventory_gate(self):
        with patch.object(psycopg,'connect',return_value=self.db):
            self.assertIs(launcher.VerifiedLab.ready(self.verified),True)
        calls=self.db.execute.call_args_list
        identity_index=next(i for i,c in enumerate(calls) if isinstance(c.args[0],str) and 'current_database()' in c.args[0])
        create_index=next(i for i,c in enumerate(calls) if not isinstance(c.args[0],str))
        self.assertLess(identity_index,create_index)
        self.fresh.assert_called_once();self.db.close.assert_called_once()

    def test_foreign_database_or_objects_fail_before_any_write(self):
        self.databases.add('retail_management_db')
        with patch.object(psycopg,'connect',return_value=self.db), self.assertRaises(lab.LabRejected):
            launcher.VerifiedLab.ready(self.verified)
        self.assertFalse(any(not isinstance(c.args[0],str) for c in self.db.execute.call_args_list))
        self.fresh.assert_not_called()
        self.databases.remove('retail_management_db');self.foreign_objects=True;self.db.reset_mock()
        with patch.object(psycopg,'connect',return_value=self.db), self.assertRaises(lab.LabRejected):
            launcher.VerifiedLab.ready(self.verified)
        self.assertFalse(any(not isinstance(c.args[0],str) for c in self.db.execute.call_args_list))


@unittest.skipUnless(os.name == 'nt','Windows disk/publisher verification')
class DiskVerifierTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Real DB forbidden')))
        root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix='pg187-disk-offline-'))).resolve()
        token='e'*32
        data=root/('retail-pg187-lab-'+token)/'data';data.mkdir(parents=True)
        config=lab.validate_config(dict(format='retail-pg187-disposable-v1',token=token,host='127.0.0.1',
            port=55487,data_directory=str(data),system_identifier='123456789'),temp_root=root)
        self.verified=launcher.VerifiedLab(config,data.parent/'approval.json','SYNTHETIC_ONLY')
        self.enterContext(patch.object(launcher,'prepared_config',return_value=config))
        self.verified.binary.mkdir(parents=True)
        raw=bytearray(128);raw[:2]=b'MZ';struct.pack_into('<I',raw,0x3c,64)
        raw[64:68]=b'PE\0\0';struct.pack_into('<H',raw,68,0x8664)
        evidence=[]
        for name in launcher.CORE:
            (self.verified.binary/name).write_bytes(raw)
            evidence.append(dict(binary=name,version='18.7',signature_status='Valid',
                publisher='CN=EnterpriseDB Corporation, O=EnterpriseDB Corporation',sha256=hashlib.sha256(raw).hexdigest()))
        (self.verified.install/'binary_verification.json').write_text(json.dumps(evidence))
        (data/'pg_hba.conf').write_text('host all all 127.0.0.1/32 scram-sha-256\n')
        self.publisher=self.enterContext(patch.object(self.verified,'publisher_and_acl',return_value=True))
        self.command=self.enterContext(patch.object(self.verified,'command',return_value='Database system identifier: 123456789\nDatabase cluster state: shut down\n'))
        self.state=dict(pidfile_exists=False,lab_process_count=0,port_count=0,
            pid_exists=False,pid_executable_matches=False,port_local_only=True,port_pid_matches=True)
        self.enterContext(patch.object(self.verified,'os_state',side_effect=lambda: self.state))

    def test_actual_disk_callback_verifies_binary_control_identity_and_unused_port(self):
        self.assertIs(self.verified.disk('start'),True)
        self.publisher.assert_called_once_with('start')
        self.state['port_count']=1
        with self.assertRaises(lab.LabRejected):self.verified.disk('start')

    def test_publisher_or_control_identity_failure_blocks_start(self):
        self.publisher.return_value=False
        with self.assertRaises(lab.LabRejected):self.verified.disk('start')
        self.command.assert_not_called()
        self.publisher.return_value=True
        self.command.return_value='Database system identifier: 999\nDatabase cluster state: shut down\n'
        with self.assertRaises(lab.LabRejected):self.verified.disk('start')

    def test_changed_binary_and_trust_auth_are_rejected(self):
        binary=self.verified.binary/'postgres.exe'
        original=binary.read_bytes();binary.write_bytes(b'CHANGED')
        with self.assertRaises(lab.LabRejected):self.verified.disk('start')
        binary.write_bytes(original)
        (self.verified.config.data_directory/'pg_hba.conf').write_text('host all all 127.0.0.1/32 trust\n')
        with self.assertRaises(lab.LabRejected):self.verified.disk('start')

    def test_cleanup_requires_matching_running_process_and_listener(self):
        self.state.update(pidfile_exists=True,pid_exists=True,pid_executable_matches=True,
                          lab_process_count=4,port_count=1)
        self.assertIs(self.verified.disk('cleanup'),True)
        self.state['pid_executable_matches']=False
        with self.assertRaises(lab.LabRejected):self.verified.disk('cleanup')
        self.assertFalse(self.verified.stopped())

    def test_generated_os_verifier_scripts_parse_without_executing_them(self):
        import base64
        sources=[]
        def collect(source,label):
            sources.append(source)
            return dict(acl_ok=True,binaries=[dict(valid=True,version_ok=True) for _ in launcher.CORE])
        with patch.object(self.verified,'powershell',side_effect=collect):
            self.assertTrue(launcher.VerifiedLab.publisher_and_acl(self.verified,'start'))
            launcher.VerifiedLab.os_state(self.verified)
        for source in sources:
            # ParseInput compiles syntax only: none of the generated inventory,
            # signature or ACL commands are executed by this synthetic test.
            payload=base64.b64encode(source.encode('utf-8')).decode('ascii')
            parser="$s=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"+payload+"')); $t=$null; $e=$null; [System.Management.Automation.Language.Parser]::ParseInput($s,[ref]$t,[ref]$e)|Out-Null; if($e.Count -gt 0){exit 1}; exit 0"
            encoded=base64.b64encode(parser.encode('utf-16-le')).decode('ascii')
            executable=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            result=subprocess.run([str(executable),'-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode,0)


if __name__ == '__main__':
    unittest.main()
