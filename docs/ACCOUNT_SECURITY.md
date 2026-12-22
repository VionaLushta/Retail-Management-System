# Account lifecycle and email notifications

Concrete administrator order, safe SQL checks, writer connection sources and
step-by-step Chrome verification: [Administrator checklist](ACCOUNT_ADMIN_CHECKLIST.md).

Implemented in FastAPI/Python with the existing Argon2id password rules, cookie
sessions, same-origin checks and best-effort Gmail SMTP transport. Neon read
readiness and writer grants can be checked without modifying application data.
Writer authentication and end-to-end writes require an isolated test target.
No migration, role change, account write or real email is performed by tests or startup.

## Required operator work before live use

1. Check read readiness using the dedicated Neon launcher and `GET /api/ready`.
   Keep the current endpoint/CA pins, `verify-full` and readonly runtime unchanged.
2. Review/backup the existing branch and apply `database/migrations/001_account_security.sql`
   using an authorized migration operator, never `retail_api_readonly`. It adds
   `users.credential_version` and the `password_reset_tokens` table/index. The
   migration deliberately refuses to silently reuse an existing column/table.
   The checked-in original schema dump remains a historical baseline; apply this
   migration after it on an isolated development copy as well.
3. Have the database administrator separately provision/review the existing
   `retail_account_writer` LOGIN role with NOINHERIT, NOSUPERUSER, NOCREATEDB,
   NOCREATEROLE, NOREPLICATION, NOBYPASSRLS and no role memberships. Review the
   **separate** `001_account_writer_grants.sql` before applying its narrow column
   grants. No role/password is created or privilege automatically expanded by code.
   Inherited PUBLIC database CREATE/TEMP or schema CREATE rights must be reviewed
   by the administrator: the writer fails closed if present. Do not revoke shared
   PUBLIC privileges blindly. The readonly role gets no access to reset tokens
   and no new write privileges.
4. Add these settings manually to the existing `backend/.env`, preserving SMTP:

   ```dotenv
   ACCOUNT_WRITES_ENABLED=true
   ACCOUNT_DB_PASSWORD=THE_SEPARATE_ACCOUNT_WRITER_PASSWORD
   FRONTEND_URL=http://127.0.0.1:5173
   ```

   The template defaults to writes disabled. The writer uses the approved host,
   database and CA from the existing protected Neon runtime profile, with its own
   `retail_account_writer` password. Neither operator nor readonly passwords are
   accepted as a substitute for writer access. No database secrets belong in VITE
   settings. `FRONTEND_URL` must be an origin only (no credentials, path, query or
   fragment); HTTP is allowed only on loopback, otherwise HTTPS is required.
5. Restart with `.\.venv\Scripts\python.exe -B -m backend.neon_local`, and start
   the frontend normally. Migration is required for login/session credential
   version checks even when account writes are disabled. There is no automatic
   migration or fallback to a different database.

## Isolated Neon verification

Use an operator-approved branch with a direct endpoint, synthetic data and
separate test-role passwords. The checked-in runtime pins the existing endpoint,
so the isolated target needs its own reviewed test runtime and endpoint pin.
Keep its credentials and configuration separate from the normal runtime. Run
with SMTP disabled or captured locally. Configure two distinct restricted roles
and verify the schema and grants on the isolated target before the first write.
The local PostgreSQL profile cannot open the Neon account writer.

Team edits, deactivation and reactivation require the column grants in
`database/migrations/004_team_management.sql`. Apply the migration with the
owner on the isolated branch before running the team integration checks:

```powershell
$testBranch = (Get-Content -Raw "$env:APPDATA\postgresql\retail-neon-test-target.json" | ConvertFrom-Json).branch_id
.\.venv\Scripts\python.exe -B -m tools.verify_neon_write_test --team $testBranch
```

The CRUD controls use the existing Super Admin permissions. Deactivation keeps
the account and its foreign-key references, blocks sign-in and invalidates any
existing sessions and reset links. Super Admin cannot edit or deactivate their
own account using the team endpoints.

