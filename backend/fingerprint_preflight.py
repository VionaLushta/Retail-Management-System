"""Read-only fingerprint worker and fail-closed parent supervision.

No execution at import. Connection configuration and digests travel only over a
private process pipe, never diagnostics. Only the parent writes attempt metadata.
"""
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import queue
import threading
import time

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .bootstrap_diagnostics import _publish_once

TOTAL_SECONDS = 900
CANCEL_SECONDS = 3
TERMINATE_SECONDS = 2
KILL_SECONDS = 2
BATCH_SIZE = 10000
MAX_BATCHES = 10000
TABLES = ('customers', 'products', 'invoices', 'invoice_items', 'payments',
          'payment_documents', 'retail_import', 'users')
STAGES = frozenset(('connect_before', 'connect_after', 'table_before', 'fetch_before',
                    'fetch_after', 'hash_before', 'hash_after', 'table_after', 'completed'))
CODES = frozenset(('PREFLIGHT_SUCCEEDED', 'PREFLIGHT_TIMEOUT', 'PREFLIGHT_CANCELLED',
                   'PREFLIGHT_FAILED', 'PREFLIGHT_WORKER_LOST', 'PREFLIGHT_DIAGNOSTIC_FAILED'))
OPTIONS = ('-c default_transaction_read_only=on -c search_path=pg_catalog '
           '-c statement_timeout=30000 -c lock_timeout=3000 '
           '-c transaction_timeout=900000 -c idle_in_transaction_session_timeout=60000')


class PreflightError(RuntimeError):
    def __init__(self, code):
        super().__init__(code if code in CODES else 'PREFLIGHT_FAILED')


def _next_message(incoming, timeout):
    return incoming.get(timeout=timeout)


def validate_progress(value):
    fields = {'stage', 'table', 'batch', 'rows', 'elapsed_ms',
              'coordinator_connection_attempted', 'provisioning_tool_connection_attempted',
              'completed'}
    if (type(value) is not dict or set(value) != fields
            or value['stage'] not in STAGES or value['table'] not in ('none', *TABLES)
            or any(type(value[k]) is not int or not 0 <= value[k] <= limit
                   for k, limit in (('batch', MAX_BATCHES), ('rows', MAX_BATCHES * BATCH_SIZE),
                                    ('elapsed_ms', 10000000)))
            or type(value['coordinator_connection_attempted']) is not bool
            or value['provisioning_tool_connection_attempted'] is not False
            or type(value['completed']) is not bool
            or value['completed'] != (value['stage'] == 'completed')
            or not value['coordinator_connection_attempted']):
        raise ValueError('Invalid fingerprint progress.')
    return value


def valid_digests(value):
    return (type(value) is dict and set(value) == set(TABLES)
            and all(type(r) is dict and set(r) == {'n', 'digest'}
                    and type(r['n']) is int and 0 <= r['n'] <= MAX_BATCHES * BATCH_SIZE
                    and type(r['digest']) is str and len(r['digest']) == 64
                    and all(c in '0123456789abcdef' for c in r['digest'])
                    for r in value.values()))


class ProgressTracker:
    """Reject contradictory or out-of-order packets before persisting them."""
    def __init__(self):
        self.last = None
        self.tables = []

    def accept(self, value):
        validate_progress(value)
        previous = self.last
        stage = value['stage']
        transitions = {None: {'connect_before'}, 'connect_before': {'connect_after'},
            'connect_after': {'table_before'}, 'table_before': {'fetch_before'},
            'fetch_before': {'fetch_after'}, 'fetch_after': {'hash_before'},
            'hash_before': {'hash_after'}, 'hash_after': {'fetch_before', 'table_after'},
            'table_after': {'table_before', 'completed'}, 'completed': set()}
        if stage not in transitions[previous['stage'] if previous else None]:
            raise ValueError('Invalid fingerprint stage order.')
        if previous and value['elapsed_ms'] < previous['elapsed_ms']:
            raise ValueError('Invalid fingerprint elapsed time.')
        if stage == 'table_before':
            if (len(self.tables) >= len(TABLES) or value['table'] != TABLES[len(self.tables)]
                    or value['batch'] != 0 or value['rows'] != 0):
                raise ValueError('Invalid table start.')
        elif stage in {'connect_before', 'connect_after', 'completed'}:
            if value['table'] != 'none' or value['batch'] != 0 or value['rows'] != 0:
                raise ValueError('Invalid connection progress.')
            if stage == 'completed' and self.tables != list(TABLES):
                raise ValueError('Incomplete fingerprint gate.')
        else:
            increment = 1 if stage == 'fetch_before' else 0
            if (value['table'] != previous['table']
                    or value['batch'] != previous['batch'] + increment
                    or value['rows'] < previous['rows']
                    or value['rows'] > previous['rows'] + (BATCH_SIZE if stage == 'hash_after' else 0)):
                raise ValueError('Invalid batch progress.')
            if stage == 'table_after':
                self.tables.append(value['table'])
        self.last = value
        return value


