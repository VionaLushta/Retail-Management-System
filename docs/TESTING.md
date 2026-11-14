# Testing without altering PostgreSQL

Validated Python version: 3.12.10. Install dependencies from
`backend/requirements-dev.txt` (it includes the root pinned requirements).

## Offline default: no PostgreSQL installation or credentials

```powershell
.\.venv\Scripts\python.exe -B tools/run_tests.py --offline
```

This discovers all tests, explicitly excludes the current PostgreSQL integration
cases, and rejects unexpected live psycopg connections. It includes route/auth
tests using synthetic in-memory fixtures, importer policy/authorization tests,
and test-only SQL mocks. No fixture account can authenticate to the real API.
The launcher test briefly starts/stops its own localhost API on port 8000; make
sure that port is free. It never stops a server you already had running.

Excluded integration cases are printed. They are the real runtime-connection
case in `backend.test_api` and the `backend.test_schema_mapping` module. Do not
describe offline success as proof of a real database connection.

## Full relevant suite: maintainer SELECT-only integration

With an existing approved database and a correctly configured local root `.env`:

```powershell
.\.venv\Scripts\python.exe -B tools/run_tests.py --all
```

The runner permits real PostgreSQL connections only when they explicitly set
`default_transaction_read_only=on`. Unit-test database mocks remain mocks. The
suite tests current schema mappings and restricted runtime access without
inserting real application users or executing an importer.

`backend.test_bootstrap.BootstrapLabTests` is deliberately skipped in ordinary
runs. It can write accounts only when a separately approved isolated-cluster
harness explicitly supplies its in-memory lab configuration. Do not enable it
against the main database or treat its skip as a missing ordinary dependency.

The runner sets bytecode suppression for its child launcher. Cache files are
ignored as an additional safeguard. An existing Starlette/httpx test-client
deprecation warning is nonblocking; dependency changes need their own review.

## Contract verification

`docs/openapi.json` is a generated snapshot of `backend.main.app.openapi()`.
It contains schemas and routes, not database records or credentials. After an
approved API change, regenerate it using the pinned dependencies and update the
human contract and synthetic examples together. Do not modify application auth
or install an identity override in a launcher to make a test pass.

## Phase 3 foundation checks

`backend/test_foundation.py` covers local/Neon profile isolation, fail-before-driver
validation, TLS downgrade rejection, immutable default-deny permissions, supervisor
write denial, payment administrator restrictions, and invoice customer redaction
without fetching personal details. Driver calls are mocked; fixtures are synthetic
SQLite in memory. Run through the offline runner above, which rejects unexpected
real Psycopg connections. Existing live integration and bootstrap lab tests remain
excluded/skipped. No Neon connectivity, certificate or grant validation is implied.

## Neon-only bootstrap tests (offline)

The same offline runner automatically discovers `backend/test_neon_bootstrap.py`.
Each test blocks the real Psycopg driver; transactional cases replace it with
synthetic SQL fixtures. Profile reads, NTFS metadata and DPAPI boundaries are mocked.
No protected artifact is opened or created. Tests cover target/CA pins, profile/ACL
failures, creator-membership direction, effective grants, schema drift, nonempty
users, one parameterized INSERT, precommit verification, rollback, serialization
errors, uncertain commit, terminal/getpass gates and secret redaction. Original
Argon2id validation is also exercised offline.

Do not run the bootstrap execution command to test installation. Do not configure
the existing local write-lab against Neon. Mocks do not validate PostgreSQL catalog
SQL or effective grant behavior; approved disposable-lab and live operator stages
remain separate. See the [runbook](NEON_ADMIN_PROVISIONING.md) for reconciliation
and retirement.

`backend/test_bootstrap_diagnostics.py` adds full-CLI tests with actual `main()` and
`create_first_admin()` calls; only terminal/profile/cryptographic boundaries and
the PostgreSQL driver are fixtures. They check exact confirmation, all input
gates, read-only/SERIALIZABLE failure stages, connection/INSERT/commit attempted
flags, commit acknowledgement, uncertain outcomes and secret redaction. The real
driver remains blocked. Coordinator tests publish only synthetic status JSON in
temporary directories and verify atomic first-writer-wins outcomes, including
later cancellation and concurrent publication. No credential files are created.
