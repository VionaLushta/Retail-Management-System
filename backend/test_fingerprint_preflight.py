"""Offline only: synthetic rows and isolated workers which never connect."""
import ast
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import psycopg

from . import fingerprint_preflight as fp


def progress(stage, table='none', batch=0, rows=0):
    return dict(stage=stage, table=table, batch=batch, rows=rows, elapsed_ms=0,
                coordinator_connection_attempted=True,
                provisioning_tool_connection_attempted=False, completed=stage == 'completed')


def synthetic_worker(pipe, cancelled, config):
    """Spawn-safe process fixture: no psycopg or protected artifact access."""
    mode = config['mode']
    if mode == 'crash':
        pipe.close()
        return
    pipe.send(('progress', progress('connect_before')))
    if mode == 'malformed':
        pipe.send(('progress', dict(progress('connect_after'), password='DO_NOT_LOG')))
        return
    pipe.send(('progress', progress('connect_after')))
    if mode in {'hang', 'hash_hang', 'cooperate', 'late_success'}:
        pipe.send(('progress', progress('table_before', fp.TABLES[0])))
        pipe.send(('progress', progress('fetch_before', fp.TABLES[0], 1)))
        if mode == 'hash_hang':
            pipe.send(('progress', progress('fetch_after', fp.TABLES[0], 1)))
            pipe.send(('progress', progress('hash_before', fp.TABLES[0], 1)))
        while not cancelled.is_set():
            time.sleep(.01)
        if mode in {'hang', 'hash_hang'}:
            while True:
                time.sleep(.1)
        pipe.send(('cleanup', {'connection_closed': True}))
        if mode == 'late_success':
            pipe.send(('result', {t: dict(n=0, digest='0'*64) for t in fp.TABLES}))
        pipe.close()
        return
    for table in fp.TABLES:
        pipe.send(('progress', progress('table_before', table)))
        for stage in ('fetch_before', 'fetch_after', 'hash_before', 'hash_after', 'table_after'):
            pipe.send(('progress', progress(stage, table, 1)))
    pipe.send(('cleanup', {'connection_closed': mode != 'unclosed'}))
    pipe.send(('progress', progress('completed')))
    pipe.send(('result', {t: dict(n=0, digest='0'*64) for t in fp.TABLES}))
    pipe.close()


class ScanDB:
    def __init__(self, fail=None):
        self.statements = []
        self.fail = fail
        self.next_rows = []
    def execute(self, query):
        text = query if isinstance(query, str) else query.as_string()
        self.statements.append(text)
        if text.startswith('DECLARE'):
            row = {'id': 1, 'value': 'synthetic'}
            self.next_rows = [[dict(row, __fingerprint_json='{"id":1,"value":"synthetic"}')], []]
        if text.startswith('FETCH') and self.fail:
            raise self.fail
        return self
    def fetchall(self):
        return self.next_rows.pop(0)


