# Local Neon development startup

Local application startup is pinned to the isolated Neon branch
`retail-development`. The compatibility module `backend.neon_local` and the
PowerShell helper `tools/neon_local.ps1` both invoke
`backend.neon_development_local`; neither selects the `retail-api` profile.
`backend.main` rejects the production profile unless `APP_ENV=production`, so
restarting the application or computer does not silently switch local writes to
production.

## Start the workspace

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
`powershell -File tools/start_local.ps1` starts both services and opens the same
sign-in page. The backend binds only to `127.0.0.1:8000`.

The backend launcher clears ambient `PG*`, `API_PG*`, and `NEON_*` target
overrides before starting. It verifies the pinned Neon endpoint and CA, exact
branch ID, read-only role, account-writer role, TLS and required grants. A failed
check prevents the server from starting. The account writer independently
checks the development branch ID before each write connection. No startup
command edits `.env`, changes production settings, or falls back to another
database.

## Protected profile

The development reader profile is stored under
`%APPDATA%\postgresql\retail-development-runtime\runtime.json`, encrypted with
Windows DPAPI for the preparing Windows user. `tools/prepare_retail_development_runtime.py`
uses the authenticated Neon CLI profile to prepare it; it prints no connection
string or password. Run it only as the same Windows user that will start the
backend. The account writer password remains in the existing protected local
account-writer configuration and is never passed on a command line.

`tools/prepare_neon_runtime.ps1` refers to the separate `retail-api-runtime`
artifact. It is not a local-development setup or startup command; preserve it
for separately authorized production-runtime operations.

## Manual start and verify

The helper can start the same development backend in the foreground:

```powershell
.\tools\neon_local.ps1 -Mode Start
```

Keep that terminal open. In a second terminal, verify the unauthenticated API
response:

```powershell
.\tools\neon_local.ps1 -Mode Verify
```

The check expects HTTP 401 from `/api/products`; this confirms the listener
requires authentication. `/api/ready` separately checks the protected
read-only database connection. Never resolve a failed preflight by changing
the branch pin, disabling a check, exposing credentials, or selecting the
production profile.