def scan(db, original, emit, cancelled, *, expected=None):
    """One ordered row stream produces both historical digest representations."""
    results = {}
    for table in TABLES:
        emit('table_before', table, 0, 0)
        canonical = hashlib.sha256()
        aggregate = hashlib.sha256()
        count = 0
        db.execute(sql.SQL('DECLARE verify_original NO SCROLL CURSOR FOR '
                           'SELECT t.*,row_to_json(t)::text AS __fingerprint_json '
                           'FROM {} t ORDER BY 1').format(sql.Identifier('public', table)))
        for batch in range(1, MAX_BATCHES + 1):
            if cancelled.is_set():
                raise PreflightError('PREFLIGHT_CANCELLED')
            emit('fetch_before', table, batch, count)
            rows = db.execute(f'FETCH FORWARD {BATCH_SIZE} FROM verify_original').fetchall()
            emit('fetch_after', table, batch, count)
            emit('hash_before', table, batch, count)
            for row in rows:
                if cancelled.is_set():
                    raise PreflightError('PREFLIGHT_CANCELLED')
                server_json = row.pop('__fingerprint_json')
                canonical.update((json.dumps(row, default=str, ensure_ascii=False,
                                            sort_keys=True, separators=(',', ':')) + '\n').encode())
                aggregate.update(hashlib.sha256(server_json.encode('utf-8')).hexdigest().encode('ascii'))
                count += 1
            emit('hash_after', table, batch, count)
            if not rows:
                break
        else:
            raise PreflightError('PREFLIGHT_FAILED')
        db.execute('CLOSE verify_original')
        results[table] = dict(n=count, digest=aggregate.hexdigest())
        if expected is None:
            if count != original['counts'][table] or canonical.hexdigest() != original['fingerprints'][table]:
                raise PreflightError('PREFLIGHT_FAILED')
        elif table != 'users' and results[table] != expected[table]:
            raise PreflightError('PREFLIGHT_FAILED')
        emit('table_after', table, batch, count)
    return results


def worker(pipe, cancelled, config):
    # A spawned process must not re-enter the live coordinator. Suppress all raw
    # driver/logger/traceback output; diagnostics use only the private protocol.
    with open(os.devnull, 'w') as sink:
        import contextlib
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            try:
                _worker(pipe, cancelled, config)
            except BaseException:
                # Includes a broken diagnostic pipe; never let multiprocessing
                # print a traceback containing exception text or row values.
                pass


