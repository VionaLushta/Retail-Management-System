# Backend

Start with [Backend onboarding](../docs/BACKEND_ONBOARDING.md),
[API contract](../docs/API_CONTRACT.md) and [testing](../docs/TESTING.md).

The application is `backend.main:app`. The approved local launcher is
`python -B -m backend.main`, binding only `127.0.0.1:8000`, with proxy-header
trust disabled. Swagger is `/docs` and the generated schema is `/openapi.json`.
`APP_ENV` currently accepts only `development`, `local` or `test`.

For a separately authorized Neon read-only local startup, use
`python -B -m backend.neon_local`. See [secure local Neon startup](../docs/NEON_LOCAL_STARTUP.md).
It loads the existing protected DPAPI runtime artifact, enforces target/CA pins
and the exact read-only role, and never falls back to the local database.

Application sessions are stored in memory in one process. Every protected
request re-reads the real user's activation and role. Passwords use Argon2id;
session cookies are HttpOnly, SameSite=Strict, and local-development-only
(`secure=False`). No CORS origins are enabled, and authentication requires a
matching Origin when supplied. Do not expose this launcher publicly or assume
that changing its bind address is sufficient for shared hosting.

The root `.env` is optional for offline work. Live database dependencies enforce
READ ONLY, SELECT-only credentials and timeouts. `API_PGUSER` / `API_PGPASSWORD`
override operator credentials. Do not grant write privileges to the API role to
work around its privilege gate. Runtime database configuration is validated by `backend/config.py`.
The default local profile preserves existing PG settings; `DB_ENV=neon_development`
uses the protected runtime artifact and requires pinned certificate/hostname
verification. Plaintext NEON_API_PGPASSWORD overrides are no longer accepted;
matching legacy public target settings are optional, conflicting values fail.
See [the profile contract](../docs/API_CONTRACT.md#read-only-database-profiles-phase-3-step-1).

There are no default application accounts. `bootstrap_admin.py` is an
operator-only, explicitly gated tool. It requires a separately provisioned
restricted bootstrap role, an empty users table, interactive hidden passwords,
and a literal confirmation. Do not run it as part of onboarding or use the
database operator/runtime role with it. The historical role/privilege procedure
is in [the security plan](../database/POSTGRESQL_SECURITY_PLAN.md); its current
target and prerequisites must be reviewed before any authorized future use.

Neon uses the separate operator-only `bootstrap_neon_admin.py` described in the
[Neon provisioning runbook](../docs/NEON_ADMIN_PROVISIONING.md). It pins the direct
endpoint/CA, reads a separately provisioned DPAPI/NTFS-protected bootstrap profile,
requires hidden interactive input and named confirmation, and audits the temporary
role before one transactional INSERT. It never uses `retail_api_readonly` to write.
Implementation/offline tests do not authorize creating its role/profile or running
it live. The existing local bootstrap is unchanged.

Backend/Frontend must jointly review any change to hosting, cookies, trusted
proxies, origins, sessions or role behavior. P0 collaboration preparation does
not make those changes or provision users.

The approved capability matrix is centralized in `backend/permissions.py`.
Supervisor is read-only. Payment administrators read invoices (customer details
withheld) and have future payment-management capabilities; they cannot access
standalone products/customers or manage invoices/users. No business writes are enabled.
