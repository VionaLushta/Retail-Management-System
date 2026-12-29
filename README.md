# Retail Management System

[Local Kafka setup and SQL compatibility](docs/KAFKA.md)

Retail Studio is a React/Vite and FastAPI retail workspace backed by PostgreSQL.
It includes customer shopping, dispatch and courier operations, finance, private
communication and Super Admin business intelligence. Historical GBP invoices and
operational EUR transactions use separate reporting sources.

The application supports an isolated, labeled university demo without an active
database. Live access requires real authentication and restricted PostgreSQL
roles. See the [final handover](docs/FINAL_RELEASE_HANDOVER.md) for installation,
the migration and rollback procedures, architecture, and sign-off gates.

## Start here

| Responsibility | Instructions |
| --- | --- |
| Backend developer | [Backend onboarding](docs/BACKEND_ONBOARDING.md) |
| Frontend developer | [Frontend onboarding](docs/FRONTEND_ONBOARDING.md) |
| API integration | [API contract](docs/API_CONTRACT.md), [OpenAPI snapshot](docs/openapi.json), [synthetic examples](docs/examples/) |
| Verification | [Testing](docs/TESTING.md) |
| Database maintainer | [Database operations](database/README.md) |
| Publication review | [Publication checklist and file manifest](docs/PUBLICATION_READINESS.md) |

## Repository structure

```text
backend/           FastAPI application, authentication, schemas, fixture/API tests
database/          Schema-only export, guarded maintenance tools and their tests
docs/              API contract, synthetic examples, onboarding and publication review
frontend/          React/Vite application, isolated demos and frontend tests
tools/run_tests.py Offline/full test runner with live PostgreSQL safety checks
.env.example       Empty-credential configuration template; not a provisioned account
requirements.txt   Pinned Python application dependencies
```

## Quick start without PostgreSQL

After the reviewed project has been committed and pushed, clone the repository:

```powershell
git clone https://github.com/VionaLushta/Retail-Management-System.git
cd Retail-Management-System
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -B tools/run_tests.py --offline
```

On macOS/Linux use `python3.12 -m venv .venv` and `.venv/bin/python` instead.
No `.env`, PostgreSQL service, raw dataset, dump or database password is needed
for the offline suite. Python fixture databases are in memory only. The psycopg
binary dependency is a client driver; installing it does not install a PostgreSQL
server. Dependencies must be downloaded unless already cached.

To inspect the live-generated local API documentation without database setup:

```powershell
.\.venv\Scripts\python.exe -B -m backend.main
```

Open `http://127.0.0.1:8000/docs`. This starts the local API, not an authenticated
data service. Business endpoints require a real application session and suitable
database access. There are no default accounts. Use the checked-in contract and
synthetic examples for UI work until shared development access is approved.

## Development workflow

### Start the isolated Neon development workspace (Windows)

Use the branch-pinned `retail-development` profile for local application work.
Do not start local development with `backend.main` or a production runtime
profile. The development launcher clears ambient PostgreSQL/Neon target overrides,
checks the pinned branch and restricted reader/writer roles, and refuses startup
if any preflight fails. It binds only to `127.0.0.1`.

In terminal A from the repository root:

```powershell
.\.venv\Scripts\python.exe -B -m backend.neon_development_local
```

In terminal B:

```powershell
Set-Location frontend
npm.cmd run dev -- --configLoader runner
```

Open `http://127.0.0.1:5173/login`. The convenience command
`powershell -File tools/start_local.ps1` starts those same isolated services and
opens the sign-in page. `tools/neon_local.ps1 -Mode Start` is a compatibility
helper that invokes the same branch-pinned development launcher. The production
runtime profile is accepted only when `APP_ENV=production`; local startup fails
closed if it is selected explicitly.

1. Start a branch such as `backend/invoice-search` or `frontend/invoice-table`.
2. Agree on API schema changes together; preserve decimal strings and nullable
   historical fields. Update the OpenAPI snapshot and contract when routes change.
3. Run offline tests before requesting review. Maintainers additionally run the
   read-only PostgreSQL integration suite against an explicitly configured target.
4. Use pull requests. Database/schema, authentication, hosting and permission
   changes require explicit owner review. Do not push directly to `main` by habit.
5. The application does not run importer/bootstrap scripts during build or startup.
   Never add them to a deployment start command.

Frontend clients receive an approved API URL and individual application accounts,
not PostgreSQL credentials. A shared development API/database is a later phase;
it is not already available merely because the Git repository can be cloned.

## Local configuration and secrets

Only a maintainer or explicitly authorized backend environment needs database
configuration. Copy `.env.example` to a local root `.env` only when that access is
available. Keep ordinary API credentials separate from operator credentials.
`backend/database.py` loads the root file for the local read profile. Existing
process environment variables take precedence. The protected Neon read profile
uses its dedicated launcher and Windows runtime file. `backend/.env` configures
SMTP and the optional account writer. See [Neon startup](docs/NEON_LOCAL_STARTUP.md).

`GET /api/ready` checks the read-only connection and required read schema.
The API documentation can still open when this check returns HTTP 503.

Never commit `.env`, real passwords, tokens, private keys, dumps, datasets,
credential files or generated execution reports. The examples contain no real
credentials and create no roles. Backups and audit evidence are maintained
privately outside the repository. Ignore rules do not remove older Git history;
the publication review describes the existing historical artifacts.

## Verified dataset state

Recorded imported counts: 4,372 customers, 4,070 products, 25,851 invoices and
538,438 invoice items. Staging retains all 541,909 source rows, including 49 held
invoices / 3,471 rows excluded from normalized transactions. These counts are
historical verification evidence, not a command to import again or a permanent
test requirement once approved application features add data.

Users, payments and payment documents were not generated from the source dataset.
The first administrator and subsequent teammate accounts require separate approval.
Account lifecycle routes and restricted staff creation now require the reviewed
[account migration and separate writer](docs/ACCOUNT_SECURITY.md). Signed-in
customers can place pay-on-delivery orders after applying the
[order migration](database/migrations/002_customer_orders.sql).

## Dataset attribution and code licensing

Chen, D. (2015), **Online Retail**, UCI Machine Learning Repository.
DOI: [10.24432/C5BW33](https://doi.org/10.24432/C5BW33).
[Dataset](https://archive.ics.uci.edu/dataset/352/online%2Bretail), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The source has historical customer identifiers and transaction information.
Dataset attribution does not assign a license to this application's code; no
application LICENSE file has been selected yet.
