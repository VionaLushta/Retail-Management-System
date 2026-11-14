"""Offline process regressions. Child programs are Python fixtures, never PostgreSQL."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import psycopg
from tools import pg187_process as control
from tools.pg187_lab import validate_config


class BoundedProcessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg, 'connect', side_effect=AssertionError('Real DB forbidden')))
        self.directory = self.enterContext(tempfile.TemporaryDirectory(prefix='pg187-process-offline-'))
        self.output = Path(self.directory).resolve()/'output.log'

    def test_success_uses_file_handles_and_direct_process_wait_only(self):
        process=Mock(); process.wait.return_value=0
        factory=Mock(return_value=process)
        result=control.run_bounded(['synthetic-command'],self.output,_popen=factory)
        self.assertEqual(result.code,'LAB_PROCESS_OK')
        process.wait.assert_called_once_with(timeout=40)
        process.communicate.assert_not_called(); process.kill.assert_not_called()
        options=factory.call_args.kwargs
        self.assertNotEqual(options['stdout'],subprocess.PIPE)
        self.assertEqual(options['stderr'],subprocess.STDOUT)
        self.assertEqual(options['stdin'],subprocess.DEVNULL)
        self.assertTrue(options['stdout'].closed)
        self.assertTrue(options['close_fds']); self.assertFalse(options['shell'])
        self.assertFalse(any(k.startswith('PG') for k in options['env']))

    def test_timeout_kills_only_controller_and_bounds_reap_without_communicate(self):
        process=Mock(); process.wait.side_effect=[subprocess.TimeoutExpired('SECRET',1),-9]
        result=control.run_bounded(['synthetic-command'],self.output,timeout=1,_popen=Mock(return_value=process))
        self.assertEqual((result.code,result.exited),('LAB_PROCESS_TIMEOUT',True))
        self.assertEqual([c.kwargs for c in process.wait.call_args_list],[{'timeout':1},{'timeout':2}])
        process.kill.assert_called_once(); process.communicate.assert_not_called()
        self.assertNotIn('SECRET',json.dumps(asdict(result)))

    def test_unreaped_controller_never_adds_an_unbounded_wait(self):
        process=Mock();process.wait.side_effect=subprocess.TimeoutExpired('SECRET',1)
        result=control.run_bounded(['synthetic-command'],self.output,timeout=1,_popen=Mock(return_value=process))
        self.assertFalse(result.exited)
        self.assertEqual(process.wait.call_count,2)
        process.communicate.assert_not_called()

    def test_cancellation_and_unexpected_wait_error_are_redacted_and_reaped(self):
        for index,error in enumerate((KeyboardInterrupt(),OSError('SYNTHETIC_SECRET'))):
            process=Mock();process.wait.side_effect=[error,-9]
            result=control.run_bounded(['synthetic-command'],self.output.with_name(str(index)+'.log'),_popen=Mock(return_value=process))
            process.kill.assert_called_once();process.communicate.assert_not_called()
            self.assertTrue(result.exited)
            self.assertNotIn('SYNTHETIC_SECRET',json.dumps(asdict(result)))

    def test_nonzero_exit_and_launch_failure_do_not_retry(self):
        factory=Mock(side_effect=OSError('SYNTHETIC_SECRET'))
        result=control.run_bounded(['synthetic-command'],self.output,_popen=factory)
        factory.assert_called_once()
        self.assertEqual(result.code,'LAB_PROCESS_LAUNCH_REJECTED')
        process=Mock();process.wait.return_value=3
        result=control.run_bounded(['synthetic-command'],self.output.with_name('second.log'),_popen=Mock(return_value=process))
        self.assertEqual(result.code,'LAB_PROCESS_FAILED');process.kill.assert_not_called()

    def test_existing_output_is_never_overwritten(self):
        self.output.write_text('existing fixture')
        factory=Mock()
        result=control.run_bounded(['synthetic-command'],self.output,_popen=factory)
        factory.assert_not_called()
        self.assertEqual(self.output.read_text(),'existing fixture')
        self.assertEqual(result.code,'LAB_PROCESS_LAUNCH_REJECTED')

    def inherited_handle_fixture(self):
        root=str(Path(self.directory).resolve())
        child = ("from pathlib import Path; import sys,time; p=Path(sys.argv[1]); "
                 "(p/'ready').write_text('ready'); deadline=time.monotonic()+5\n"
                 "while not (p/'stop').exists() and time.monotonic()<deadline: time.sleep(.01)\n"
                 "(p/'done').write_text('done')\n")
        parent = ("import subprocess,sys,time; from pathlib import Path; p=Path(sys.argv[1]); "
                  "child=subprocess.Popen([sys.executable,'-c',sys.argv[2],sys.argv[1]],"
                  "stdout=sys.stdout,stderr=sys.stderr,close_fds=False,"
                  "creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)); "
                  "(p/'child_pid').write_text(str(child.pid)); deadline=time.monotonic()+2\n"
                  "while not (p/'ready').exists() and time.monotonic()<deadline: time.sleep(.01)\n"
                  "sys.exit(0 if (p/'ready').exists() else 2)\n")
        return [sys.executable,'-B','-c',parent,root,child]

    def release_fixture(self):
        root=Path(self.directory)
        handle = None
        if os.name == 'nt' and (root/'child_pid').exists():
            import ctypes
            from ctypes import wintypes
            kernel=ctypes.windll.kernel32
            kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
            kernel.OpenProcess.restype=wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
            kernel.CloseHandle.argtypes=[wintypes.HANDLE]
            handle=kernel.OpenProcess(0x00100000,False,int((root/'child_pid').read_text()))
        try:
            (root/'stop').touch()
            if handle:
                # The marker precedes interpreter exit; wait for the actual test
                # descendant to release its Windows file handles before deletion.
                self.assertEqual(kernel.WaitForSingleObject(handle,3000),0)
            else:
                deadline=time.monotonic()+3
                while not (root/'done').exists() and time.monotonic()<deadline: time.sleep(.01)
        finally:
            if handle:kernel.CloseHandle(handle)

    def test_real_inherited_pipe_prevents_eof_after_parent_exits(self):
        # Reproduce the mechanism without using run()'s unbounded Windows cleanup.
        process=subprocess.Popen(self.inherited_handle_fixture(),stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            self.assertEqual(process.wait(timeout=3),0)
            with self.assertRaises(subprocess.TimeoutExpired):process.communicate(timeout=.1)
        finally:
            self.release_fixture()
            process.communicate(timeout=3)

    def test_real_file_redirection_returns_while_descendant_keeps_output_open(self):
        try:
            result=control.run_bounded(self.inherited_handle_fixture(),self.output,timeout=3)
            self.assertEqual(result.code,'LAB_PROCESS_OK')
            self.assertTrue((Path(self.directory)/'ready').exists())
            self.assertFalse((Path(self.directory)/'done').exists())
        finally:
            self.release_fixture()


class PreparedAttemptTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg,'connect',side_effect=AssertionError('Real DB forbidden')))
        root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix='pg187-controller-offline-'))).resolve()
        token='b'*32
        directory=root/('retail-pg187-lab-'+token)/'data'
        directory.parent.mkdir()
        self.config=validate_config(dict(format='retail-pg187-disposable-v1',token=token,
            host='127.0.0.1',port=55487,data_directory=str(directory),system_identifier='1234'),temp_root=root)
        self.binary=root/('retail-pg187-install-'+token)/'portable/pgsql/bin/pg_ctl.exe'
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(b'OFFLINE_DUMMY_NEVER_EXECUTED')
        self.enterContext(patch.object(control,'validate_config',side_effect=lambda data: validate_config(data,temp_root=root)))
        self.disk=Mock(return_value=True);self.ready=Mock(return_value=True)
        self.stopped=Mock(side_effect=[False,True]);self.tests=Mock(return_value=True)
        self.run=Mock(return_value=control.ProcessResult('LAB_PROCESS_OK',True,0))

    def execute(self,**overrides):
        args=dict(execute=True,verify_disk=self.disk,verify_ready=self.ready,
                  verify_stopped=self.stopped,run_tests=self.tests,_run=self.run)
        args.update(overrides)
        return control.run_prepared_attempt(self.config,self.binary,**args)

    def test_success_checks_identity_runs_tests_and_stops_once(self):
        result=self.execute()
        self.assertTrue(result['succeeded'])
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])
        self.assertEqual([c.args[0] for c in self.disk.call_args_list],['start','cleanup'])
        command=self.run.call_args_list[0].args[0]
        self.assertIn('listen_addresses=127.0.0.1',' '.join(command))
        self.assertIn('port=55487',' '.join(command))
        self.ready.assert_called_once();self.tests.assert_called_once()

    def test_timeout_cleans_partial_startup_without_testing_or_retry(self):
        self.run.side_effect=[control.ProcessResult('LAB_PROCESS_TIMEOUT',True,-9),control.ProcessResult('LAB_PROCESS_OK',True,0)]
        result=self.execute()
        self.assertEqual(result['code'],'LAB_START_TIMEOUT')
        self.assertTrue(result['cleanup_verified']);self.assertFalse(result['succeeded'])
        self.ready.assert_not_called();self.tests.assert_not_called()
        self.assertEqual([c.args[0][-1] for c in self.run.call_args_list],['start','stop'])

    def test_readiness_failure_cannot_run_tests_but_still_cleans_up(self):
        self.ready.return_value=False
        result=self.execute()
        self.assertEqual(result['code'],'LAB_READY_REJECTED')
        self.tests.assert_not_called();self.assertTrue(result['cleanup_verified'])

    def test_unknown_cleanup_identity_leaves_server_untouched(self):
        self.disk.side_effect=[True,False]
        result=self.execute()
        self.assertEqual(result['cleanup_code'],'LAB_CLEANUP_IDENTITY_REJECTED')
        self.assertFalse(result['succeeded']);self.assertEqual(self.run.call_count,1)
        self.stopped.assert_not_called()

    def test_approval_and_disk_identity_failures_never_start(self):
        result=self.execute(execute=False)
        self.assertFalse(result['startup_attempted']);self.run.assert_not_called()
        self.disk.return_value=False
        result=self.execute()
        self.assertFalse(result['startup_attempted']);self.run.assert_not_called()

    def test_exception_and_cancellation_preserve_cleanup_and_redaction(self):
        self.ready.side_effect=KeyboardInterrupt()
        result=self.execute()
        self.assertEqual(result['code'],'LAB_ATTEMPT_CANCELLED')
        self.assertTrue(result['cleanup_verified']);self.tests.assert_not_called()

    def test_unexpected_start_failure_still_checks_partial_startup(self):
        self.run.side_effect=[RuntimeError('SYNTHETIC_SECRET'),control.ProcessResult('LAB_PROCESS_OK',True,0)]
        result=self.execute()
        self.assertEqual(result['code'],'LAB_ATTEMPT_FAILED')
        self.assertFalse(result['cleanup_verified']);self.tests.assert_not_called()
        self.assertEqual(result['cleanup_code'],'LAB_CONTROLLER_UNREAPED')
        self.assertNotIn('SYNTHETIC_SECRET',json.dumps(result))

    def test_failed_stop_is_not_retried_or_reported_successful(self):
        self.run.side_effect=[control.ProcessResult('LAB_PROCESS_OK',True,0),control.ProcessResult('LAB_PROCESS_TIMEOUT',False)]
        result=self.execute()
        self.assertEqual(result['cleanup_code'],'LAB_STOP_UNVERIFIED')
        self.assertFalse(result['succeeded']);self.assertEqual(self.run.call_count,2)

    def test_failed_tests_still_stop_and_cannot_become_success(self):
        self.tests.return_value=False
        result=self.execute()
        self.assertEqual(result['code'],'LAB_TESTS_FAILED')
        self.assertFalse(result['succeeded']);self.assertTrue(result['cleanup_verified'])
        self.tests.assert_called_once()

    def test_unreaped_start_controller_prevents_verified_cleanup_even_after_stop(self):
        self.run.side_effect=[control.ProcessResult('LAB_PROCESS_TIMEOUT',False),control.ProcessResult('LAB_PROCESS_OK',True,0)]
        result=self.execute()
        self.assertFalse(result['cleanup_verified'])
        self.assertEqual(result['cleanup_code'],'LAB_CONTROLLER_UNREAPED')
        self.assertFalse(result['succeeded'])

    def test_persistent_attempt_claim_prevents_second_start(self):
        self.execute()
        self.run.reset_mock();self.disk.reset_mock()
        result=self.execute()
        self.assertFalse(result['startup_attempted']);self.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
