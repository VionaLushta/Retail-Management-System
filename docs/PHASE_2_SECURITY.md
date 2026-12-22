# Phase 2 security integration

Migration `database/migrations/011_persistent_security.sql` adds two tables. The session table stores a SHA-256 digest of the random cookie, its account, credential version and expiry. The append-only security event table stores actor and target IDs, action, time and role changes. The application writer can append and read audit events. PostgreSQL denies updates, deletes and truncation to that role.

Set `RETAIL_PERSISTENT_SESSIONS=true` in the PowerShell environment that starts the protected backend **after** applying migration 011. The current account writer configuration is required. Disabled mode retains the existing process-local authentication for development fixtures. Enabled mode requires PostgreSQL to respond and does not fall back to memory when the database is unavailable. Existing process-local cookies require a fresh sign-in when changing modes.

## Review in an isolated database

1. Verify that the target is an isolated development database with the existing users table and restricted account writer. Review the additive SQL and schedule a backup before migrating a long-lived environment.
2. Using the isolated database's migration owner and the approved connection configuration, run `psql -X -v ON_ERROR_STOP=1 -f database/migrations/011_persistent_security.sql`. The file starts and commits its own transaction.
3. Set `$env:RETAIL_PERSISTENT_SESSIONS = 'true'` before starting the protected backend with `powershell -File tools/neon_local.ps1 -Mode Start`. Start Vite from frontend with `npm.cmd run dev -- --configLoader runner`. Open `http://127.0.0.1:5173/admin/security` with an authorized Super Admin account.
4. Use two browser profiles with the same dedicated test account. Check the session list, restart the API, verify both sessions still work, then revoke the other session and verify only that browser must sign in again.

The disposable PostgreSQL check uses a fresh cluster, an ephemeral localhost port and synthetic data. Run it from the repository root with:

```powershell
.\.venv\Scripts\python.exe -B -m tools.verify_persistent_security --pg-bin 'C:/Program Files/PostgreSQL/18/bin'
```

## API and scope

The existing login, logout and account security API surfaces remain in place. The new `GET /api/auth/security-audit` returns the latest 50 events and requires Super Admin. Password and credential changes invalidate old sessions using the existing credential version. Explicit revocation and logout also update session records. Security categories beyond login, logout, other-session revocation and role changes remain to be integrated. Retention for expired sessions and audit records needs an operator policy before long-lived deployment.

The disposable integration verifies PostgreSQL grants, persistence, rollback and concurrent revocations. It uses synthetic account lookups for the FastAPI checks. Shared Neon migration and a real browser journey covering all business modules remain pending. Messaging, support, notifications, shipment tracking, settlement, returns and inventory synchronization are outside this delivered increment.
