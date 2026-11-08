# Backend developer onboarding

## What works now

The Python backend, synthetic fixtures, importer unit tests, API schemas and
OpenAPI snapshot can be developed without a PostgreSQL server. The shared hosted
API, durable shared sessions and individual application accounts are not yet
provisioned. Keep production credentials off your workstation.

After the owner publishes this reviewed layout:

```powershell
git clone https://github.com/VionaLushta/Retail-Management-System.git
cd Retail-Management-System
git switch -c backend/initial-setup
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -B tools/run_tests.py --offline
```

On macOS/Linux substitute `python3.12` and `.venv/bin/python`. No `.env` is needed
for these tests. Do not run `schema.sql`, database importers or bootstrap tools.

## Code map

| Module | Responsibility |
| --- | --- |
| `backend/main.py` | App lifecycle, local access boundary, errors, headers |
| `backend/auth.py` | Argon2id login, in-memory sessions, origin checks, RBAC |
| `backend/database.py` | Root environment loading, SELECT-only privilege gate |
| `backend/routes.py` | Paginated SELECT queries and invoice joins/totals |
| `backend/schemas.py` | Validated request/response models |
| `backend/test_fixtures.py` | Synthetic, in-memory API fixtures |

## Developing changes

Read the [API contract](API_CONTRACT.md). Coordinate response changes with the
Frontend developer. Monetary values stay decimal strings; missing historical
identity fields stay null; source customer IDs stay opaque strings.

Use fixture tests for local route behavior. Real integration will run in an
approved shared development environment using server-side restricted secrets.
Direct access to a remote development database, if ever needed, needs separate
approval; the standard workflow does not distribute SQL credentials.

You may start `python -B -m backend.main` for local `/docs` and `/openapi.json`
without a database. That is not a database-backed offline demo. There is no
default login and no automatic runtime fixture mode. The checked-in test
overrides are never installed by the real application.

For approved live read-only integration, see [testing](TESTING.md). Use a local
root `.env` copied from `.env.example` only after receiving appropriately scoped
configuration securely. Never use an operator account as the normal API role.

## Review boundaries

Database schema, permissions, imports, first administrator creation, new write
routes, deployment and authentication changes require owner approval. Do not
weaken localhost, role or credential guards to obtain shared access. Hosted
deployment needs an explicitly reviewed environment/trusted-proxy/cookie/session
design first. Open a pull request for your branch; do not assume permission to
commit production artifacts, share passwords or push directly to main.
