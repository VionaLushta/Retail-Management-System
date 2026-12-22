# Backend

## Account email notifications

To test the existing SMTP transport manually while Neon is unavailable, run from
the repository root in an interactive terminal:

```powershell
.\.venv\Scripts\python.exe -B -m backend.smtp_probe
```

Enter one authorized test recipient address at the hidden prompt. This makes one
real SMTP attempt using `backend/.env`, with no automatic retries, FastAPI startup, database
connection or account lookup. `SMTP_TEST_ACCEPTED` means Gmail accepted the
message, not verified inbox delivery; check inbox/spam. On failure, inspect
`account_email failed stage=... error_type=...` or `smtp_disabled`.
This does not verify customer login notifications. `--help` sends nothing, and
noninteractive execution is refused. Offline tests:
`python -B -m unittest backend.test_smtp_probe backend.test_email_service`.

Gmail SMTP notifications now cover all four real roles. Account creation, password
change and one-use password reset are implemented with a separate opt-in writer.
See [Account security setup, migrations and verification](../docs/ACCOUNT_SECURITY.md)
for the current contract. No migration, role provisioning or account write
occurs at startup.

SMTP reads only `backend/.env`: `SMTP_ENABLED`, `SMTP_USERNAME`, and
`SMTP_APP_PASSWORD`. Preserve these settings when adding the separate writer's
`ACCOUNT_WRITES_ENABLED`, `ACCOUNT_DB_PASSWORD` and the public `FRONTEND_URL`.
Google App Password spaces are removed in memory. Gmail uses port 587, STARTTLS
and verified TLS; transport failures log only stage/exception class.

Successful credential logins schedule exactly one notification for the stored
account email. `/me`, failed logins, logout and demo do not send. Background email
uses bounded retries for explicit temporary rejections and known pre-send
transport failures. An ambiguous send is recorded as `outcome_unknown` and
does not retry. There is no durable queue. `smtp_accepted` means Gmail
accepted the submission. Inbox delivery is verified separately. Logs include
safe stage and exception type, without SMTP response contents.

Start with [Backend onboarding](../docs/BACKEND_ONBOARDING.md),
[API contract](../docs/API_CONTRACT.md) and [testing](../docs/TESTING.md).

The application is `backend.main:app`. The approved local launcher is
`python -B -m backend.main`, binding only `127.0.0.1:8000`, with proxy-header
trust disabled. Swagger is `/docs` and the generated schema is `/openapi.json`.
`APP_ENV` also accepts `production` with the protected startup gates described in the [production runbook](../docs/PRODUCTION_BLOCKER_RESOLUTION.md).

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
standalone products/customers or manage invoices/users.

Customer checkout uses the protected Neon launcher and the existing account
writer. Apply [the order migration](../database/migrations/002_customer_orders.sql)
after the account migrations and writer grants. See the
[checkout API contract](../docs/API_CONTRACT.md#availability-and-authentication)
for the request and receipt. Pay-on-delivery orders are stored separately from
historical invoices.

Each newly saved order queues one confirmation to the customer's account email
after commit. It includes the order reference, test courier, selected payment
method and saved line prices. Delivery address and phone stay out of the email.
Replaying an order request
returns its receipt without sending a duplicate. Set `SMTP_ENABLED`,
`SMTP_USERNAME` and `SMTP_APP_PASSWORD` in `backend/.env` to enable delivery.