The integration runner uses the direct endpoint reported for the isolated
branch and the pinned CA. It
opens only an in-process HTTP test client, captures email in memory and
leaves the normal runtime profile untouched. Put the distinct test role
passwords in `%APPDATA%\postgresql\retail-neon-test.pgpass` under your Windows
profile, one line for each of `retail_api_readonly` and `retail_account_writer`.
Use the libpq `host:port:database:role:password` format with the test hostname,
port 5432 and database `neondb`. Escape colons and backslashes in passwords
with a backslash, and restrict the file to your Windows user.

Keep the endpoint and branch ID in the separate file
`%APPDATA%\postgresql\retail-neon-test-target.json`. Confirm the pair against
Neon Console before entering it, and restrict access to the current Windows
user using a protected ACL. Use this format with local values only:

```json
{"host":"DIRECT_TEST_HOSTNAME","branch_id":"TEST_BRANCH_ID"}
```

The runner rejects the protected runtime endpoint, pooled connections, loose
target-file permissions and passfile records for other hosts. Write modes
require the matching branch ID and run a synthetic-data preflight.

Run the preflight from the repository root. It checks TLS, the role grants,
the needed schema and the synthetic data boundary using SELECT statements.

```powershell
.\.venv\Scripts\python.exe -B -m tools.verify_neon_write_test
```

If the preflight reports a missing product, select the test branch in the
Neon SQL Editor and seed this single fixture using the branch's owner role:

```sql
INSERT INTO public.products (stock_code, description, unit_price, is_active)
VALUES ('CODEX-E2E-250', 'Synthetic checkout fixture', 2.50, true)
ON CONFLICT (stock_code) DO NOTHING;
```

The explicit execution mode repeats preflight and then commits synthetic
accounts and orders. It checks persistence using a fresh HTTP client with the same session cookie
and replays the same order reference to check deduplication.

```powershell
$testBranch = (Get-Content -Raw "$env:APPDATA\postgresql\retail-neon-test-target.json" | ConvertFrom-Json).branch_id
.\.venv\Scripts\python.exe -B -m tools.verify_neon_write_test --execute $testBranch
```

## Endpoints and UI

All POST routes preserve existing same-origin and local-only checks. Inputs
reject extra fields; new passwords follow the existing 12–128 character,
512 UTF-8 byte limit. Email identity remains exact and case-sensitive.

| Endpoint | Request | Result |
| --- | --- | --- |
| POST `/api/auth/register` | first_name, last_name, email, password | 201 AuthUser, always customer; no automatic login |
| POST `/api/auth/accounts` | registration fields plus role | 201 AuthUser; requires authenticated `users:create` (super_admin) |
| PATCH `/api/auth/accounts/role` | email, role | 200 AuthUser; requires an authenticated Super Admin and cannot target the actor's own account |
| POST `/api/auth/login` | email, password | 200 AuthUser/cookie; exactly one notification attempt for each existing real role |
| POST `/api/auth/change-password` | current_password, new_password | Authenticated self only; 200, all own sessions invalidated |
| POST `/api/auth/forgot-password` | email | 202 generic message for eligible, absent, inactive and unavailable-storage cases |
| POST `/api/auth/reset-password` | token, new_password | 200 on consumption; 400 invalid/expired/used link; 422 invalid payload |

Real roles are `super_admin`, `supervisor`, `payment_admin`, `customer`.
Existing `payment_admin` accounts can sign in. Account creation and role changes
offer `super_admin`, `supervisor` and `customer`.
`expense_demo` is not a database role and never gets real account operations.
The public form cannot choose a staff role. Super Admin has a separate Create
account link; all authenticated roles can change their own password. The existing
business CRUD/demo forms are otherwise unchanged. Customer registration creates
only an application user; it never links historical customer/invoice records by
email or guesses ownership. An unlinked customer has no historical invoices.

