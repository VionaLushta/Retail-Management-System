# Secure local Neon read-only API startup

## Preparing a missing local runtime profile

If this Windows account has neither the runtime profile nor the CA file, obtain
the existing approved **direct** endpoint and the password for the existing
`retail_api_readonly` role from the project's Neon maintainer through a private
channel. In Neon Console, choose the existing project and branch, Connect,
database `neondb`, role `retail_api_readonly`, and disable Connection pooling.
Do not create/reset roles or use `neondb_owner`. If that role is unavailable,
the maintainer must supply the approved existing access; this helper cannot fix it.

Obtain the approved `neon-isrg-root-x1.pem` certificate file from the maintainer
and place it at `%APPDATA%\postgresql\neon-isrg-root-x1.pem` (create the
`postgresql` directory if absent). This is a public CA certificate, not a private
key or a file exported from Neon. Its bytes must match the CA pin in
`backend/neon_runtime.py`; an arbitrary replacement is rejected. Likewise, the
direct hostname must match the existing endpoint pin. Do not change either pin
to force a different Neon branch/target to work.

In Windows PowerShell 5.1, from this repository root:

```powershell
# Only reports file presence; no network, password prompts or writes:
.\tools\prepare_neon_runtime.ps1
# Explicit local preparation after obtaining the approved certificate and access:
.\tools\prepare_neon_runtime.ps1 -Prepare
```

The second command prompts for the hostname and a hidden database password,
encrypts the password with DPAPI CurrentUser, and creates the exact eight-field
runtime envelope and restricted NTFS directory. It refuses existing profile
directories, endpoint/CA pin mismatches and redirected paths. It never opens a
database connection, rewrites `.env`, creates database roles, or changes data.
If preparation fails after directory creation, have the maintainer inspect that
directory locally; do not overwrite an existing runtime artifact blindly.
Run the preparation under the same Windows user that will start the backend;
another user's encrypted profile cannot be copied as a working replacement.

SMTP continues to use `backend/.env`. Neon does not need a root `.env` or a
plaintext `NEON_API_PGPASSWORD`; start it using `backend.neon_local` below.

Status: source and synthetic offline verification only. A future live startup
requires separate authorization. This command is not administrator provisioning.

From the repository root, in the approved Windows operator account:

```powershell
.\.venv\Scripts\python.exe -B -m backend.neon_local
```

No host, database, password or credential-file arguments are accepted. `--help`
prints static instructions without loading the artifact, connecting or starting
the server. Do not run the startup command merely to test configuration: a future
authorized startup opens a bounded read-only preflight connection before serving.

For an authorized read-only session, set `$env:ACCOUNT_WRITES_ENABLED = 'false'`
in the launcher terminal. This disables the optional account and order writer for
the process even if it is enabled in `backend/.env`. An environment value of
`true` cannot enable writes that are disabled in that file.

## Windows terminal workflow and connection failures

Use two non-elevated VS Code PowerShell terminals on the same Windows machine
and operator account. From the repository root, terminal A can use the helper:

```powershell
.\tools\neon_local.ps1 -Mode Start
```

It refuses an occupied port and runs the exact launcher above in the foreground.
Keep terminal A open. Closing the terminal, Ctrl+C, Windows sign-out, or an
application error can end the process. There is no background daemon or restart
policy. The helper reports the launcher's exit code and never kills another
process. A port becoming occupied between the check and bind still causes Uvicorn
to fail; do not resolve that by killing an unidentified listener.

In terminal B:

```powershell
.\tools\neon_local.ps1 -Mode Verify
# Optional manual equivalent, showing the HTTP error response:
curl.exe --noproxy "*" -i http://127.0.0.1:8000/api/products
```

The helper requires exactly a 127.0.0.1:8000 listener, makes one bounded GET,
discards the body, and accepts only unauthenticated HTTP 401. It does not log in,
read credentials, or establish a direct database connection. A 401 establishes
HTTP reachability and an authentication requirement; it does not independently
verify the listener's identity, authenticated product queries or current database
connectivity. Successful startup of the reviewed launcher separately requires its
database identity/TLS/READ ONLY/privilege preflight to pass. There is no health
endpoint. Do not use a 404 at `/` as proof of startup failure.

`curl.exe --noproxy "*" -i http://127.0.0.1:8000/api/products` is valid PowerShell
syntax. Curl error 7 means connection establishment failed, before HTTP/auth or
product SQL ran; it alone says nothing about Neon health. Codex, remote VS Code,
WSL and containers may have different process visibility or loopback contexts.
Run both commands in the same Windows terminal environment before comparing
results. Do not move the bind address to 0.0.0.0 to work around isolation.

### Successful startup followed immediately by orderly shutdown

The helper invokes Python synchronously with PowerShell's call operator. It does
not detach Python, redirect/close stdin, set a lifetime timeout or send signals.
The launcher similarly blocks in `uvicorn.run`. Installed Uvicorn's server loop
does not read stdin; EOF alone is not a shutdown condition. Its ordinary shutdown
can follow SIGINT/Ctrl+C, SIGBREAK/Ctrl+Break, SIGTERM, or a programmatic exit
request. A clean shutdown log alone cannot identify who requested it. Database
statement/transaction timeouts limit individual database work, not server life.

