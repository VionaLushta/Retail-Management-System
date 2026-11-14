"""Allowlisted bootstrap diagnostics and immutable coordinator outcomes.

This module has no database, credential, environment-loading or terminal-input
dependencies. Only codes, stages, booleans and process exit status are serialized.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile


# Static operator guidance only; never interpolate input or exception text.
INPUT_GUIDANCE = {
    'FIRST_NAME_INVALID': 'First name: enter 1-100 valid characters without surrounding whitespace or control characters.',
    'LAST_NAME_INVALID': 'Last name: enter 1-100 valid characters without surrounding whitespace or control characters.',
    'EMAIL_INVALID': 'Email: enter a valid email address without surrounding spaces (maximum 255 characters; local part maximum 64).',
    'PASSWORD_INVALID': 'Password: use 12-128 characters, at most 512 UTF-8 bytes, without control or surrogate characters.',
    'PASSWORD_CONFIRMATION_MISMATCH': 'Password confirmation: passwords do not match.',
    'PASSWORD_SEPARATION_REJECTED': 'Password: use separate application and database passwords.',
}


STAGE_CODES = {
    'arguments': 'EXECUTION_REJECTED', 'execution_gate': 'EXECUTION_REJECTED',
    'terminal': 'TERMINAL_REQUIRED', 'protected_profile': 'PROFILE_REJECTED',
    'identity_input': 'INPUT_POLICY_REJECTED', 'password_input': 'INPUT_POLICY_REJECTED',
    'confirmation_input': 'CONFIRMATION_REJECTED', 'confirmation': 'CONFIRMATION_REJECTED',
    'target_validation': 'TARGET_REJECTED', 'input_policy': 'INPUT_POLICY_REJECTED',
    'password_hash': 'PASSWORD_HASH_FAILED', 'db_connect': 'DB_CONNECT_FAILED',
    'readonly_begin': 'TRANSACTION_FAILED', 'readonly_identity': 'DB_IDENTITY_REJECTED',
    'readonly_privileges': 'PRIVILEGE_CHECK_FAILED', 'readonly_schema': 'SCHEMA_CHECK_FAILED',
    'readonly_empty': 'USERS_NOT_EMPTY', 'readonly_rollback': 'TRANSACTION_FAILED',
    'serializable_begin': 'TRANSACTION_FAILED', 'serializable_identity': 'DB_IDENTITY_REJECTED',
    'serializable_privileges': 'PRIVILEGE_CHECK_FAILED', 'serializable_schema': 'SCHEMA_CHECK_FAILED',
    'serializable_empty': 'USERS_NOT_EMPTY', 'insert': 'INSERT_REJECTED',
    'post_insert_verification': 'ACCOUNT_VERIFICATION_FAILED', 'commit': 'COMMIT_OUTCOME_UNKNOWN',
    'reporting': 'OUTPUT_FAILED', 'completed': 'BOOTSTRAP_SUCCEEDED',
    'diagnostic_setup': 'DIAGNOSTIC_WRITE_FAILED',
}
CODES = frozenset(STAGE_CODES.values()) | frozenset(INPUT_GUIDANCE) | {'UNEXPECTED_FAILURE', 'INPUT_INTERRUPTED',
                                         'OPERATOR_CANCELLED', 'SECURE_INPUT_UNAVAILABLE'}
FLAGS = ('connection_attempted', 'insert_attempted', 'commit_attempted', 'commit_acknowledged')
RECORD_KEYS = frozenset(('version', 'code', 'stage', *FLAGS))
OUTCOME_REASONS = frozenset(('reviewed_tool_exited', 'interactive_terminal_unavailable',
                            'operator_console_cancelled', 'operator_console_failed'))


def validate_record(record):
    """Reject rather than stringify untrusted diagnostics or exception messages."""
    valid = (type(record) is dict and set(record) == RECORD_KEYS
             and type(record['version']) is int and record['version'] == 1
             and type(record['code']) is str and record['code'] in CODES
             and type(record['stage']) is str and record['stage'] in STAGE_CODES
             and all(type(record[k]) is bool for k in FLAGS))
    if not valid:
        raise ValueError('Invalid bootstrap diagnostic record.')
    if ((record['code'] in INPUT_GUIDANCE and (record['stage'] != 'input_policy' or any(record[k] for k in FLAGS)))
            or (record['insert_attempted'] and not record['connection_attempted'])
            or (record['commit_attempted'] and not record['insert_attempted'])
            or (record['commit_acknowledged'] and not record['commit_attempted'])
            or (record['code'] == 'COMMIT_OUTCOME_UNKNOWN'
                and (not record['commit_attempted'] or record['commit_acknowledged']))
            or (record['code'] == 'BOOTSTRAP_SUCCEEDED'
                and (record['stage'] != 'completed' or not all(record[k] for k in FLAGS)))):
        raise ValueError('Inconsistent bootstrap diagnostic flags.')
    return dict(record)


@dataclass
class BootstrapDiagnostics:
    stage: str = 'arguments'
    code: str = 'UNEXPECTED_FAILURE'
    connection_attempted: bool = False
    insert_attempted: bool = False
    commit_attempted: bool = False
    commit_acknowledged: bool = False

    def enter(self, stage):
        if stage not in STAGE_CODES:
            raise ValueError('Unknown bootstrap diagnostic stage.')
        self.stage = stage

    def fail(self, *, expected=False, cancelled=False, interrupted=False, insecure_input=False):
        if self.commit_attempted and not self.commit_acknowledged:
            self.code = 'COMMIT_OUTCOME_UNKNOWN'
        elif cancelled:
            self.code = 'OPERATOR_CANCELLED'
        elif interrupted:
            self.code = 'INPUT_INTERRUPTED'
        elif insecure_input:
            self.code = 'SECURE_INPUT_UNAVAILABLE'
        else:
            self.code = STAGE_CODES[self.stage] if expected else 'UNEXPECTED_FAILURE'

    def succeeded(self):
        self.stage, self.code = 'completed', 'BOOTSTRAP_SUCCEEDED'

    def record(self):
        return validate_record(dict(version=1, code=self.code, stage=self.stage,
                                    **{name: getattr(self, name) for name in FLAGS}))


def _publish_once(path, value):
    """Publish a complete JSON document atomically, without replacing a winner."""
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix='bootstrap-status-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
            return True
        except FileExistsError:
            return False
    finally:
        Path(temporary).unlink(missing_ok=True)


def diagnostic_destination(value):
    path = Path(value)
    repository = Path(__file__).resolve().parents[1]
    protected = Path(os.environ['APPDATA']) / 'postgresql' if os.getenv('APPDATA') else None
    if (not path.is_absolute() or path.name != 'bootstrap_diagnostic.json'
            or not path.parent.is_dir() or path.is_symlink()
            or path.resolve().is_relative_to(repository) or path.exists()
            or (protected is not None and path.resolve().is_relative_to(protected.resolve()))):
        raise ValueError('Invalid bootstrap diagnostic destination.')
    return path


def write_diagnostic(path, record):
    return _publish_once(path, validate_record(record))


def write_outcome_once(path, code, reason, *, diagnostic_path=None):
    """First coordinator outcome wins, including across concurrent publishers."""
    if (type(code) is not int or not -2147483648 <= code <= 4294967295
            or type(reason) is not str or reason not in OUTCOME_REASONS):
        raise ValueError('Invalid bootstrap coordinator outcome.')
    outcome = dict(code=code, reason=reason)
    if diagnostic_path is not None:
        try:
            diagnostic = Path(diagnostic_path)
            if diagnostic.stat().st_size > 65536:
                raise ValueError('Bootstrap diagnostic record is too large.')
            outcome['diagnostic'] = validate_record(json.loads(diagnostic.read_text(encoding='utf-8')))
        except (OSError, ValueError, TypeError, RecursionError):
            # Missing diagnostics means UNKNOWN, not that no operation occurred.
            outcome['diagnostic_missing'] = True
    return _publish_once(path, outcome)
