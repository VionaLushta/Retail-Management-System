# Disposable PostgreSQL 18.7 integration harness — NOT EXECUTED

Code preparation is not authorization to install PostgreSQL, create/start a
cluster, connect, or run these write tests. No live integration evidence exists.
The production Neon coordinator, its target pins, the active 180006 version check,
and `retail_management_db` remain separate and unchanged.

## Prerequisites and isolation

After separate approval, an operator must obtain verified PostgreSQL **18.7**
binaries in a new location without replacing existing PostgreSQL installations.
Prepare a newly initialized disposable cluster under the operator's resolved
temporary directory, with a fresh 32-character lowercase hexadecimal token:

`<resolved-temp>/retail-pg187-lab-<token>/data`

Do not reuse, copy, restore or repurpose an existing application cluster. Restrict
the parent directory to the operator and SYSTEM (or the operator on Unix), reject
links/junctions, and keep all artifacts outside Git and credential directories.
The cluster must listen exclusively on 127.0.0.1 and/or ::1, on an unused port
49152–65535, and use SCRAM authentication. Never use production credentials.

Required separately provisioned initial objects/settings:

- Cluster name: `retail-pg187-lab-<token>`.
- Initial superuser/owner: `pg187_owner_<token>` with a new disposable password.
- Database: `retail_pg187_lab_<token>`, plus only postgres/template0/template1.
- No other non-predefined roles, public objects, user schemas, foreign servers,
  extensions other than plpgsql, application data, or other client sessions.
- An independently recorded cluster system identifier, obtained by the operator
  while provisioning this new cluster; never infer it from a production target.

The operator must place non-secret `approval.json` in the cluster's parent folder
after checking those conditions. This is the exact manifest shape (placeholders
are not runnable configuration):

```json
{
  "format": "retail-pg187-disposable-v1",
  "token": "<32 lowercase hexadecimal characters>",
  "host": "127.0.0.1",
  "port": 55487,
  "data_directory": "<absolute resolved-temp>/retail-pg187-lab-<token>/data",
  "system_identifier": "<approved new cluster identifier>"
}
```

This harness never creates that manifest, initializes a cluster, creates a
database, or starts/stops a service/container. A marker is an operator attestation,
not cryptographic proof of provenance. The identity, directory, system identifier,
version, cluster name and fresh inventory are independently checked before writes.
The harness cannot defend against a malicious local administrator or a concurrent
privileged actor substituting the approved disposable cluster.

## Offline commands (no connection)

```powershell
.\.venv\Scripts\python.exe -B tools/run_tests.py --offline
.\.venv\Scripts\python.exe -B -m unittest backend.test_pg187_lab
.\.venv\Scripts\python.exe -B tools/pg187_lab.py --check-config
```

Without a manifest, --check-config reports a safe skip. With
`--check-config --manifest <approval.json>`, it validates local metadata, PG_VERSION
and postmaster.pid only, without contacting PostgreSQL. A missing/invalid specified
manifest fails closed; an unavailable approved lab is never replaced with another
target. Ordinary unittest discovery (including --all) leaves integration tests
skipped because their in-memory opt-in is unset.

## Separately authorized execution only

Once the isolated environment and write tests have explicit approval:

```powershell
.\.venv\Scripts\python.exe -B tools/pg187_lab.py --execute --manifest <approval.json>
```

A real terminal must confirm exactly
`RUN SYNTHETIC TESTS IN DISPOSABLE PG187 CLUSTER`, then enter only the disposable
owner password through hidden input. Never put passwords in arguments, chat,
environment files or the manifest. No automatic retry is performed.

Connections ignore ambient PG overrides, use numeric loopback host/hostaddr,
explicit derived database/owner names and bounded timeouts, and verify identity
in READ ONLY mode. Local SCRAM test transport uses sslmode=disable exclusively
inside the disposable loopback lab; it does not test or change Neon TLS policy.
No production bootstrap or coordinator entry point is invoked or patched.

## Prepared coverage and limitations

The suite creates the checked-in eight-table schema and a handful of synthetic
rows only, then tests actual read-only coordinator catalog functions, the reviewed
users-schema audit, restricted NOLOGIN lab roles, SELECT/negative-write privileges,
column INSERT with identity and rollback, SERIALIZABLE mode, exported/imported
snapshots with a concurrent commit, both fingerprint algorithms, digest mismatch
rejection, statement timeout recovery, and NOLOGIN-role retirement/session checks.
Synthetic users are inactive customers with a non-login placeholder hash and are
rolled back; no application super_admin or administrator provisioning is run.

