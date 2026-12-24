"""Offline proposal tests, including proof that the active policy stays exact."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import psycopg

from tools.neon_admin_coordinator import CoordinatorPreflightError, PreflightDiagnostics
from tools.neon_version_policy_proposal import PROPOSED_SERVER_VERSIONS, proposed_version_supported


class VersionPolicyProposalTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(psycopg, 'connect', side_effect=AssertionError('Live DB forbidden')))
        self.root = Path(__file__).resolve().parents[1]

    def test_proposed_allowlist_accepts_only_the_two_review_candidates(self):
        self.assertEqual(PROPOSED_SERVER_VERSIONS, frozenset({'180006', '180007'}))
        for version in PROPOSED_SERVER_VERSIONS:
            self.assertTrue(proposed_version_supported(version))
        for version in ('180005', '180008', '180099', '170007', '190000', '1800070'):
            with self.subTest(version=version):
                self.assertFalse(proposed_version_supported(version))

    def test_proposed_policy_does_not_coerce_or_normalize_inputs(self):
        for value in (None, True, False, 180006, 180007, b'180007', ' 180007', '180007 ',
                      '18.7', '0180007', '', [], {}):
            self.assertFalse(proposed_version_supported(value))

    def test_active_coordinator_still_rejects_180007(self):
        tree = ast.parse((self.root/'tools/neon_admin_coordinator.py').read_text())
        call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and n.args
                    and isinstance(n.args[0], ast.Constant)
                    and n.args[0].value == 'PREFLIGHT_SERVER_VERSION_REJECTED')
        unit = ast.fix_missing_locations(ast.Module(body=[ast.Expr(value=call)], type_ignores=[]))
        code = compile(unit, '<unchanged-active-version-policy>', 'exec')
        sql = "SELECT current_setting('server_version_num')='180006' AS yes"
        for version in ('180006', '180007', '180008', '190000'):
            db = Mock()
            def execute(query):
                self.assertEqual(query, sql)
                result = Mock()
                result.fetchone.return_value = {'yes': version == '180006'}
                return result
            db.execute.side_effect = execute
            namespace = dict(db=db, diagnostics=PreflightDiagnostics())
            if version == '180006':
                exec(code, namespace)
            else:
                with self.assertRaises(CoordinatorPreflightError) as caught:
                    exec(code, namespace)
                self.assertEqual(caught.exception.code, 'PREFLIGHT_SERVER_VERSION_REJECTED')

    def test_proposal_has_no_production_import_or_call_site(self):
        for folder in ('tools', 'backend'):
            for path in (self.root/folder).glob('*.py'):
                if path.name.startswith('test_') or path.name == 'neon_version_policy_proposal.py':
                    continue
                source = path.read_text(encoding='utf-8')
                self.assertNotIn('neon_version_policy_proposal', source, str(path))
                self.assertNotIn('proposed_version_supported', source, str(path))
                self.assertNotIn('PROPOSED_SERVER_VERSIONS', source, str(path))


if __name__ == '__main__':
    unittest.main()