One controlled diagnostic, only after confirming no listener remains, is to bypass
the PowerShell helper while retaining the exact secure Python launcher. Open a
normal interactive VS Code PowerShell terminal (not a task, output pane, piped
command, or a tool with an execution timeout), and run:

```powershell
.\.venv\Scripts\python.exe -B -m backend.neon_local
```

Leave it untouched for at least 15 seconds after startup. In terminal B run
`.\tools\neon_local.ps1 -Mode Verify`. If it stays up and returns 401, the direct
launcher works in that session and the helper/invoking host warrants investigation.
If it also exits immediately, the helper is excluded as a necessary cause;
terminal control events, Python/Uvicorn or other external process control remain
possible. Record only whether it stayed running, the exit code if it exited, and
static lifecycle lines. This comparison does not prove stdin caused the issue.
Stop a surviving test server with Ctrl+C in terminal A. Do not start a second
instance, ignore stop signals, add an automatic restart loop, or change credentials.

The React/Vite frontend now provides a loopback-only same-origin development
proxy for `/api` to 127.0.0.1:8000 with Host and Origin preserved together.
See [frontend startup and boundaries](../frontend/README.md). Synthetic ASGI tests
verify accepted same-origin login/cookies and rejected foreign origins. No CORS or
backend security changes were made. Real authenticated browser/Neon integration
is still unverified. No database credentials belong in frontend configuration.

The launcher reads only the existing file
`%APPDATA%\postgresql\retail-api-runtime\runtime.json`. It does not create or
modify the file. The required format is `retail-runtime-dpapi-v1`, with the existing
Windows DPAPI CurrentUser encrypted password and exact eight-field environment
envelope. NTFS checks restrict the parent directory and artifact to the operator
and SYSTEM, with inheritance disabled on the parent. Links/junctions, unexpected
fields, duplicate JSON keys, missing credentials and unsupported protection fail
closed. No owner/bootstrap profiles or passfiles are read.

The protected profile must specify the previously approved pinned direct endpoint,
port 5432, database `neondb`, role `retail_api_readonly`, sslmode `verify-full`, and
the pinned CA at `%APPDATA%\postgresql\neon-isrg-root-x1.pem`. Both endpoint and CA
SHA-256 values must match reviewed source constants. The launcher caches one
validated credential snapshot in process memory, rechecking target/role/TLS and
the actual CA bytes before each connection. Changes to the credential artifact
require a separately authorized restart; there is no automatic credential reload
or connection retry.

The process is latched to Neon before profile loading. Failure cannot select local
PostgreSQL instead, even if DB_ENV later changes. The dedicated path sanitizes
ambient PG/API_PG/NEON overrides only inside the process and skips the local .env
loader. Normal startup with DB_ENV=neon_development uses the same protected loader,
startup preflight and mandatory per-session checks; raw environment credentials
cannot bypass it. Conflicting legacy public target settings and plaintext
NEON_API_PGPASSWORD are rejected. The original local profile and its configuration
files remain unchanged.

Every Neon session starts READ ONLY at connection establishment, uses a REPEATABLE
READ, READ ONLY transaction, and verifies actual TLS, database/current/session
identity and read-only state before application queries. Mandatory catalog checks
enforce the approved five-table SELECT set, restricted role attributes, and absence
of table/column writes, schema/database creation, TEMP, sequence access or role
switching/memberships. `verify_privileges=False` cannot disable these Neon checks.
Limits are connection 5s, statement 10s, lock 3s, transaction 30s and idle transaction
15s. Connections are request-scoped and close on success or error; no pool exists.

The backend binds only 127.0.0.1:8000 with one worker, no reload, no trusted proxy
headers and no access logging. It preserves existing local-only middleware,
authentication, permissions and GET routes. It enables no CORS origins, business
writes, migrations, imports, account creation or administrator provisioning.

Startup/profile/session errors expose only static messages. The fixed ACL helper
suppresses PowerShell progress and keeps stderr separate from its JSON stdout;
it never reads passwords. Shutdown clears in-memory application sessions and the
credential cache while retaining the process's Neon-only latch. Python strings
cannot guarantee complete memory zeroization. No password or hash should be
placed in chat, command arguments, logs, .env or version control.

Safe startup diagnostics now log `neon_startup failed stage=... error_type=...`
and a validated five-character SQLSTATE when available. Stages distinguish profile
files/NTFS ACLs, DPAPI CurrentUser decryption, target/CA validation,
`postgresql_connect_tls_authenticate`, session TLS/identity, role attributes,
table grants and forbidden privileges. Fixed `check=` names identify failed
endpoint/CA pins and forbidden grant categories. Raw exception messages, profile
contents, credential values and SQL are never logged. A connection timeout before
PostgreSQL responds cannot establish whether the password or grants are correct;
resolve network/server reachability before recreating the profile or changing roles.

The read-only runtime does not apply the administrator-provisioning server-version
gate. The active provisioning requirement remains **180006**, unchanged. This
launcher neither approves 180007 provisioning nor removes the need for a valid
application login. Real NTFS/DPAPI integration, authenticated HTTP and live startup
of this new path remain unverified until separately authorized.

Offline checks (no live service or database):

```powershell
.\.venv\Scripts\python.exe -B -m unittest backend.test_neon_runtime backend.test_foundation backend.test_auth
git diff --check
```