This is not full end-to-end Neon coordinator validation. It does not claim to test
Neon service roles, pinned TLS, real login activation/session termination, Argon2id
provisioning, commit-network ambiguity or a full SERIALIZABLE race. Existing offline
tests cover mocked failure/cancellation supervision. Those additional integration
experiments require separate review and approval; do not bypass production pins.

Historical fingerprints, cross-version serialization equivalence and live Neon
privileges still need separately authorized evidence. Review the outstanding
checks in [the inactive version proposal](NEON_18_7_POLICY_PROPOSAL.md).
The local round-trip baseline is synthetic, not the historical approved baseline.
Index corruption and incremental-backup cautions require review of actual index
types/history and backup tooling; this harness performs no REINDEX/backup/repair.

## Cleanup and failures

Fixture setup is transactional. Class cleanup is registered before fixture writes
and drops only known lab tables (dependency order) and exact token-derived roles,
revoking their schema/database grants first. It uses no DROP OWNED or CASCADE and
does not terminate sessions belonging to another role. Cleanup errors fail the
run. Output hides raw driver exceptions and assertion details; retain only static
result codes/counts, never transcripts, password hashes or row dumps.

The cluster/database and hardened PUBLIC defaults are intentionally not restored
to a reusable state. After every executed run, independently verify zero lab
sessions/roles and have the operator stop and remove only the approved disposable
cluster under a separate cleanup authorization. Inspect resolved paths before any
recursive removal. Forced termination, OS failure or an aborted fixture test can
leave artifacts: never reuse or automatically retry the cluster. No automated
cluster deletion is included. The optional prepared-cluster launcher below handles
only bounded, identity-checked startup/shutdown, never Windows services.

## Windows startup controller correction (offline verified only)

The first isolated attempt's disposable server logged readiness, but its temporary
launcher reported TimeoutExpired before SQL verification. That launcher was
removed during the authorized cleanup; it is not part of `pg187_lab.py`.
It used `subprocess.run(..., capture_output=True)` for `pg_ctl start`.
On Windows Python handles a run() timeout by killing the direct process and then
calling communicate() again without a timeout. A server descendant can keep the
inherited stdout/stderr pipe open after pg_ctl exits. This mechanism is reproduced
using synthetic Python processes; which handle was held in the historical attempt
was not directly traced, so that attribution remains a supported hypothesis.

Use `tools/pg187_process.py` for a future separately approved prepared-cluster
attempt instead of reconstructing the temporary capture_output launcher.
It provides no executable CLI and does not install, initialize, connect or delete.
`run_bounded` redirects control-process stdout/stderr to a new file, stdin to
DEVNULL, disables shell execution, and calls only wait(timeout). It never calls
communicate() or drains pipes. The normal controller wait is at most 40 seconds,
with a separate at-most-2-second reap after killing only the direct controller.
It uses CREATE_NO_WINDOW on Windows. Open output handles in server descendants
cannot keep this process wait blocked on EOF.

`run_prepared_attempt` additionally checks the token-derived installation/data
paths, literal 127.0.0.1 binding and dedicated port, requires execute=True, invokes
an independently implemented disk/binary identity verifier before startup, and
claims a persistent once-only marker. It passes explicit loopback/port/cluster-name
startup options. A successful pg_ctl exit or readiness log alone never authorizes
tests: the supplied readiness verifier must return literal True after READ ONLY
server identity validation and preparation of the lab-only database/manifest.
The test callback must invoke the existing harness with its original terminal
confirmation and hidden password input. Its runner now stops on the first test
failure. No authentication/target assertions may be patched to make a lab pass.

Finally, even timeout, partial startup, cancellation or test failure enters
identity-checked shutdown. The disk verifier must recheck system identifier, data
path, PID/executable and approved binary provenance. If identity is unknown, no
stop command is issued. Otherwise a single bounded fast-stop is allowed, followed
by independent PID/process/listener disappearance verification. Cleanup failure
prevents overall success and requires operator attention, never a retry.
An unreaped startup controller also makes cleanup unverified even if the server
appears stopped, because a still-running controller could complete startup later.
Output files must remain under the protected lab directory and must not contain
passwords; raw contents are never included in result dictionaries or chat. The
same operator/SYSTEM directory protections and log-redaction configuration used
for lab preparation remain mandatory.