class FingerprintScanTests(unittest.TestCase):
    def setUp(self):
        self.driver = patch.object(psycopg, 'connect', side_effect=AssertionError('Live DB forbidden'))
        self.driver.start(); self.addCleanup(self.driver.stop)
        row = (json.dumps({'id': 1, 'value': 'synthetic'}, ensure_ascii=False,
                          sort_keys=True, separators=(',', ':'))+'\n').encode()
        self.original = {'counts': {t: 1 for t in fp.TABLES},
                         'fingerprints': {t: hashlib.sha256(row).hexdigest() for t in fp.TABLES}}
    def test_one_stream_preserves_both_exact_digest_algorithms(self):
        db = ScanDB(); events = []
        result = fp.scan(db, self.original, lambda *x: events.append(x), threading.Event())
        server_text = '{"id":1,"value":"synthetic"}'
        expected = hashlib.sha256(hashlib.sha256(server_text.encode()).hexdigest().encode()).hexdigest()
        self.assertTrue(all(v == dict(n=1, digest=expected) for v in result.values()))
        self.assertEqual(sum(q.startswith('DECLARE') for q in db.statements), len(fp.TABLES))
        self.assertEqual(sum(q.startswith('FETCH') for q in db.statements), len(fp.TABLES)*2)
        tracker = fp.ProgressTracker()
        tracker.accept(progress('connect_before')); tracker.accept(progress('connect_after'))
        for stage, table, batch, rows in events:
            tracker.accept(progress(stage, table, batch, rows))
        tracker.accept(progress('completed'))
        self.assertEqual(tracker.tables, list(fp.TABLES))
        self.assertNotIn('synthetic', json.dumps(events))
    def test_mismatch_never_marks_table_complete(self):
        self.original['fingerprints'][fp.TABLES[0]] = '0'*64
        events = []
        with self.assertRaises(fp.PreflightError):
            fp.scan(ScanDB(), self.original, lambda *x: events.append(x), threading.Event())
        self.assertNotIn('table_after', [x[0] for x in events])
    def test_fetch_timeout_and_transport_failure_propagate_without_retry(self):
        for error in (psycopg.errors.QueryCanceled('DO_NOT_LOG'), psycopg.OperationalError('DO_NOT_LOG')):
            db = ScanDB(error); events = []
            with self.assertRaises(type(error)):
                fp.scan(db, self.original, lambda *x: events.append(x), threading.Event())
            self.assertEqual(sum(q.startswith('FETCH') for q in db.statements), 1)
            self.assertEqual(events[-1][0], 'fetch_before')
    def test_local_hash_cancellation_is_observed(self):
        cancel = threading.Event(); events = []
        def emit(*event):
            events.append(event)
            if event[0] == 'hash_before': cancel.set()
        with self.assertRaises(fp.PreflightError):
            fp.scan(ScanDB(), self.original, emit, cancel)
        self.assertEqual(events[-1][0], 'hash_before')
    def test_batch_limit_fails_closed(self):
        with patch.object(fp, 'MAX_BATCHES', 1), self.assertRaises(fp.PreflightError):
            fp.scan(ScanDB(), self.original, lambda *x: None, threading.Event())
    def test_final_business_fingerprints_still_compared(self):
        baseline = fp.scan(ScanDB(), self.original, lambda *x: None, threading.Event())
        fp.scan(ScanDB(), None, lambda *x: None, threading.Event(), expected=baseline)
        baseline[fp.TABLES[0]]['digest'] = '0'*64
        with self.assertRaises(fp.PreflightError):
            fp.scan(ScanDB(), None, lambda *x: None, threading.Event(), expected=baseline)
    def test_progress_rejects_secrets_and_inconsistent_completion(self):
        with self.assertRaises(ValueError): fp.validate_progress(dict(progress('fetch_before'), error='DO_NOT_LOG'))
        with self.assertRaises(ValueError): fp.validate_progress(dict(progress('fetch_before'), completed=True))
        with self.assertRaises(ValueError): fp.validate_progress(dict(progress('connect_before'), batch=True))
        tracker = fp.ProgressTracker()
        tracker.accept(progress('connect_before')); tracker.accept(progress('connect_after'))
        with self.assertRaises(ValueError): tracker.accept(progress('completed'))


