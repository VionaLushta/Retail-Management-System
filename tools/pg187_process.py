"""Bounded control of an ALREADY PREPARED disposable lab; no executable CLI.

No installation, initdb, connection, credential handling or deletion occurs here.
The authorized operator must supply independently verified identity callbacks.
Never reuse the deleted attempt-local capture_output startup helper.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess

from tools.pg187_lab import validate_config


@dataclass(frozen=True)
class ProcessResult:
    code: str
    exited: bool
    returncode: int | None = None


def run_bounded(command, output, *, timeout=40, kill_timeout=2, _popen=None):
    """Wait for the direct process only. Never create/read/drain stdout pipes.

    On timeout/cancellation, kill only the controller and bound its reap. A server
    may still be running; the caller must perform independent identity cleanup.
    File handles held by descendants cannot delay the controller's wait/reap.
    """
    process = None
    try:
        if (not 0 < timeout <= 40 or not 0 < kill_timeout <= 2
                or not isinstance(command, (list, tuple)) or not command
                or any(type(arg) is not str for arg in command)):
            return ProcessResult('LAB_PROCESS_ARGUMENTS_REJECTED', False)
        output = Path(output)
        if output.is_symlink() or output.parent.resolve() != output.parent.absolute():
            return ProcessResult('LAB_PROCESS_OUTPUT_REJECTED', False)
        clean = {key:value for key,value in os.environ.items() if not key.startswith('PG')}
        # Exclusive creation prevents overwriting previous attempts. Parent must
        # already be operator-restricted; no output contents are printed/serialized.
        with output.open('xb') as stream:
            process = (_popen or subprocess.Popen)(command, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, shell=False, close_fds=True,
                env=clean, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                code = process.wait(timeout=timeout)
                return ProcessResult('LAB_PROCESS_OK' if code == 0 else 'LAB_PROCESS_FAILED', True, code)
            except subprocess.TimeoutExpired:
                failure = 'LAB_PROCESS_TIMEOUT'
            except KeyboardInterrupt:
                failure = 'LAB_PROCESS_CANCELLED'
            except BaseException:
                failure = 'LAB_PROCESS_FAILED'
            try:
                process.kill()
            except BaseException:
                pass
            try:
                code = process.wait(timeout=kill_timeout)
                return ProcessResult(failure, True, code)
            except BaseException:
                return ProcessResult(failure, False)
    except KeyboardInterrupt:
        return ProcessResult('LAB_PROCESS_CANCELLED', False)
    except Exception:
        return ProcessResult('LAB_PROCESS_LAUNCH_REJECTED', False)


def run_prepared_attempt(config, pg_ctl, *, execute=False, verify_disk,
                         verify_ready, verify_stopped, run_tests, _run=None):
    """One startup/test/cleanup attempt, never an automatic retry.

    verify_disk('start'/'cleanup') MUST compare the newly created cluster's
    system identifier and data path with approved provenance and revalidate the
    binary's version/hash/publisher. For cleanup, also verify the server PID and
    executable if running. verify_ready MUST do READ ONLY identity verification
    before creating the lab database/manifest and before returning True.
    verify_stopped MUST inspect both PID/process state and the dedicated listener.
    A callback must return literal True, not just a truthy object. No callback
    may access Neon, existing clusters, or production credentials/configuration.
    """
    run = _run or run_bounded
    report = dict(code='LAB_START_REJECTED', startup_attempted=False, controller_reaped=False, ready_verified=False,
                  tests_passed=False, cleanup_verified=False, cleanup_code=None,
                  succeeded=False)
    try:
        if execute is not True:
            return report
        checked = validate_config(dict(format='retail-pg187-disposable-v1', token=config.token,
            host=config.host, port=config.port, data_directory=str(config.data_directory),
            system_identifier=config.system_identifier))
        expected_binary = (checked.data_directory.parent.parent /
            ('retail-pg187-install-'+checked.token) / 'portable/pgsql/bin/pg_ctl.exe')
        binary = Path(pg_ctl)
        if (checked != config or checked.host != '127.0.0.1'
                or binary.resolve() != expected_binary or not binary.is_file()
                or binary.is_symlink() or verify_disk('start') is not True):
            return report
        parent = checked.data_directory.parent
        # A persistent claim means partial failures cannot be rerun on this cluster.
        with (parent/'controller-attempt.json').open('x', encoding='utf-8') as stream:
            json.dump({'format':'pg187-controller-once-v1'}, stream)
        server_log = parent/'server.log'
        with server_log.open('xb'):
            pass
        report['startup_attempted'] = True
        result = run([str(binary), '-D', str(checked.data_directory), '-l', str(server_log),
            '-w', '-t', '30', '-o', ' '.join(('-c listen_addresses=127.0.0.1',
                '-c port='+str(checked.port), '-c cluster_name='+checked.cluster_name)), 'start'],
            parent/'startup-controller.log', timeout=40, kill_timeout=2)
        report['controller_reaped'] = result.exited is True
        if result.code != 'LAB_PROCESS_OK' or not result.exited:
            report['code'] = 'LAB_START_FAILED'
            if result.code == 'LAB_PROCESS_TIMEOUT': report['code'] = 'LAB_START_TIMEOUT'
        elif verify_ready() is not True:
            report['code'] = 'LAB_READY_REJECTED'
        else:
            report['ready_verified'] = True
            report['tests_passed'] = run_tests() is True
            report['code'] = 'LAB_TESTS_PASSED' if report['tests_passed'] else 'LAB_TESTS_FAILED'
    except KeyboardInterrupt:
        report['code'] = 'LAB_ATTEMPT_CANCELLED'
    except Exception:
        report['code'] = 'LAB_ATTEMPT_FAILED'
    finally:
        # A killed/timed-out pg_ctl is NOT evidence that PostgreSQL stopped.
        if report['startup_attempted']:
            try:
                if verify_disk('cleanup') is not True:
                    report['cleanup_code'] = 'LAB_CLEANUP_IDENTITY_REJECTED'
                elif verify_stopped() is True:
                    report['cleanup_verified'] = True
                else:
                    stopped = run([str(binary), '-D', str(checked.data_directory),
                        '-m', 'fast', '-w', '-t', '30', 'stop'],
                        parent/'shutdown-controller.log', timeout=40, kill_timeout=2)
                    report['cleanup_verified'] = (stopped.code == 'LAB_PROCESS_OK'
                        and stopped.exited and verify_stopped() is True)
                    if not report['cleanup_verified']:
                        report['cleanup_code'] = 'LAB_STOP_UNVERIFIED'
            except (Exception, KeyboardInterrupt):
                report['cleanup_code'] = 'LAB_CLEANUP_FAILED'
            if not report['controller_reaped']:
                # A controller still alive could finish spawning a server after
                # the stop check. Never certify resource removal as safe here.
                report['cleanup_verified'] = False
                if report['cleanup_code'] is None:
                    report['cleanup_code'] = 'LAB_CONTROLLER_UNREAPED'
        report['succeeded'] = (report['ready_verified'] and report['tests_passed']
                               and report['cleanup_verified'])
    return report