No real PostgreSQL startup has validated this correction. Process creation itself
can still be delayed by Windows/security software, and forced controller/OS
termination can prevent the finally block. New installation/initialization
and any new isolated execution still require separate authorization. The permanent
launcher below supplies the independently implemented identity verifiers. The
production Neon coordinator, active version policy,
existing 18.6 cluster and credential configuration are unchanged.

## Permanent entry point and audited integration

The failed historical entry point was a visible PowerShell window invoking
`.venv/Scripts/python.exe -B` on the attempt-local `operator_attempt.py` under
`retail-pg187-install-b83a1b85d4624a3ab8c90bf2e87201e4`. It initialized and launched
the lab before invoking `tools/pg187_lab.py` through runpy. The helper was deleted
with its installation directory after the failed attempt. It did not use the new
controller. `pg187_lab.py` itself remains an already-running-cluster test runner.

Use this permanent entry point for a future separately approved **prepared,
stopped** cluster; do not reconstruct the removed helper:

```powershell
# Local file/config inspection only; no processes or database connections:
.\.venv\Scripts\python.exe -B tools/pg187_launcher.py --check-config --manifest <approval.json>

# ONLY after a new explicit authorization for isolated execution:
.\.venv\Scripts\python.exe -B tools/pg187_launcher.py --execute --manifest <approval.json>
```

The launcher does not download/install binaries, run initdb, register services or
delete directories. Prepare the stopped cluster, protected parent directories,
SCRAM HBA, and approval.json under a separate authorization first. The same manifest
shape is used, but it must exist before startup. A prepared lab database is optional
for this launcher: it can create only the token-derived empty database after
independent read-only identity and fresh-inventory verification of the new cluster.
Direct use of pg187_lab.py still requires the lab database to exist already.

The matching `retail-pg187-install-<token>` directory must contain the externally
verified `binary_verification.json` from artifact preparation. It is a four-element
array, one entry for each of postgres.exe, initdb.exe, pg_ctl.exe and pg_controldata.exe.
Each entry records binary, version (`18.7`), signature_status (`Valid`), publisher
(EnterpriseDB Authenticode subject), and sha256. The launcher independently compares
the bytes, checks AMD64 PE headers, rechecks Windows Authenticode trust/version and
operator/SYSTEM-only protected ACLs, then reads the cluster system identifier using
the verified pg_controldata executable with bounded file redirection. The JSON
record does not replace official-channel archive integrity verification.

`pg187_launcher.main` calls `pg187_process.run_prepared_attempt` directly, with
`VerifiedLab.disk`, `ready`, `stopped` and `tests` bound as callbacks. It requires
the exact terminal phrase `START ONE DISPOSABLE PG187 LAB ATTEMPT` and a hidden
lab-only password. Its test callback invokes the existing pg187_lab.main, retaining
that runner's separate exact confirmation and hidden password prompt. Passwords
are never subprocess arguments, manifest fields, or result data.

Before startup, the callbacks reject a PID file, running lab processes, occupied
port, changed binary, untrusted publisher, mismatched cluster ID or trust HBA.
After startup they independently check actual 180007, database/session identity,
data path, cluster name, READ ONLY mode, system identifier, address and port before
any lab database creation. The fresh lab inventory is checked again before returning
readiness. A readiness log message is never treated as identity verification.

Timeout/error/cancellation paths are owned by the corrected controller. Before
shutdown its callbacks reverify disk provenance and any PID's executable plus the
listener owner. Afterward both the PID file and process/listener inventory must
independently show disappearance. Unknown identity results in no stop command and
a non-success report requiring manual review. No path automatically retries.
The existing once-only marker prevents reuse after partial startup.

Offline launcher regression tests execute the real main-to-controller call path
with mocked OS/SQL/process boundaries, assert start and stop use the corrected
module, and prove failed SQL identity cannot reach CREATE DATABASE or synthetic
tests. Live Windows startup and full Neon compatibility remain UNVERIFIED.
