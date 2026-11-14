"""Execute actual coordinator finalization in a local scope with synthetic DBs only."""
import ast
import copy
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import psycopg


class CoordinatorReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg, 'connect', side_effect=AssertionError('Live DB forbidden')))
        self.fresh()

    def fresh(self):
        source = Path(__file__).resolve().parents[1]/'tools/neon_admin_coordinator.py'
        main = next(n for n in ast.parse(source.read_text()).body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        outer = next(n for n in main.body if isinstance(n, ast.Try))
        self.finalization = outer.finalbody[:2]
        self.result_assignment = next(n for n in outer.finalbody if isinstance(n, ast.Assign)
                                      and isinstance(n.targets[0], ast.Subscript)
                                      and isinstance(n.targets[0].slice, ast.Constant)
                                      and n.targets[0].slice.value == 'workflow_succeeded')
        self.return_node = next(n for n in main.body if isinstance(n, ast.Return))
        self.data = {t: {'n': 0, 'digest': '0'*64} for t in ('users', 'products')}
        self.schema = [[] for _ in range(9)]
        self.summary = dict(retirement_succeeded=False, account_commit_acknowledged=False,
                            final_verification_attempted=False, final_verification_succeeded=False,
                            workflow_succeeded=False, protected_files_unchanged=True,
                            application_source_unchanged=True, git_diff_status_unchanged=True)
        self.aggregate = dict(users_count=1, expected_accounts=1)
        self.db = Mock()
        self.db.execute.side_effect = self.execute
        self.runtime = dict(rolsuper=False)
        self.access = [dict(relname=t, sel=True, writes=False, column_writes=False)
                       for t in ('users','customers','products','invoices','invoice_items')]
        self.env = dict(summary=self.summary, retirement_required=True, full_preflight_completed=True,
                        before_data=self.data, before_schema=self.schema, tool_code=0, role='synthetic_bootstrap',
                        before_roles=[], before_members=[], before_acls=[], boot_oid=99, keys=self.data,
                        expected=set(), connect_owner=Mock(return_value=self.db), retire=Mock(),
                        fingerprints=Mock(return_value=copy.deepcopy(self.data)), schema_state=Mock(return_value=self.schema),
                        roles=Mock(return_value=[]), memberships=Mock(return_value=[]),
                        acl_state=Mock(return_value=[]), db_acl=Mock(return_value=set()), audit_runtime=Mock(), print=Mock())

    def execute(self, query, params=None):
        cursor = Mock()
        if 'AS users_count' in query: cursor.fetchone.return_value = self.aggregate
        elif 'AS present' in query: cursor.fetchone.return_value = dict(present=False)
        elif 'SELECT rolsuper' in query: cursor.fetchone.return_value = self.runtime
        elif 'WITH t AS MATERIALIZED' in query: cursor.fetchall.return_value = self.access
        return cursor

    def run_finalization(self, error=None):
        # Compile the real branches into a FUNCTION: module-scope execution would hide the original bug.
        body = [ast.Pass()] if error is None else [ast.Raise(exc=ast.Name(id='injected', ctx=ast.Load()))]
        handler = ast.ExceptHandler(type=ast.Tuple(elts=[ast.Name(id='Exception', ctx=ast.Load()),
                   ast.Name(id='KeyboardInterrupt', ctx=ast.Load())], ctx=ast.Load()), name=None,
                   body=[ast.Assign(targets=[ast.Subscript(value=ast.Name(id='summary', ctx=ast.Load()),
                         slice=ast.Constant(value='stopped_phase'), ctx=ast.Store())], value=ast.Constant(value='synthetic'))])
        flow = ast.Try(body=body, handlers=[handler], orelse=[], finalbody=self.finalization)
        args = list(self.env) + ['injected']
        fn = ast.FunctionDef(name='exercise', args=ast.arguments(posonlyargs=[],
             args=[ast.arg(arg=name) for name in args], kwonlyargs=[], kw_defaults=[], defaults=[]),
             body=[flow, self.result_assignment, self.return_node], decorator_list=[])
        namespace = {}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), '<actual-coordinator-finalization>', 'exec'), namespace)
        return namespace['exercise'](**self.env, injected=error)

    def assert_checks_executed(self):
        for name in ('fingerprints','schema_state','roles','memberships','acl_state','db_acl','audit_runtime'):
            self.env[name].assert_called_once()
        self.env['fingerprints'].assert_called_once_with(self.db, expected=self.data)
        self.assertTrue(any('AS users_count' in c.args[0] for c in self.db.execute.call_args_list))
        self.db.close.assert_called_once()

    def test_success_reconciles_account_fingerprints_and_all_grants_in_local_scope(self):
        self.assertEqual(self.run_finalization(), 0)
        self.assert_checks_executed()
        self.assertTrue(self.summary['final_verification_succeeded'])
        self.assertTrue(self.summary['workflow_succeeded'])
        self.env['retire'].assert_called_once()

    def test_missing_baseline_skips_final_connection_and_cannot_succeed(self):
        self.env.update(full_preflight_completed=False, before_data=None, retirement_required=False)
        self.assertEqual(self.run_finalization(RuntimeError()), 1)
        self.env['connect_owner'].assert_not_called()
        self.env['retire'].assert_not_called()
        self.assertFalse(self.summary['final_verification_attempted'])

    def test_failed_provisioning_still_retires_and_verifies(self):
        self.env['tool_code'] = 1
        self.aggregate.update(users_count=0, expected_accounts=0)
        self.assertEqual(self.run_finalization(), 1)
        self.assert_checks_executed()
        self.assertTrue(self.summary['final_verification_succeeded'])
        self.assertFalse(self.summary['account_commit_acknowledged'])

    def test_cancellation_and_unexpected_failure_still_retires_and_verifies(self):
        for error in (KeyboardInterrupt(), RuntimeError('DO_NOT_LOG')):
            with self.subTest(error=type(error).__name__):
                self.fresh()
                self.assertEqual(self.run_finalization(error), 1)
                self.assert_checks_executed()
                self.env['retire'].assert_called_once()
                self.assertNotIn('DO_NOT_LOG', str(self.summary))

    def test_verification_errors_are_non_success_and_connections_close(self):
        for error in (RuntimeError('DO_NOT_LOG'), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                self.fresh()
                self.env['fingerprints'].side_effect = error
                self.assertEqual(self.run_finalization(), 1)
                self.assertFalse(self.summary['final_verification_succeeded'])
                self.assertEqual(self.summary['verification_failure_class'], type(error).__name__)
                self.db.close.assert_called_once()
                self.env['retire'].assert_called_once()
                self.assertNotIn('DO_NOT_LOG', str(self.summary))

    def test_false_integrity_and_grant_checks_fail_closed(self):
        for name in ('schema_state','roles','memberships','acl_state','db_acl'):
            with self.subTest(check=name):
                self.fresh()
                self.env[name].return_value = ['synthetic_drift']
                self.assertEqual(self.run_finalization(), 1)
                self.assertFalse(self.summary['final_verification_succeeded'])
                self.assertFalse(self.summary['workflow_succeeded'])

    def test_retirement_failure_or_interrupt_does_not_skip_reconciliation(self):
        for error in (RuntimeError('DO_NOT_LOG'), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                self.fresh()
                self.env['retire'].side_effect = error
                self.assertEqual(self.run_finalization(), 1)
                self.env['fingerprints'].assert_called_once()
                self.env['audit_runtime'].assert_called_once()
                self.db.close.assert_called_once()
                self.assertFalse(self.summary['workflow_succeeded'])

    def test_connection_failure_and_invalid_completed_baseline_fail_closed(self):
        self.env['connect_owner'].side_effect = RuntimeError('DO_NOT_LOG')
        self.assertEqual(self.run_finalization(), 1)
        self.assertFalse(self.summary['final_verification_succeeded'])
        self.fresh()
        self.env['before_data'] = None
        self.assertEqual(self.run_finalization(), 1)
        self.env['connect_owner'].assert_not_called()


if __name__ == '__main__':
    unittest.main()