The login page links to `/register` and `/forgot-password`; `/reset-password`
reads a token from the URL **fragment** into component memory and removes the
fragment with replace navigation. No password/token is persisted in browser
storage. Referrer policy is `no-referrer`. A successful change/reset clears the
UI session and asks for a new login.

In the Super Admin dashboard, open **Team & access → Change account role**.
Live role changes require the configured account writer and the separately
reviewed `database/migrations/002_account_role_grant.sql`. Apply that grant with an
authorized database operator. The original writer grants continue to support
the existing account operations. An effective role change signs out the target
and invalidates their pending reset links. Their next successful sign-in sends
the usual login notification.

## Transaction and security behavior

Welcome/change/reset confirmation emails are scheduled only after commit. SMTP
failure never rolls back a completed account operation. Recipients always come
from the corresponding stored account; SMTP_USERNAME is the sender only. Login
notifications occur only on successful credential authentication, never on `/me`,
logout or a token refresh (there is no refresh endpoint).

Reset tokens contain 32 cryptographically random bytes (43 URL-safe characters),
expire after 15 minutes, and only their SHA-256 hashes are stored. Requests use a
configured frontend origin, never the incoming Host header. Issuing a new token
invalidates older outstanding tokens for that user. User rows are locked before
token updates; reset consumption, password update, credential-version increment
and token invalidation commit together. Concurrent consumption has one winner.
Password changes invalidate all pending reset tokens too.

Sessions carry the credential version from login. `/me` and protected endpoints
re-read it from the database, so stale concurrent login sessions are rejected
even if they were inserted after in-memory revocation. No password/hash is
returned in AuthUser. Existing application roles/activation are rechecked.

Rate limits apply separately per operation: 5/account, 30/socket peer,
100/global per 15 minutes, with bounded hashed-key state. They are process-local
and reset on restart, consistent with the existing single-process launcher.
Password hashing/verification uses the existing bounded concurrency semaphore.
Forgot requests perform account lookup and email work in a contained background
task; public 202 responses do not reveal whether lookup or delivery succeeded.

Background email delivery makes at most three SMTP attempts with delays of
0.5 and 1 second, only for temporary refusals or known pre-send transport
failures. Retries reuse one Message-ID. If the connection drops or times out
while submitting the message, the outcome is unknown and no retry is made.
SMTP acceptance is recorded only after the server acknowledges the message.
There is no durable queue across application restarts or inbox receipt
verification. Order confirmation excludes delivery contact data and states
that payment is not confirmed. Expired/consumed token rows are retained; an operator should
schedule reviewed cleanup, never grant cleanup/DELETE to the runtime implicitly.

## Verification and manual live checks

Offline (all database/account/SMTP fixtures are synthetic):

```powershell
.\.venv\Scripts\python.exe -B -m unittest backend.test_accounts backend.test_auth backend.test_email_service backend.test_smtp_probe backend.test_foundation backend.test_neon_runtime frontend.tests.test_proxy_contract
cd frontend
npm.cmd test
npm.cmd run build
```

After Neon connectivity, migration and writer provisioning are verified:

1. Register a new test customer with an address you control. Confirm a committed
   user and one welcome email; do not reuse historical customer records.
2. With authorized test accounts for each real role, log in and check exactly one
   `account_email smtp_accepted`. `/me`, refresh and wrong passwords must not send.
3. Change your password using a wrong current password (no change/email), then a
   correct one (confirmation, all old sessions rejected, only new password works).
4. Request reset for known and unknown emails: public response must match. Open
   the known account's link, reset once, retry the same link (must fail), and
   verify all previous sessions fail. Test expiry on an isolated database, never
   alter shared users/tokens merely to make a test pass.
5. Temporarily use an invalid SMTP App Password locally and repeat creation or
   change with your test account: the committed operation succeeds, delivery logs
   a safe stage/type. Restore SMTP manually. Never publish secrets or reset links.

No live account lifecycle integration is claimed until those checks actually pass.