def _worker(pipe, cancelled, config):
    db = None
    started = time.monotonic()
    result = None
    closed = False
    code = 'PREFLIGHT_FAILED'
    finished = threading.Event()

    def emit(stage, table='none', batch=0, rows=0):
        record = dict(stage=stage, table=table, batch=batch, rows=rows,
                      elapsed_ms=min(10000000, int((time.monotonic()-started)*1000)),
                      coordinator_connection_attempted=True,
                      provisioning_tool_connection_attempted=False, completed=stage == 'completed')
        pipe.send(('progress', validate_progress(record)))

    def cancel_watch():
        while not finished.wait(.05):
            if cancelled.is_set():
                try:
                    if db is not None:
                        db.cancel_safe(timeout=2)
                except BaseException:
                    pass
                return

    threading.Thread(target=cancel_watch, daemon=True).start()
    try:
        # Revalidate the fixed host/CA pins independently in the child. No runtime
        # or bootstrap password is loaded; owner uses the existing passfile.
        from .bootstrap_neon_admin import ENDPOINT_SHA256, CA_SHA256, _without_libpq_environment
        connection = config['connection']
        if (hashlib.sha256(connection['host'].encode()).hexdigest() != ENDPOINT_SHA256
                or connection['dbname'] != 'neondb' or connection['user'] != 'neondb_owner'
                or connection['sslmode'] != 'verify-full' or str(connection['port']) != '5432'
                or set(connection) != {'host', 'dbname', 'user', 'sslmode', 'port', 'sslrootcert', 'passfile'}
                or hashlib.sha256(Path(connection['sslrootcert']).read_bytes()).hexdigest() != CA_SHA256):
            raise PreflightError('PREFLIGHT_FAILED')
        emit('connect_before')
        with _without_libpq_environment():
            db = psycopg.connect(**connection, connect_timeout=10, options=OPTIONS,
                                 autocommit=True, row_factory=dict_row)
        if not db.pgconn.ssl_in_use:
            raise PreflightError('PREFLIGHT_FAILED')
        db.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        db.execute(sql.SQL('SET TRANSACTION SNAPSHOT {}').format(sql.Literal(config['snapshot'])))
        identity = db.execute("SELECT current_database() AS db,current_user AS role,session_user AS login").fetchone()
        if identity != dict(db='neondb', role='neondb_owner', login='neondb_owner'):
            raise PreflightError('PREFLIGHT_FAILED')
        emit('connect_after')
        if config.get('expected') is None:
            reference = json.loads(Path(config['reference']).read_text())
            if reference['status'] != 'PASS':
                raise PreflightError('PREFLIGHT_FAILED')
            original = reference['stages']['restored_state_captured']['state']
        else:
            original = None
            if not valid_digests(config['expected']):
                raise PreflightError('PREFLIGHT_FAILED')
        result = scan(db, original, emit, cancelled, expected=config.get('expected'))
        db.rollback()
        code = 'PREFLIGHT_SUCCEEDED'
    except BaseException:
        code = 'PREFLIGHT_CANCELLED' if cancelled.is_set() else 'PREFLIGHT_FAILED'
    finally:
        finished.set()
        if db is not None:
            try:
                db.close()
                closed = bool(db.closed)
            except BaseException:
                pass
        try:
            pipe.send(('cleanup', {'connection_closed': closed}))
            if code == 'PREFLIGHT_SUCCEEDED' and closed and not cancelled.is_set():
                emit('completed')
                pipe.send(('result', result))
            else:
                pipe.send(('failure', code if code != 'PREFLIGHT_SUCCEEDED' else 'PREFLIGHT_FAILED'))
        finally:
            pipe.close()