class SupervisorTests(unittest.TestCase):
    # The deadline includes spawning a fresh Python interpreter on Windows.
    # Leave enough time to reach the intended hang before asserting cleanup.
    def execute(self, mode, *, deadline=4, cancel=None):
        self.directory = tempfile.TemporaryDirectory(prefix='fingerprint-offline-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        return fp.run_preflight({'mode': mode}, self.root, deadline=deadline,
                                cancel_event=cancel, _target=synthetic_worker)
    def outcome(self): return json.loads((self.root/'outcome.json').read_text())
    def cleanup(self): return json.loads((self.root/'cleanup.json').read_text())
    def test_success_requires_full_progress_clean_exit_and_connection_close(self):
        self.assertEqual(set(self.execute('success')), set(fp.TABLES))
        self.assertEqual(self.outcome()['code'], 'PREFLIGHT_SUCCEEDED')
        self.assertTrue(self.cleanup()['connection_close_confirmed'])
        self.assertFalse(self.cleanup()['forced_termination'])
    def test_timeout_forces_unresponsive_worker_and_preserves_partial_progress(self):
        deadline = 4
        started = time.monotonic()
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
            self.execute('hang', deadline=deadline)
        # The real subprocess can reach all three bounded cleanup steps.
        # Allow for Windows scheduling and flushing the diagnostic files.
        cleanup_budget = fp.CANCEL_SECONDS + fp.TERMINATE_SECONDS + fp.KILL_SECONDS
        self.assertLess(time.monotonic() - started, deadline + cleanup_budget + 3)
        self.assertTrue(self.cleanup()['worker_stopped'])
        self.assertTrue(self.cleanup()['forced_termination'])
        self.assertFalse(self.cleanup()['connection_close_confirmed'])
        events = [json.loads(x) for x in (self.root/'progress.jsonl').read_text().splitlines()]
        self.assertEqual(events[-1]['stage'], 'fetch_before')
        self.assertFalse(self.outcome()['completed'])
    def test_cooperative_timeout_closes_connection_but_cannot_replace_failure(self):
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
            self.execute('cooperate')
        self.assertTrue(self.cleanup()['connection_close_confirmed'])
        self.assertFalse(self.cleanup()['forced_termination'])
        before = (self.root/'outcome.json').read_bytes()
        self.assertFalse(fp._publish_once(self.root/'outcome.json', {'code': 'PREFLIGHT_SUCCEEDED'}))
        self.assertEqual(before, (self.root/'outcome.json').read_bytes())
    def test_parent_deadline_also_covers_unresponsive_local_hashing(self):
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
            self.execute('hash_hang')
        events = [json.loads(x) for x in (self.root/'progress.jsonl').read_text().splitlines()]
        self.assertEqual(events[-1]['stage'], 'hash_before')
        self.assertTrue(self.cleanup()['forced_termination'])
    def test_parent_cancellation_is_not_a_retry(self):
        cancel = threading.Event()
        timer = threading.Timer(.7, cancel.set); timer.start(); self.addCleanup(timer.cancel)
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_CANCELLED'):
            self.execute('cooperate', cancel=cancel)
        self.assertTrue(self.cleanup()['worker_stopped'])
    def test_late_result_does_not_override_timeout(self):
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
            self.execute('late_success')
        self.assertEqual(self.outcome()['code'], 'PREFLIGHT_TIMEOUT')
    def test_lost_worker_is_unknown_connection_attempt_not_false(self):
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_WORKER_LOST'):
            self.execute('crash')
        self.assertIsNone(self.outcome()['coordinator_connection_attempted'])
        self.assertIs(self.outcome()['provisioning_tool_connection_attempted'], False)
    def test_invalid_diagnostics_cannot_expose_untrusted_fields(self):
        with self.assertRaises(fp.PreflightError): self.execute('malformed')
        self.assertNotIn('DO_NOT_LOG', ''.join(p.read_text() for p in self.root.iterdir()))
        self.assertFalse(self.outcome()['completed'])
    def test_unconfirmed_cleanup_rejects_success(self):
        with self.assertRaises(fp.PreflightError): self.execute('unclosed')
        self.assertFalse(self.outcome()['completed'])
    def test_kill_escalation_is_bounded_and_cleanup_remains_unconfirmed(self):
        context = Mock(); process = context.Process.return_value
        receive = Mock(); send = Mock(); context.Pipe.return_value = (receive, send)
        receive.recv.side_effect = EOFError()
        process.is_alive.side_effect = [True, True, False]
        process.terminate.side_effect = OSError('DO_NOT_LOG')
        cancel = threading.Event(); cancel.set()
        with tempfile.TemporaryDirectory(prefix='fingerprint-kill-test-') as directory:
            with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_CANCELLED'):
                fp.run_preflight({}, directory, cancel_event=cancel, _context=context)
            process.terminate.assert_called_once(); process.kill.assert_called_once()
            self.assertEqual([x.args for x in process.join.call_args_list],
                             [(fp.CANCEL_SECONDS,), (fp.TERMINATE_SECONDS,), (fp.KILL_SECONDS,)])
            cleanup = json.loads((Path(directory)/'cleanup.json').read_text())
            self.assertTrue(cleanup['kill_requested']); self.assertTrue(cleanup['worker_stopped'])
            self.assertTrue(cleanup['cleanup_error'])
            self.assertFalse(cleanup['connection_close_confirmed'])
    def test_keyboard_interrupt_still_stops_worker(self):
        context = Mock(); process = context.Process.return_value
        receive = Mock(); send = Mock(); context.Pipe.return_value = (receive, send)
        receive.recv.side_effect = EOFError()
        process.is_alive.return_value = False
        with tempfile.TemporaryDirectory(prefix='fingerprint-interrupt-test-') as directory, \
                patch.object(fp, '_next_message', side_effect=KeyboardInterrupt()):
            with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_CANCELLED'):
                fp.run_preflight({}, directory, _context=context)
            process.join.assert_called_once_with(fp.CANCEL_SECONDS)
            process.close.assert_called_once()
            self.assertEqual(json.loads((Path(directory)/'outcome.json').read_text())['code'], 'PREFLIGHT_CANCELLED')
    def test_diagnostic_write_failure_cannot_leave_worker_running(self):
        context = Mock(); process = context.Process.return_value
        receive = Mock(); send = Mock(); context.Pipe.return_value = (receive, send)
        receive.recv.side_effect = EOFError(); process.is_alive.return_value = False
        with tempfile.TemporaryDirectory(prefix='fingerprint-disk-test-') as directory, \
                patch.object(fp, '_publish_once', side_effect=OSError('DO_NOT_LOG')):
            with self.assertRaises(OSError): fp.run_preflight({}, directory, _context=context)
            context.Event.return_value.set.assert_called_once()
            self.assertTrue(process.join.called)
    def test_incomplete_pipe_read_cannot_block_parent_deadline(self):
        context = Mock(); process = context.Process.return_value
        receive = Mock(); send = Mock(); context.Pipe.return_value = (receive, send)
        released = threading.Event()
        def stalled_read():
            released.wait(2)
            raise EOFError()
        receive.recv.side_effect = stalled_read
        receive.close.side_effect = released.set
        process.is_alive.return_value = False
        with tempfile.TemporaryDirectory(prefix='fingerprint-pipe-test-') as directory:
            started = time.monotonic()
            with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
                fp.run_preflight({}, directory, deadline=.05, _context=context)
            self.assertLess(time.monotonic()-started, 1)


