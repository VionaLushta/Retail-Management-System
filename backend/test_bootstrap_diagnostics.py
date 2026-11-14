"""Full CLI and coordinator diagnostics: synthetic data and blocked DB driver."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import psycopg

from . import bootstrap_neon_admin as bootstrap
from .bootstrap_diagnostics import (BootstrapDiagnostics, diagnostic_destination,
                                    validate_record, write_diagnostic, write_outcome_once)
from .test_neon_bootstrap import (APP_PASSWORD, DB_PASSWORD, ENCODED, FixtureConnection,
                                  OfflineCase, target)


class FullCLIDiagnosticsTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {'RETAIL_BOOTSTRAP_DIAGNOSTIC_PATH': ''}))
        self.profile = self.enterContext(patch.object(bootstrap, 'load_profile', return_value=target()))
        self.enterContext(patch.object(bootstrap, 'hash_password', return_value=ENCODED))
        self.verifier = self.enterContext(patch.object(bootstrap, 'verify_password', return_value=True))
        self.fresh()

    def fresh(self):
        self.connection = FixtureConnection()
        self.driver.reset_mock(); self.driver.side_effect = None; self.driver.return_value = self.connection
        self.answers = ['SYNTHETIC_FIRST', 'SYNTHETIC_LAST', 'synthetic-private@example.test', bootstrap.CONFIRMATION]
        self.passwords = [APP_PASSWORD, APP_PASSWORD]
        self.profile.side_effect = None; self.profile.return_value = target()
        self.verifier.return_value = True
        self.prompts = []

    def run_cli(self, *, stdin=True, stdout=True, hidden_error=None, input_error=None,
                arguments=None, diagnostic_path=None):
        def answer(prompt):
            self.prompts.append(prompt)
            if input_error is not None:
                raise input_error
            return self.answers.pop(0)
        with patch.object(bootstrap.sys.stdin, 'isatty', return_value=stdin), \
                patch('builtins.input', side_effect=answer), \
                patch.object(bootstrap, 'getpass', side_effect=hidden_error or self.passwords), \
                redirect_stdout(io.StringIO()) as stream, \
                patch.object(bootstrap.sys.stdout, 'isatty', return_value=stdout):
            # Actual main -> actual create_first_admin -> SQL fixture. Neither is mocked.
            code = bootstrap.run_cli(['--execute'] if arguments is None else arguments,
                                      diagnostic_path=diagnostic_path)
        output = stream.getvalue()
        self.last_output = output
        records = [line.removeprefix('BOOTSTRAP_DIAGNOSTIC ') for line in output.splitlines()
                   if line.startswith('BOOTSTRAP_DIAGNOSTIC ')]
        self.assertEqual(len(records), 1)
        record = validate_record(json.loads(records[0]))
        for value in (APP_PASSWORD, DB_PASSWORD, ENCODED, 'SYNTHETIC_FIRST', 'SYNTHETIC_LAST',
                      'synthetic-private@example.test'):
            self.assertNotIn(value, output)
        return code, record

    def test_field_specific_failures_are_redacted_and_never_connect(self):
        cases = [
            (0, '', 'FIRST_NAME_INVALID'),
            (0, ' SYNTHETIC_FIRST', 'FIRST_NAME_INVALID'),
            (1, 'x'*101, 'LAST_NAME_INVALID'),
            (1, 'SYNTHETIC_LAST\n', 'LAST_NAME_INVALID'),
            (2, ' invalid@example.test', 'EMAIL_INVALID'),
            (2, 'bad..local@example.test', 'EMAIL_INVALID'),
            (2, 'x'*65+'@example.test', 'EMAIL_INVALID'),
            (2, 'x@'+'a'*64+'.test', 'EMAIL_INVALID'),
            (3, 'short', 'PASSWORD_INVALID'),
            (3, 'x'*129, 'PASSWORD_INVALID'),
            (3, 'x'*12+'\n', 'PASSWORD_INVALID'),
            (3, 'x'*12+chr(127), 'PASSWORD_INVALID'),
            (3, 'x'*12+chr(0xD800), 'PASSWORD_INVALID'),
            (4, 'SYNTHETIC_MISMATCH', 'PASSWORD_CONFIRMATION_MISMATCH'),
            (3, DB_PASSWORD, 'PASSWORD_SEPARATION_REJECTED'),
        ]
        from .bootstrap_diagnostics import INPUT_GUIDANCE
        for field, value, expected in cases:
            self.fresh()
            if field < 3:
                self.answers[field] = value
            elif field == 3:
                self.passwords = [value, value]
            else:
                self.passwords[1] = value
            with self.subTest(category=expected):
                code, record = self.run_cli()
                self.assertEqual((code, record['code'], record['stage']), (1, expected, 'input_policy'))
                self.flags(record)
                self.driver.assert_not_called()
                self.assertIn(INPUT_GUIDANCE[expected], self.last_output)
                if value and len(value) > 100:
                    self.assertNotIn(value, self.last_output)
                self.assertNotIn('SYNTHETIC_MISMATCH', self.last_output)

    def test_validation_exception_text_is_never_displayed(self):
        from .bootstrap_admin import InputValidationError
        error = InputValidationError('EMAIL_INVALID')
        error.args = (DB_PASSWORD + ENCODED + 'SYNTHETIC_PRIVATE_VALUE',)
        with patch.object(bootstrap, 'validate_inputs', side_effect=error):
            code, record = self.run_cli()
        self.assertEqual((code, record['code']), (1, 'EMAIL_INVALID'))
        self.assertNotIn('SYNTHETIC_PRIVATE_VALUE', self.last_output)
        self.flags(record)
        self.driver.assert_not_called()

    def test_shared_validator_boundaries_and_allowlist(self):
        from .bootstrap_admin import InputValidationError, validate_inputs
        from .bootstrap_diagnostics import INPUT_GUIDANCE
        for password in ('x'*12, 'x'*128, chr(0x1F600)*128, ' '*12):
            validate_inputs('x'*100, 'y'*100, 'Case+tag@Example.test', password, password)
        for field in (0, 1):
            for invalid in (None, '', ' x', 'x ', 'x'*101, 'x\n', 'x'+chr(127)):
                args = ['Synthetic', 'Operator', 'synthetic@example.test', APP_PASSWORD, APP_PASSWORD]
                args[field] = invalid
                with self.assertRaises(InputValidationError) as caught:
                    validate_inputs(*args)
                self.assertEqual(caught.exception.code, ('FIRST_NAME_INVALID', 'LAST_NAME_INVALID')[field])
        with self.assertRaises(ValueError) as caught:
            InputValidationError(DB_PASSWORD)
        self.assertNotIn(DB_PASSWORD, str(caught.exception))
        record = BootstrapDiagnostics(stage='input_policy').record()
        for code in INPUT_GUIDANCE:
            self.assertEqual(validate_record(dict(record, code=code))['code'], code)
            with self.assertRaises(ValueError):
                validate_record(dict(record, code=code, connection_attempted=True))
            with self.assertRaises(ValueError):
                validate_record(dict(record, code=code, stage='db_connect'))

    def flags(self, record, connection=False, insert=False, commit=False, acknowledged=False):
        self.assertEqual([record[k] for k in ('connection_attempted', 'insert_attempted',
                                              'commit_attempted', 'commit_acknowledged')],
                         [connection, insert, commit, acknowledged])

    def test_valid_cli_exercises_actual_insert_commit_and_exact_confirmation_prompt(self):
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (0, 'BOOTSTRAP_SUCCEEDED', 'completed'))
        self.flags(record, True, True, True, True)
        self.assertEqual(self.prompts[-1], 'Type ' + bootstrap.CONFIRMATION + ' to confirm: ')
        self.assertEqual(sum(q.startswith('INSERT') for q, _ in self.connection.statements), 1)
        self.assertEqual(self.connection.commit_calls, 1)

    def test_confirmation_variants_fail_before_connect(self):
        for value in ('', ' ' + bootstrap.CONFIRMATION, bootstrap.CONFIRMATION + ' ',
                      '"' + bootstrap.CONFIRMATION + '"', bootstrap.CONFIRMATION.lower(),
                      'Type ' + bootstrap.CONFIRMATION + ' to confirm: '):
            with self.subTest(variant=len(value)):
                self.fresh(); self.answers[-1] = value
                code, record = self.run_cli()
                self.assertEqual((code, record['code'], record['stage']), (1, 'CONFIRMATION_REJECTED', 'confirmation'))
                self.flags(record); self.driver.assert_not_called()

    def test_name_email_password_policy_and_confirmation_failures_have_no_connection(self):
        for scenario in ('name', 'email', 'short', 'long', 'control', 'surrogate', 'mismatch', 'reuse'):
            self.fresh()
            if scenario == 'name': self.answers[0] = ' trailing '
            if scenario == 'email': self.answers[2] = 'invalid'
            if scenario == 'short': self.passwords = ['short'] * 2
            if scenario == 'long': self.passwords = ['x' * 129] * 2
            if scenario == 'control': self.passwords = [APP_PASSWORD + '\n'] * 2
            if scenario == 'surrogate': self.passwords = ['x' * 12 + '\ud800'] * 2
            if scenario == 'mismatch': self.passwords[1] = 'Different-Synthetic-Password!'
            if scenario == 'reuse': self.passwords = [DB_PASSWORD] * 2
            with self.subTest(scenario=scenario):
                code, record = self.run_cli()
                expected = {'name': 'FIRST_NAME_INVALID', 'email': 'EMAIL_INVALID',
                            'mismatch': 'PASSWORD_CONFIRMATION_MISMATCH',
                            'reuse': 'PASSWORD_SEPARATION_REJECTED'}.get(scenario, 'PASSWORD_INVALID')
                self.assertEqual((code, record['code'], record['stage']), (1, expected, 'input_policy'))
                self.flags(record); self.driver.assert_not_called()

    def test_execution_and_terminal_gates_remain_active(self):
        for args, stdin, stdout, expected in (([], True, True, 'EXECUTION_REJECTED'),
                (['--password', DB_PASSWORD], True, True, 'EXECUTION_REJECTED'),
                (['--execute'], False, True, 'TERMINAL_REQUIRED'),
                (['--execute'], True, False, 'TERMINAL_REQUIRED')):
            self.fresh()
            with self.subTest(expected=expected):
                code, record = self.run_cli(arguments=args, stdin=stdin, stdout=stdout)
                self.assertEqual((code, record['code']), (1, expected))
                self.flags(record); self.driver.assert_not_called()

    def test_eof_cancel_and_getpass_fallback_are_distinct_and_redacted(self):
        for exception, expected in ((EOFError(DB_PASSWORD), 'INPUT_INTERRUPTED'),
                                    (KeyboardInterrupt(), 'OPERATOR_CANCELLED')):
            self.fresh()
            code, record = self.run_cli(input_error=exception)
            self.assertEqual((code, record['code']), (1, expected)); self.flags(record)
        self.fresh()
        code, record = self.run_cli(hidden_error=bootstrap.GetPassWarning(DB_PASSWORD))
        self.assertEqual((code, record['code'], record['stage']), (1, 'SECURE_INPUT_UNAVAILABLE', 'password_input'))
        self.flags(record); self.driver.assert_not_called()

    def test_profile_and_revalidated_target_codes(self):
        self.profile.side_effect = bootstrap.NeonBootstrapError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'PROFILE_REJECTED', 'protected_profile'))
        self.flags(record)
        self.fresh(); self.profile.return_value = dict(target(), user='retail_api_readonly')
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'TARGET_REJECTED', 'target_validation'))
        self.flags(record); self.driver.assert_not_called()

    def test_hash_check_and_unexpected_exception_codes(self):
        with patch.object(bootstrap, 'hash_password', return_value='unsafe'):
            code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'PASSWORD_HASH_FAILED', 'password_hash'))
        self.flags(record)
        self.fresh()
        with patch.object(bootstrap, 'hash_password', side_effect=RuntimeError(DB_PASSWORD)):
            code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'UNEXPECTED_FAILURE', 'password_hash'))
        self.flags(record); self.driver.assert_not_called()

    def test_connect_attempt_flag_is_true_even_when_authentication_fails(self):
        self.driver.side_effect = psycopg.errors.InvalidPassword(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'DB_CONNECT_FAILED', 'db_connect'))
        self.flags(record, True); self.assertEqual(self.driver.call_count, 1)

    def test_identity_privileges_schema_and_nonempty_users_are_distinct(self):
        for failure, expected, stage in (('identity', 'DB_IDENTITY_REJECTED', 'readonly_identity'),
                ('privileges', 'PRIVILEGE_CHECK_FAILED', 'readonly_privileges'),
                ('schema', 'SCHEMA_CHECK_FAILED', 'readonly_schema'),
                ('nonempty', 'USERS_NOT_EMPTY', 'readonly_empty')):
            self.fresh()
            if failure == 'identity': self.connection.pgconn.ssl_in_use = False
            if failure == 'privileges': self.connection.checks['sequences'] = True
            if failure == 'schema': self.connection.columns[0]['identity_generation'] = 'BY DEFAULT'
            if failure == 'nonempty': self.connection.counts = [1]
            with self.subTest(failure=failure):
                code, record = self.run_cli()
                self.assertEqual((code, record['code'], record['stage']), (1, expected, stage))
                self.flags(record, True); self.assertEqual(self.connection.commit_calls, 0)

    def test_serializable_preflight_stage_is_preserved_on_privilege_drift(self):
        original = self.connection.execute
        def execute(query, params=None):
            result = original(query, params)
            if query == 'BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE':
                self.connection.checks['schema_create'] = True
            return result
        self.connection.execute = execute
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'PRIVILEGE_CHECK_FAILED', 'serializable_privileges'))
        self.flags(record, True)

    def test_transaction_setup_and_rollback_failure_stages(self):
        self.connection.fail_on = 'BEGIN ISOLATION LEVEL SERIALIZABLE'
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'TRANSACTION_FAILED', 'serializable_begin'))
        self.flags(record, True)
        self.fresh(); self.connection.rollback_error = psycopg.OperationalError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'TRANSACTION_FAILED', 'readonly_rollback'))
        self.flags(record, True)

    def test_insert_attempt_is_recorded_even_if_statement_is_rejected(self):
        self.connection.fail_on = 'INSERT INTO'
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'INSERT_REJECTED', 'insert'))
        self.flags(record, True, True)
        self.assertEqual(self.connection.commit_calls, 0); self.assertEqual(self.connection.records, [])

    def test_postinsert_verification_keeps_insert_flag_but_not_commit_flag(self):
        self.verifier.return_value = False
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'ACCOUNT_VERIFICATION_FAILED', 'post_insert_verification'))
        self.flags(record, True, True)
        self.assertEqual(self.connection.records, [])

    def test_uncertain_commit_is_distinct_without_retry(self):
        self.connection.commit_error = psycopg.OperationalError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (2, 'COMMIT_OUTCOME_UNKNOWN', 'commit'))
        self.flags(record, True, True, True, False)
        self.assertEqual(self.connection.commit_calls, 1); self.assertEqual(self.driver.call_count, 1)

    def test_cleanup_errors_do_not_mask_failure_or_acknowledged_commit(self):
        self.connection.fail_on = 'INSERT INTO'
        self.connection.rollback_error = psycopg.OperationalError(DB_PASSWORD)
        # First rollback occurs before INSERT; preserve that actual stage.
        self.connection.close_error = RuntimeError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'TRANSACTION_FAILED', 'readonly_rollback'))
        self.fresh(); self.connection.close_error = RuntimeError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code']), (0, 'BOOTSTRAP_SUCCEEDED'))
        self.flags(record, True, True, True, True)

    def test_secondary_cleanup_errors_do_not_replace_insert_failure(self):
        self.connection.fail_on = 'INSERT INTO'
        original = self.connection.rollback
        def rollback():
            if self.connection.rollback_calls:
                raise psycopg.OperationalError(DB_PASSWORD)
            return original()
        self.connection.rollback = rollback
        self.connection.close_error = RuntimeError(DB_PASSWORD)
        code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'INSERT_REJECTED', 'insert'))
        self.flags(record, True, True)

    def test_reporting_failure_after_commit_keeps_acknowledgement(self):
        original = bootstrap.main
        # Let the actual main/create path complete, then simulate an output failure.
        def main(*args, diagnostics, **kwargs):
            original(*args, diagnostics=diagnostics, **kwargs)
            diagnostics.enter('reporting')
            raise BrokenPipeError(DB_PASSWORD)
        with patch.object(bootstrap, 'main', side_effect=main):
            code, record = self.run_cli()
        self.assertEqual((code, record['code'], record['stage']), (1, 'OUTPUT_FAILED', 'reporting'))
        self.flags(record, True, True, True, True)
        self.assertEqual(self.connection.commit_calls, 1)

    def test_optional_diagnostic_file_contains_only_the_validated_record(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-diag-test-') as directory:
            path = Path(directory) / 'bootstrap_diagnostic.json'
            self.answers[-1] = ''
            code, record = self.run_cli(diagnostic_path=str(path))
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(path.read_text()), record)
            self.assertEqual(list(Path(directory).iterdir()), [path])
            before = path.read_bytes()
            self.fresh()
            code, rejected = self.run_cli(diagnostic_path=str(path))
            self.assertEqual((code, rejected['code'], rejected['stage']), (1, 'DIAGNOSTIC_WRITE_FAILED', 'diagnostic_setup'))
            self.driver.assert_not_called(); self.assertEqual(path.read_bytes(), before)

    def test_bad_diagnostic_destination_is_static_and_never_connects(self):
        code, record = self.run_cli(diagnostic_path='relative/' + DB_PASSWORD)
        self.assertEqual((code, record['code'], record['stage']), (1, 'DIAGNOSTIC_WRITE_FAILED', 'diagnostic_setup'))
        self.flags(record); self.driver.assert_not_called()


class CoordinatorOutcomeTests(OfflineCase):
    def success_record(self):
        state = BootstrapDiagnostics(connection_attempted=True, insert_attempted=True,
                                     commit_attempted=True, commit_acknowledged=True)
        state.succeeded()
        return state.record()

    def test_later_cancellation_cannot_replace_success_failure_or_unknown_commit(self):
        for exit_code in (0, 1, 2):
            with self.subTest(exit_code=exit_code), tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
                path = Path(directory) / 'tool_result.json'
                self.assertTrue(write_outcome_once(path, exit_code, 'reviewed_tool_exited'))
                original = path.read_bytes()
                self.assertFalse(write_outcome_once(path, 1, 'operator_console_cancelled'))
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(json.loads(original)['code'], exit_code)

    def test_cancellation_before_outcome_is_itself_immutable(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
            path = Path(directory) / 'tool_result.json'
            self.assertTrue(write_outcome_once(path, 1, 'operator_console_cancelled'))
            self.assertFalse(write_outcome_once(path, 0, 'reviewed_tool_exited'))
            self.assertEqual(json.loads(path.read_text())['reason'], 'operator_console_cancelled')

    def test_diagnostic_side_channel_is_copied_without_terminal_capture(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
            root = Path(directory); diagnostic = root / 'bootstrap_diagnostic.json'; outcome = root / 'tool_result.json'
            record = self.success_record()
            self.assertTrue(write_diagnostic(diagnostic, record))
            self.assertTrue(write_outcome_once(outcome, 0, 'reviewed_tool_exited', diagnostic_path=diagnostic))
            self.assertEqual(json.loads(outcome.read_text())['diagnostic'], record)
            self.assertFalse(write_outcome_once(outcome, 1, 'operator_console_cancelled', diagnostic_path=diagnostic))

    def test_missing_or_untrusted_diagnostic_is_unknown_not_false(self):
        for scenario in ('missing', 'extra', 'secret_code', 'bad_flags', 'oversized', 'invalid_json'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
                root = Path(directory); diagnostic = root / 'bootstrap_diagnostic.json'; outcome = root / 'tool_result.json'
                if scenario != 'missing':
                    record = self.success_record()
                    if scenario == 'extra': record['password'] = DB_PASSWORD
                    if scenario == 'secret_code': record['code'] = DB_PASSWORD
                    if scenario == 'bad_flags': record['connection_attempted'] = DB_PASSWORD
                    diagnostic.write_text(json.dumps(record))
                    if scenario == 'oversized': diagnostic.write_text('x' * 65537)
                    if scenario == 'invalid_json': diagnostic.write_text('{invalid')
                self.assertTrue(write_outcome_once(outcome, 1, 'reviewed_tool_exited', diagnostic_path=diagnostic))
                result = json.loads(outcome.read_text())
                self.assertTrue(result['diagnostic_missing']); self.assertNotIn('diagnostic', result)
                self.assertNotIn('connection_attempted', result)
                self.assertNotIn(DB_PASSWORD, outcome.read_text())

    def test_concurrent_publishers_produce_one_complete_immutable_document(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
            path = Path(directory) / 'tool_result.json'
            with ThreadPoolExecutor(max_workers=2) as executor:
                a = executor.submit(write_outcome_once, path, 0, 'reviewed_tool_exited')
                b = executor.submit(write_outcome_once, path, 1, 'operator_console_cancelled')
                self.assertEqual(sorted([a.result(), b.result()]), [False, True])
            self.assertIn(json.loads(path.read_text()), [dict(code=0, reason='reviewed_tool_exited'),
                                                        dict(code=1, reason='operator_console_cancelled')])
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_record_allowlist_and_attempt_consistency(self):
        record = self.success_record()
        for key, value in (('code', DB_PASSWORD), ('stage', DB_PASSWORD), ('commit_attempted', 1), ('version', True)):
            with self.subTest(key=key), self.assertRaises(ValueError) as error:
                validate_record(dict(record, **{key: value}))
            self.assertNotIn(DB_PASSWORD, str(error.exception))
        with self.assertRaises(ValueError): validate_record(dict(record, email='synthetic@example.test'))
        for flags in (dict(connection_attempted=False), dict(insert_attempted=False), dict(commit_attempted=False)):
            with self.assertRaises(ValueError): validate_record(dict(record, **flags))

    def test_invalid_outcome_never_publishes_exception_text_or_parameters(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
            path = Path(directory) / 'tool_result.json'
            for code, reason in ((DB_PASSWORD, 'reviewed_tool_exited'), (1, DB_PASSWORD), (True, 'reviewed_tool_exited')):
                with self.assertRaises(ValueError) as error: write_outcome_once(path, code, reason)
                self.assertNotIn(DB_PASSWORD, str(error.exception))
            self.assertFalse(path.exists())

    def test_existing_destination_and_protected_directory_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-outcome-test-') as directory:
            root = Path(directory); path = root / 'bootstrap_diagnostic.json'
            self.assertEqual(diagnostic_destination(str(path)), path)
            path.write_text('synthetic existing metadata')
            with self.assertRaises(ValueError): diagnostic_destination(str(path))
            with patch.dict(os.environ, {'APPDATA': str(root)}):
                protected = root / 'postgresql'; protected.mkdir()
                with self.assertRaises(ValueError): diagnostic_destination(str(protected / 'bootstrap_diagnostic.json'))