def run_preflight(config, directory, *, deadline=TOTAL_SECONDS, cancel_event=None,
                  _target=worker, _context=None):
    """Return verified digests only after clean worker exit; failures never retry.

    The caller supplies a fresh protected directory outside the repository and
    credentials directory. Each invocation uses its own subdirectory. Outcomes
    are immutable; cleanup is a separate record and cannot replace a failure.
    """
    root = Path(directory)
    if not root.is_dir() or any(root.iterdir()) or not 0 < deadline <= TOTAL_SECONDS:
        raise PreflightError('PREFLIGHT_FAILED')
    context = _context or multiprocessing.get_context('spawn')
    receive, send = context.Pipe(duplex=False)
    cancelled = context.Event()
    process = context.Process(target=_target, args=(send, cancelled, config), daemon=True)
    started = time.monotonic()
    code = 'PREFLIGHT_WORKER_LOST'
    digests = None
    completed = False
    closed = False
    forced = False
    killed = False
    cleanup_error = False
    launched = False
    attempted = None  # Unknown until the worker reports its connection attempt.
    tracker = ProgressTracker()
    messages = 0
    incoming = queue.Queue(maxsize=128)
    reader_stop = threading.Event()

    def read_pipe():
        # poll()+recv() can still block on an incomplete frame. Keep every pipe
        # read off the deadline-enforcing parent thread and bound queued memory.
        while not reader_stop.is_set():
            try:
                packet = receive.recv()
            except (EOFError, BrokenPipeError, OSError):
                packet = ('eof', None)
            except BaseException:
                packet = ('pipe_error', None)
            while not reader_stop.is_set():
                try:
                    incoming.put(packet, timeout=.05)
                    break
                except queue.Full:
                    pass
            if packet[0] in {'eof', 'pipe_error'}:
                return

    reader = threading.Thread(target=read_pipe, daemon=True)

    def cleanup_action(action, *args):
        nonlocal cleanup_error
        try:
            return action(*args)
        except BaseException:
            cleanup_error = True
            return None

    def worker_alive():
        # Unknown process state must never count as a stopped worker.
        alive = cleanup_action(process.is_alive)
        return alive is not False
    try:
        process.start()
        launched = True
        send.close()
        reader.start()
        while True:
            if time.monotonic() - started >= deadline:
                code = 'PREFLIGHT_TIMEOUT'
                break
            if cancel_event is not None and cancel_event.is_set():
                code = 'PREFLIGHT_CANCELLED'
                break
            try:
                packet = _next_message(incoming, min(.05, max(0, deadline-(time.monotonic()-started))))
            except queue.Empty:
                continue
            if packet is not None:
                kind, value = packet
                messages += 1
                if messages > len(TABLES) * (MAX_BATCHES * 4 + 2) + 10:
                    raise ValueError('Fingerprint progress limit exceeded.')
                if kind == 'progress':
                    value = tracker.accept(value)
                    attempted = True
                    completed = value['completed']
                    # A bounded event stream (fixed tables/batches), never rows,
                    # hashes, exception text, connection identities or parameters.
                    with (root/'progress.jsonl').open('a', encoding='utf-8') as stream:
                        stream.write(json.dumps(value, sort_keys=True)+'\n')
                        stream.flush()
                        os.fsync(stream.fileno())
                elif kind == 'cleanup' and type(value) is dict and set(value) == {'connection_closed'} and type(value['connection_closed']) is bool:
                    closed = value['connection_closed']
                elif kind == 'result' and valid_digests(value) and completed and closed:
                    digests = value
                elif kind == 'failure' and value in CODES - {'PREFLIGHT_SUCCEEDED'}:
                    code = value
                    break
                elif kind == 'eof':
                    process.join(min(.1, max(0, deadline-(time.monotonic()-started))))
                    if (time.monotonic()-started < deadline and digests is not None
                            and process.exitcode == 0 and closed and completed):
                        code = 'PREFLIGHT_SUCCEEDED'
                    break
                else:
                    raise ValueError('Invalid fingerprint message.')
    except KeyboardInterrupt:
        code = 'PREFLIGHT_CANCELLED'
    except BaseException:
        code = 'PREFLIGHT_DIAGNOSTIC_FAILED'
    finally:
        # Freeze the first outcome before cancellation/termination cleanup.
        try:
            _publish_once(root/'outcome.json', dict(code=code, completed=code == 'PREFLIGHT_SUCCEEDED',
                elapsed_ms=min(10000000, int((time.monotonic()-started)*1000)),
                coordinator_connection_attempted=attempted,
                provisioning_tool_connection_attempted=False))
        finally:
            cancelled.set()
            if launched:
                cleanup_action(process.join, CANCEL_SECONDS)
                if worker_alive():
                    forced = True
                    cleanup_action(process.terminate)
                    cleanup_action(process.join, TERMINATE_SECONDS)
                if worker_alive():
                    killed = True
                    cleanup_action(process.kill)
                    cleanup_action(process.join, KILL_SECONDS)
                # Drain only small allowlisted cleanup packets, never change outcome.
                reader_stop.set()
                while True:
                    try:
                        kind, value = incoming.get_nowait()
                        if (kind == 'cleanup' and type(value) is dict
                                and set(value) == {'connection_closed'}
                                and value['connection_closed'] is True):
                            closed = True
                    except (queue.Empty, ValueError, TypeError):
                        break
            stopped = not launched or not worker_alive()
            _publish_once(root/'cleanup.json', dict(worker_stopped=stopped,
                cancellation_requested=code != 'PREFLIGHT_SUCCEEDED',
                forced_termination=forced, kill_requested=killed,
                cleanup_error=cleanup_error,
                connection_close_confirmed=closed and not forced and not killed))
            cleanup_action(receive.close)
            cleanup_action(send.close)
            if reader.ident is not None:
                reader.join(.1)
            if stopped and launched:
                cleanup_action(process.close)
    if code != 'PREFLIGHT_SUCCEEDED' or not stopped or forced or killed:
        raise PreflightError(code if code != 'PREFLIGHT_SUCCEEDED' else 'PREFLIGHT_FAILED')
    return digests