class WorkerCleanupTests(unittest.TestCase):
    def test_worker_timeout_and_interrupt_close_connection_and_redact(self):
        from . import bootstrap_neon_admin as tool
        for error in (psycopg.errors.QueryCanceled('DO_NOT_LOG'), KeyboardInterrupt()):
            db = Mock(); db.pgconn.ssl_in_use = True; db.closed = True
            db.execute.side_effect = error
            pipe = Mock(); config = {'connection': dict(host='synthetic', port=5432, dbname='neondb',
                user='neondb_owner', sslmode='verify-full', sslrootcert='synthetic-ca', passfile='synthetic-pass')}
            with patch.object(tool, 'ENDPOINT_SHA256', hashlib.sha256(b'synthetic').hexdigest()), \
                    patch.object(tool, 'CA_SHA256', hashlib.sha256(b'ca').hexdigest()), \
                    patch.object(Path, 'read_bytes', return_value=b'ca'), \
                    patch.object(psycopg, 'connect', return_value=db) as driver:
                fp._worker(pipe, threading.Event(), config)
            db.close.assert_called_once()
            self.assertIn(('cleanup', {'connection_closed': True}), [x.args[0] for x in pipe.send.call_args_list])
            self.assertNotIn('DO_NOT_LOG', str(pipe.send.call_args_list))
            self.assertEqual(driver.call_args.kwargs['connect_timeout'], 10)
            self.assertEqual(driver.call_args.kwargs['options'], fp.OPTIONS)
    def test_failed_connection_close_is_reported_separately(self):
        from . import bootstrap_neon_admin as tool
        db = Mock(); db.pgconn.ssl_in_use = True
        db.execute.side_effect = psycopg.OperationalError('DO_NOT_LOG')
        db.close.side_effect = RuntimeError('DO_NOT_LOG')
        config = {'connection': dict(host='synthetic', port=5432, dbname='neondb',
            user='neondb_owner', sslmode='verify-full', sslrootcert='ca', passfile='pass')}
        pipe = Mock()
        with patch.object(tool, 'ENDPOINT_SHA256', hashlib.sha256(b'synthetic').hexdigest()), \
                patch.object(tool, 'CA_SHA256', hashlib.sha256(b'ca').hexdigest()), \
                patch.object(Path, 'read_bytes', return_value=b'ca'), \
                patch.object(psycopg, 'connect', return_value=db):
            fp._worker(pipe, threading.Event(), config)
        messages = [x.args[0] for x in pipe.send.call_args_list]
        self.assertIn(('cleanup', {'connection_closed': False}), messages)
        self.assertNotIn('result', [m[0] for m in messages])
        self.assertNotIn('DO_NOT_LOG', str(messages))
    def test_worker_wrapper_suppresses_unexpected_traceback(self):
        with patch.object(fp, '_worker', side_effect=RuntimeError('DO_NOT_LOG')):
            fp.worker(None, None, None)
    def test_coordinator_import_does_not_connect_or_read_credentials(self):
        import importlib.util
        for name in ('neon_admin_coordinator', 'neon_admin_operator_console'):
            path = Path(__file__).resolve().parents[1]/'tools'/f'{name}.py'
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            with patch.object(psycopg, 'connect', side_effect=AssertionError('Live DB forbidden')), \
                    patch.object(Path, 'read_bytes', side_effect=AssertionError('Credential read forbidden')):
                spec.loader.exec_module(module)
    def test_role_and_activation_gates_follow_required_preflight(self):
        source = (Path(__file__).resolve().parents[1]/'tools/neon_admin_coordinator.py').read_text()
        ast.parse(source)
        self.assertLess(source.index('before_data=fingerprints(db)'), source.index('full_preflight_completed=True'))
        for phase in ("phase='single approved role recreation'", "phase='activation preflight'"):
            tail = source[source.index(phase):]
            self.assertIn('if not full_preflight_completed:raise RuntimeError', tail.splitlines()[1])
        self.assertIn('current_data=fingerprints(db,expected=before_data)', source)
    def test_actual_coordinator_block_cannot_create_role_after_preflight_timeout(self):
        source = (Path(__file__).resolve().parents[1]/'tools/neon_admin_coordinator.py').read_text()
        main = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        outer = next(n for n in main.body if isinstance(n, ast.Try))
        guarded = next(n for n in outer.body if isinstance(n, ast.Try))
        db = Mock()
        namespace = dict(db=db, preflight=Mock(), audit_runtime=Mock(), roles=Mock(return_value=[]),
                         memberships=Mock(return_value=[]), acl_state=Mock(return_value=[]),
                         schema_state=Mock(return_value=[]), full_preflight_completed=False,
                         fingerprints=Mock(side_effect=fp.PreflightError('PREFLIGHT_TIMEOUT')))
        unit = ast.Module(body=[guarded], type_ignores=[])
        with self.assertRaisesRegex(fp.PreflightError, 'PREFLIGHT_TIMEOUT'):
            exec(compile(unit, '<reviewed-coordinator-gate>', 'exec'), namespace)
        db.close.assert_called_once()
        self.assertFalse(namespace['full_preflight_completed'])
        self.assertEqual([x.args[0] for x in db.execute.call_args_list],
                         ['BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY'])


if __name__ == '__main__':
    unittest.main()
