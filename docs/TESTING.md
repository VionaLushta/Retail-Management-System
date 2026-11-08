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
