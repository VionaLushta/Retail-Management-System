# Neon first-administrator provisioning

Status: implementation and offline testing only. Installing this tool does not
authorize creating database roles, credential artifacts or application accounts.
Live role provisioning, its automatic creator membership, credential storage,
account insertion and retirement each need the owner's separate approval.

## Separate tool and pinned target

`backend/bootstrap_neon_admin.py` is a standalone Windows operator tool, never an
API endpoint or startup hook. It reuses existing input validation and Argon2id
hash/verify functions. It does not invoke the local bootstrap, runtime database
dependency, migrations or importers. Existing shared-module imports can read the
root `.env`; no value from it selects the provisioning target and no file is written.

Only the direct endpoint whose SHA-256 is pinned from the verified Neon restore,
port 5432, `neondb`, and login `retail_neon_admin_bootstrap` are accepted. A hostname
under `neon.tech` alone is insufficient. Localhost, poolers, URIs, runtime/owner
credentials, extra connection options and target fallback are rejected. A changed
endpoint requires a reviewed pin change and separate verification.

TLS must be `verify-full` with the pinned PEM bytes and resolved path at
`%APPDATA%\postgresql\neon-isrg-root-x1.pem`. Never replace the CA or weaken TLS
to bypass failure. Ambient `PG*` variables are removed during the libpq handshake
and restored afterward; target parameters are explicit. Client TLS and exact
database/current/session identity are checked before both transactions can proceed.
The verification profile, runtime artifact, local bootstrap and `.env` are untouched.

## Separately approved temporary role

An owner operator must first verify the same protected endpoint/database/CA.
Create the dedicated role through SQL, initially NOLOGIN and PASSWORD NULL, with
NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOBYPASSRLS, NOINHERIT,
CONNECTION LIMIT 1, no memberships in other roles and no object ownership.
The tool itself cannot create or retire roles or credentials.

| Object | Complete allowed privileges |
| --- | --- |
| `neondb` | CONNECT |
| `public` | USAGE |
| `public.users` | Table SELECT |
| Users columns `first_name,last_name,email,password_hash,role,is_active` | Column-scoped INSERT |

No table-wide INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN,
CREATE, TEMPORARY, sequence privileges or grant options are permitted. Effective
PUBLIC access must also comply. The tool stops on unexpected access; it never
changes shared grants. Existing runtime and independent owner grants stay unchanged.

The only allowed additional creator relationship is:

| Granted role | Member | ADMIN | INHERIT | SET |
| --- | --- | --- | --- | --- |
| `retail_neon_admin_bootstrap` | `neondb_owner` | true | false | false |

