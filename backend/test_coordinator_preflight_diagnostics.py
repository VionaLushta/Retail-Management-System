"""Synthetic preflight diagnostics; real connections are blocked."""
import ast
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import psycopg
from tools.neon_admin_coordinator import (CoordinatorPreflightError, PreflightDiagnostics, PREFLIGHT_STAGES)


class PreflightDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.driver = self.enterContext(patch.object(psycopg, 'connect', side_effect=AssertionError('Real DB forbidden')))
        source = Path(__file__).resolve().parents[1]/'tools/neon_admin_coordinator.py'
        self.main = next(n for n in ast.parse(source.read_text()).body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        self.defs = {n.name:n for n in self.main.body if isinstance(n, ast.FunctionDef)}

    def test_every_code_has_unique_stage_and_rejects_without_values(self):
        self.assertEqual(len(PREFLIGHT_STAGES), len(set(PREFLIGHT_STAGES.values())))
        for code, stage in PREFLIGHT_STAGES.items():
            state = PreflightDiagnostics()
            for predicate in (lambda: False, Mock(side_effect=RuntimeError('SYNTHETIC_SECRET'))):
                with self.assertRaises(CoordinatorPreflightError) as caught:
                    state.check(code, predicate)
                self.assertEqual((caught.exception.code, caught.exception.stage), (code, stage))
                encoded = json.dumps(state.record())
                self.assertNotIn('SYNTHETIC_SECRET', encoded)
                self.assertEqual(str(caught.exception), code)
                self.assertIs(state.record()['coordinator_connection_attempted'], False)
                self.assertIs(state.record()['coordinator_connection_established'], False)
        with self.assertRaises(ValueError) as caught:
            CoordinatorPreflightError('SYNTHETIC_SECRET')
        self.assertNotIn('SYNTHETIC_SECRET', str(caught.exception))

    def test_every_check_is_wired_to_the_allowlist(self):
        calls = [n for n in ast.walk(self.main) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                 and n.func.value.id == 'diagnostics' and n.func.attr == 'check']
        self.assertEqual({n.args[0].value for n in calls}, set(PREFLIGHT_STAGES)-{'PREFLIGHT_CONNECT_FAILED'})
        for name in ('connect_owner','preflight','audit_runtime'):
            self.assertFalse(any(isinstance(n, ast.Assert) for n in ast.walk(self.defs[name])))

    def test_each_readonly_rejection_stops_actual_gate_before_role_creation(self):
        outer = next(n for n in self.main.body if isinstance(n, ast.Try))
        guarded = next(n for n in outer.body if isinstance(n, ast.Try))
        codes = [n.args[0].value for name in ('preflight','audit_runtime')
                 for n in ast.walk(self.defs[name]) if isinstance(n,ast.Call)
                 and isinstance(n.func,ast.Attribute) and n.func.attr=='check']
        for code in codes:
            state=PreflightDiagnostics(); original=state.check
            def reject(selected, predicate):
                return original(selected, lambda: selected != code)
            state.check=reject
            db=Mock()
            ns=dict(diagnostics=state,db=db,preflight=None,audit_runtime=None,print=Mock(),
                    roles=Mock(),memberships=Mock(),acl_state=Mock(),db_acl=Mock(),schema_state=Mock(),
                    fingerprints=Mock(),full_preflight_completed=False)
            exec(compile(ast.Module(body=[self.defs['preflight'],self.defs['audit_runtime']],type_ignores=[]),'<actual-preflight>','exec'),ns)
            with self.subTest(code=code), self.assertRaises(CoordinatorPreflightError) as caught:
                exec(compile(ast.Module(body=[guarded],type_ignores=[]),'<actual-role-gate>','exec'),ns)
            self.assertEqual(caught.exception.code,code)
            self.assertFalse(ns['full_preflight_completed'])
            ns['fingerprints'].assert_not_called()
            db.close.assert_called_once()
            self.assertFalse(any('CREATE ROLE' in str(c.args[0]) or 'ALTER ROLE' in str(c.args[0]) for c in db.execute.call_args_list))

    def connect_fixture(self, *, fail=False, tls=True, identity=True):
        state=PreflightDiagnostics();db=Mock();db.pgconn.ssl_in_use=tls
        db.info.host='synthetic';db.info.port=5432
        db.execute.return_value.fetchone.return_value={'yes':identity}
        driver=Mock(side_effect=RuntimeError('SYNTHETIC_SECRET')) if fail else Mock(return_value=db)
        ns=dict(diagnostics=state,os=os,service=Path('synthetic-service'),ca=Path('synthetic-ca'),
                patch=patch,psycopg=Mock(connect=driver),s={'host':'synthetic'},dict_row=None,
                PREFLIGHT_STAGES=PREFLIGHT_STAGES,CoordinatorPreflightError=CoordinatorPreflightError)
        exec(compile(ast.Module(body=[self.defs['connect_owner']],type_ignores=[]),'<actual-handshake>','exec'),ns)
        return ns['connect_owner'],state,db,driver

    def test_connection_flags_distinguish_handshake_failure_and_established_rejection(self):
        for failure,expected in (('connect','PREFLIGHT_CONNECT_FAILED'),('tls','PREFLIGHT_CONNECTION_TLS_REJECTED'),('identity','PREFLIGHT_CONNECTION_IDENTITY_REJECTED')):
            connect,state,db,driver=self.connect_fixture(fail=failure=='connect',tls=failure!='tls',identity=failure!='identity')
            with self.assertRaises(CoordinatorPreflightError) as caught:connect()
            self.assertEqual(caught.exception.code,expected)
            self.assertIs(state.connection_attempted,True)
            self.assertIs(state.connection_established,failure!='connect')
            driver.assert_called_once()
            if failure!='connect':db.close.assert_called_once()
            self.assertNotIn('SYNTHETIC_SECRET',json.dumps(state.record()))

    def test_identity_and_version_are_separate_and_version_remains_exact(self):
        calls=[n for n in ast.walk(self.defs['preflight']) if isinstance(n,ast.Call)
               and isinstance(n.func,ast.Attribute) and n.func.attr=='check']
        checks={n.args[0].value:n for n in calls}
        identity=ast.unparse(checks['PREFLIGHT_DATABASE_IDENTITY_REJECTED'])
        version=ast.unparse(checks['PREFLIGHT_SERVER_VERSION_REJECTED'])
        self.assertNotIn('server_version_num',identity)
        self.assertIn("180006",version)
        for code in ('PREFLIGHT_DATABASE_IDENTITY_REJECTED','PREFLIGHT_SERVER_VERSION_REJECTED'):
            db=Mock();db.execute.return_value.fetchone.return_value={'yes':False}
            ns=dict(db=db,diagnostics=PreflightDiagnostics())
            with self.assertRaises(CoordinatorPreflightError) as caught:
                exec(compile(ast.fix_missing_locations(ast.Module(body=[ast.Expr(value=checks[code])],type_ignores=[])),'<actual-check>','exec'),ns)
            self.assertEqual(caught.exception.code,code)


if __name__ == '__main__':
    unittest.main()