It gives the owner administration of the temporary role, not owner privileges to
the temporary role. Approval of the runtime role's similar relationship does not
authorize this new one. See [PostgreSQL's automatic creator grant](https://www.postgresql.org/docs/18/role-attributes.html).

When ready, separately generate a strong random database password, store it with
the approved protected process, and activate LOGIN with a password expiry at most
30 minutes ahead. The tool checks that window and connection limit 1. Password
expiry does not kill existing sessions. Keep other users-table writers inactive.

`user_id` is GENERATED ALWAYS AS IDENTITY and `created_at` uses `now()`. No sequence
grant is approved. PostgreSQL 18's [identity expression implementation](https://raw.githubusercontent.com/postgres/postgres/REL_18_STABLE/src/backend/executor/execExprInterp.c)
does not perform the explicit `nextval()` sequence ACL check. Confirm this in a
separately approved disposable lab before live execution. On failure, stop rather
than grant sequence privileges or switch to owner credentials.

## Protected bootstrap profile

No credential artifact is created by implementation or tests. A later approved
operator procedure must create exactly:

`%APPDATA%\postgresql\retail-neon-admin-bootstrap\bootstrap.json`

Disable inheritance on its parent directory. Directory and file must be owned by
the operator or SYSTEM, readable by the operator, and have allow rules limited to
that Windows user and SYSTEM. The tool verifies NTFS metadata through fixed,
noninteractive PowerShell before reading/decrypting. Linked profiles are rejected.
Do not copy or modify the runtime artifact.

This contract uses placeholders, not usable credentials:

```json
{
  "format": "retail-neon-bootstrap-dpapi-v1",
  "connection": {
    "host": "<exact approved direct hostname>",
    "port": 5432,
    "dbname": "neondb",
    "user": "retail_neon_admin_bootstrap",
    "sslmode": "verify-full",
    "sslrootcert": "<absolute protected ISRG Root X1 PEM path>",
    "connect_timeout": 5
  },
  "password_dpapi": "<base64 Windows DPAPI CurrentUser ciphertext>"
}
```

The profile is at most 64 KiB and rejects missing/extra/duplicate fields, plaintext
password fields, wrong format/identity, invalid ciphertext, broad permissions or
changed target/CA pins. Protect the separately generated database password with
CurrentUser DPAPI, without extra entropy or interactive UI, then base64 encode the
ciphertext. It must decrypt to at least 32 characters. It must differ from the
application password. The tool never generates, replaces or persists credentials.
The native decrypted buffer is cleared and freed; Python strings cannot guarantee
complete memory zeroization. Close the operator process after use.

## Separately approved interactive execution

Use a real local Windows terminal, not CI, a pipe or chat input. Do not enable
debugger capture, SQL/parameter tracing, or transcripts that could expose inputs.
No identity or password belongs in command arguments, Git or `.env`.

Only after separate live approval, the command would be:

```powershell
.\.venv\Scripts\python.exe -B -m backend.bootstrap_neon_admin --execute
```

Without `--execute`, execution stops before protected-profile loading or connection.
`--help` is safe; other arguments are rejected without echoing their values. Names
and case-sensitive email are entered interactively. Application password and
confirmation use hidden `getpass`; insecure fallback is fatal. The existing policy
remains 12-128 characters, at most 512 UTF-8 bytes, with existing name/email and
control-character validation. Argon2id parameters remain those in `backend/auth.py`.
The password is never persisted outside its database hash.

The operator must type exactly:

```text
CREATE FIRST SUPER_ADMIN IN NEON neondb
```

Validation and hashing precede connection. The connection starts read-only. Target,
effective privileges, users-column definitions, identity/defaults, primary/unique
keys and absence of unreviewed triggers/rules/RLS are checked, and users must be
empty. That transaction ends, then a SERIALIZABLE READ WRITE transaction repeats
all checks and emptiness. Fixed limits are connection 5 seconds, statements 10
seconds, locks 3 seconds, idle-in-transaction 15 seconds, transaction 30 seconds.

There is exactly one parameterized INSERT of the six approved columns, with role
fixed to `super_admin` and activation true. Before explicit commit, exactly one
matching row, a positive returned identity and successful hash verification are
required. There is no update, upsert, delete or retry path and no broad table lock.

## Failure, reconciliation and retirement

| Exit | Meaning and required action |
| --- | --- |
| 0 | Commit acknowledged and row verified before commit; immediately retire bootstrap access and independently verify through the runtime role |
| 1 | Stopped; verify state, retire access and do not retry automatically. Before a commit attempt the tool rolls back and closes |
| 2 | Commit attempted but outcome uncertain; reconcile read-only before any further action and do not rerun |

Output excludes driver messages, SQL, personal details, hashes and passwords. Do
not enable raw tracebacks to diagnose live failures. All connections are closed on
exit. Retirement is separate because the restricted tool cannot manage SQL roles.

The CLI emits one `BOOTSTRAP_DIAGNOSTIC` JSON record. Its complete field set is
`version`, `code`, `stage`, `connection_attempted`, `insert_attempted`,
`commit_attempted`, and `commit_acknowledged`. Codes and stages are source
allowlists; flags are booleans. No exception text, entered values, SQL parameters,
connection string or user identity is serialized. Flags mean an operation was
attempted, not that it succeeded. Commit acknowledgement is separate from commit
attempt so a later output failure cannot be mistaken for an uncertain commit.

Examples of stable codes are `CONFIRMATION_REJECTED`, `INPUT_POLICY_REJECTED`,
`PROFILE_REJECTED`, `DB_CONNECT_FAILED`, `PRIVILEGE_CHECK_FAILED`,
`SCHEMA_CHECK_FAILED`, `INSERT_REJECTED`, and `UNEXPECTED_FAILURE`. Stages distinguish
read-only from SERIALIZABLE preflight and identify terminal input, hashing, INSERT,
verification or commit. EOF, operator cancellation and insecure password-input
fallback have separate codes. `COMMIT_OUTCOME_UNKNOWN` retains exit code 2 and
requires read-only reconciliation; diagnostics never authorize another attempt.

An updated operator console may set process-only `RETAIL_BOOTSTRAP_DIAGNOSTIC_PATH`
to a fresh `bootstrap_diagnostic.json` in its existing restricted task directory.
Never set this in `.env`. The destination must be outside Git and the protected
PostgreSQL credential directory, have an existing parent, and not already exist.
No directory or credential is created by diagnostics. The JSON is published
atomically without overwriting an existing file. If publication fails, a static
warning and the sanitized terminal record remain available; do not capture a raw
terminal transcript to recover it.

The updated task-local console uses `backend/bootstrap_diagnostics.py` to publish
`tool_result.json` once, with the process exit code and validated diagnostic record.
The first complete outcome is immutable: cancellation at the closing prompt cannot
replace success, failure or uncertain commit. Absent/invalid diagnostics are marked
missing, rather than inventing false attempted-operation flags. Historical console
copies that still replace the outcome file must not be reused unchanged. A new
session needs a fresh metadata directory; these diagnostics changes do not approve
role recreation, LOGIN activation or a live retry.

Rollback removes an uncommitted row, but a consumed identity value can remain.
Never automatically reset/reseed a sequence. See [PostgreSQL sequence rollback behavior](https://www.postgresql.org/docs/18/functions-sequence.html).
For uncertain commit, use an approved read-only session to reconcile the expected
account, status and role; verify the entered password in memory if authorized,
without printing its hash. Failed HTTP login after commit does not authorize
automatic account deletion or replacement.

The separately approved owner retirement must run after success or failure:
disable LOGIN; confirm the dedicated provisioning session closed (terminate only
that role's remaining session if separately authorized); clear its password;
revoke the six column INSERT grants and table SELECT/schema USAGE/database CONNECT;
then preferably drop the role after checking ownership and unexpected dependencies.
Dropping it also removes its creator membership. Do not use DROP OWNED/CASCADE or
change shared PUBLIC grants. Verify retirement, then remove only its dedicated
protected artifact through the approved secure-file procedure. Preserve the new
application account, runtime/verification artifacts, CA and local `.env`.

Column INSERT privileges cannot impose a one-row limit or force arbitrary SQL to
choose `super_admin`. This workflow relies on a reviewed tool, one operator, no
unrelated concurrent writers, a short activation window and prompt retirement.
SERIALIZABLE protects cooperating transactions, not arbitrary privileged writers;
connection limit 1 is not an administrator security boundary. A database-enforced
single-use capability would require separately approved schema work.

## Subsequent login and validation limits

FastAPI still uses `retail_api_readonly`: login reads and verifies the hash and
activation; sessions/logout remain in memory. The application `super_admin` role
does not elevate the SQL login or enable missing CRUD endpoints. After retirement,
separately verify real login, `/api/auth/me`, product/customer/invoice list/detail,
logout and unauthenticated denial through the existing localhost-only API. Never
override authentication, manufacture sessions or expose the server publicly.

`backend/test_neon_bootstrap.py` uses synthetic SQL dispatch, mocked DPAPI/profile
boundaries and a blocked real driver. It opens no protected artifacts and creates
no credential files. Run the offline runner in [TESTING.md](TESTING.md). The local
bootstrap lab remains skipped. Offline success does not prove catalog SQL/grant
compatibility, actual Windows DPAPI/NTFS integration, PostgreSQL concurrency or live
insertion. Separately approved disposable-lab and live operator stages remain.

## Bounded operator coordinator (offline implementation)

The reviewed coordinator now lives in `tools/neon_admin_coordinator.py`, with
`tools/neon_admin_operator_console.py` as its import-safe interactive companion.
Historical task-directory copies remain unchanged and must not be reused for a
new attempt. Neither module executes on import. A future live run requires fresh
owner approval, explicit `--execute`, and `--metadata-directory` naming a fresh
existing directory outside Git and the PostgreSQL credential directory, protected
to the operator and SYSTEM. The coordinator verifies those access rules before
reading credentials or connecting. No new live attempt is authorized here.

`backend/fingerprint_preflight.py` uses Windows-compatible multiprocessing spawn.
The parent imposes a **900-second total fingerprint deadline**, including child
startup, connection, fetches, local JSON serialization/hashing and clean exit.
Fifteen minutes is a conservative initial ceiling because the interrupted run had
already spent approximately eleven minutes in preflight. It is not a performance
guarantee: exceeding it fails closed and never authorizes a larger window or retry.
Initial and final integrity checks each have their own 900-second ceiling.

Worker limits are connection 10s, statement 30s, lock 3s, transaction 900s, and idle
in transaction 60s. The parent snapshot-holding owner connection has explicit
statement 30s, lock 3s, transaction 930s and idle-in-transaction 930s limits; its
connection limit remains 10s. The longer parent idle limit is needed while the
child imports and reads its exported REPEATABLE READ, READ ONLY snapshot. The
existing write-transaction 60s limit remains in place. The parent still performs
the existing identity, schema, privilege, empty-users and absent-role checks.

The entire original ordered canonical-JSON SHA-256 comparison against the approved
restore report remains mandatory for all eight tables. Each row stream also
computes the existing SHA-256-of-concatenated-row-digests representation from
PostgreSQL's `row_to_json(t)::text`. This preserves the original before/after
business-data comparison while eliminating its redundant initial full scan. The
final worker repeats the full business-data comparison; users are verified by the
existing account reconciliation because provisioning may legitimately add a user.
No historical-baseline-only, sampling or row-count-only integrity policy is used.
There is no integrity-policy relaxation.

Each invocation writes only allowlisted progress to its own `progress.jsonl`:
connection start/end, table start/end, FETCH start/end, local hashing start/end,
and completion. Batch numbers are capped at 10,000 with 10,000 rows per batch;
exceeding that bound fails closed. Elapsed milliseconds, cumulative rows processed,
completion status and explicitly separate coordinator/tool connection flags are
recorded. The FETCH-after count is the number already hashed, not a claim that the
fetched batch has been hashed. No row values, identities, digests, passwords,
connection parameters or exception text are written. A bounded reader thread
keeps even partial pipe messages off the parent's deadline-enforcement thread.

The parent atomically publishes `outcome.json` once before cleanup. Timeout,
cancellation, worker loss, invalid diagnostics and incomplete verification cannot
become success later. An unreported coordinator connection attempt is null
(unknown), never invented as false; provisioning-tool connections are false during
this isolated stage. Existing tool diagnostics and immutable `tool_result.json`
retain their separate meanings and named-confirmation requirements.

Cleanup uses a separate `cleanup.json`: request cooperative cancellation (including
bounded `cancel_safe(timeout=2)` where supported), allow up to 3s for the child to
close, then terminate and wait up to 2s, then kill and wait up to 2s. A reader join
allows an additional 0.1s. Old libpq cancellation may block its daemon watcher;
the parent process deadline and termination do not depend on that watcher. Forced
exit never claims a confirmed database connection close. Server-side timeouts
limit abandoned work, but offline tests cannot prove server session disappearance.
Parent filesystem/OS failures and forced parent termination cannot guarantee a
written cleanup record. No automatic retry or cleanup query reconnect is used.

Role creation and LOGIN activation remain behind successful full preflight.
Success requires every table to finish, valid digests, a clean worker exit and
confirmed connection closure. Run offline verification using
`python -B tools/run_tests.py --offline`; the suite includes synthetic timeout,
cancellation, incomplete-pipe, forced-exit, cleanup and fingerprint-equivalence
tests. No live connection, role creation or account creation is needed for tests.
