# Backend: local authenticated read-only API

From `Retail-Management-System` in the VS Code PowerShell terminal:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m backend.main
```

The launcher binds only to `127.0.0.1:8000`, disables forwarded-header trust and
access logging, and provides Swagger at `http://127.0.0.1:8000/docs`. Keep this
launcher local. Authentication and RBAC are enforced; production deployment is not supported.
`APP_ENV` must be `development` (default), `local` or `test`; other values stop
startup. Requests from non-loopback peers or unapproved Host headers are rejected.
No CORS origins are enabled; the frontend is outside this phase.

Configuration comes from environment variables, with the root `.env` as a local
fallback. Existing environment values take precedence. Required: `PGDATABASE`
(`retail_management_db`) and `PGUSER`; connection/authentication uses `PGHOST`,
`PGPORT`, `PGPASSWORD`, and optionally `PGSSLMODE`. Optional `API_PGUSER` and
`API_PGPASSWORD` override the backend credentials without changing importer
credentials. Never commit these values or put them in command-line arguments.

The approved `retail_api_runtime` role is now configured locally through
`API_PGUSER`/`API_PGPASSWORD`; the importer credentials remain separate.
**Normal API connections reject administrative or writable credentials with a
sanitized 503**. The runtime role needs SELECT on users, customers, products, invoices and invoice_items, schema
USAGE and database CONNECT. It must not own tables, create objects, write rows,
have elevated role flags, or be able to SET ROLE to a privileged role. No roles,
grants, ownership or tables are changed by the application. All connections
remain READ ONLY, including login and per-request user/role lookup.

| Endpoint | Result |
| --- | --- |
| `/api/products` | Product page; search stock code or description |
| `/api/products/{product_id}` | Product or 404 |
| `/api/customers` | Customer page; search original customer ID |
| `/api/customers/{customer_id}` | Customer or 404 |
| `/api/invoices` | Invoice page with optional linked customer; search invoice number |
| `/api/invoices/{invoice_id}` | Invoice, all line occurrences, linked products and signed total |
| `POST /api/auth/login` | JSON email/password; HttpOnly session cookie and safe user projection |
| `GET /api/auth/me` | Current authenticated user; no password_hash |
| `POST /api/auth/logout` | Invalidate current server-side session and delete cookie; 204 |
| `GET /api/my/invoices` | Customer-only personal invoice page, scoped by authenticated users.user_id |

The original six endpoints remain GET-only and all business endpoints require
authentication. No role is accepted from headers, query parameters or the login
body. Authenticated role/is_active are read from PostgreSQL on every request.

| Role | Products | Customers | All invoices | My invoices |
| --- | --- | --- | --- | --- |
| super_admin | Yes | Yes | Yes | No |
| supervisor | Yes | Yes | Yes | No |
| payment_admin | Yes | No | Yes | No |
| customer | No | No | No | Own only |

Personal invoices use `customers.user_id = authenticated user_id` inside the SQL
predicate. A missing link returns an empty page. The ordinary invoice detail route
is staff-only, so customers cannot enumerate other customers' invoice IDs. No
automatic links to historical customers are created.

List queries: `page=1`, `page_size=20` (maximum 100), optional `search` (maximum
200 characters, literal substring). Pages are ordered by primary key. Unknown or
repeated parameters return 422. IDs must be positive PostgreSQL bigint values.
An out-of-range page returns an empty `items` array and the filtered `total`.

Examples: `/api/products?search=PADS&page_size=10`,
`/api/customers?search=17850`, `/api/invoices?search=C536379`.
Responses use `{items, total, page, page_size}`. Missing data stays JSON `null`.
Prices and totals serialize as decimal strings, preserving exact monetary values.
`unit_price` is the historical sales price; `product.current_price` is the catalog
initializer and is never substituted in a line total. Negative quantities and
duplicate-looking lines are retained. Product descriptions reflect the catalog,
since the existing schema has no historical line-description column.

Errors use `{error: {code, message}}`: 401 unauthenticated, 403 unauthorized,
429 login throttled, 404 missing resource, 422 invalid parameters/body,
405 unsupported method, 503 database error, 500 unexpected failure. No database
exception text, credentials, user security fields or request input is logged.
Statements and lock waits have timeouts. All queries are parameterized; no schema
creation or migrations occur. No business write endpoints, artificial users or payments.

## Passwords, sessions and logout

Passwords use Argon2id via argon2-cffi: 64 MiB, 3 passes, parallelism 4, random
salt. `hash_password()` accepts new passwords of 12-128 characters (maximum 512
UTF-8 bytes). Login accepts 1-128 characters to avoid silently imposing a new
minimum on existing account passwords. Malformed or non-Argon2id hashes fail.
No automatic rehash/write occurs in this read-only phase. Emails use the exact
case-sensitive existing UNIQUE identity; no ambiguous lower(email) lookup.

Login body: `{"email":"your-approved-account@example.test","password":"..."}`.
No account/password is preconfigured. Wrong, missing and inactive accounts receive
the same generic 401. Unknown/inactive accounts perform dummy Argon2id work.
Login reserves counters before hashing: per-account 5, per-socket-peer 30 and
global 60 attempts per rolling 5 minutes, counting successful attempts too.
Only two expensive login operations run concurrently. Limits return 429 with
Retry-After, are bounded in memory and ignore X-Forwarded-For.

Sessions use 256-bit cryptographically random opaque tokens, stored only as
SHA-256 token digests server-side (this is not password hashing). There is no
JWT or signing secret and no hardcoded token. Session TTL is 30 minutes, fixed
from login; there is no refresh endpoint or sliding extension. Cookie name is
`retail_session`, HttpOnly, SameSite=Strict, Path=/api. Secure=False is intentional
for loopback HTTP only. No token is returned in JSON or accepted in URLs. No CORS
origins are enabled. Auth requests reject cross-site/cross-origin Origin metadata;
native local clients without Origin are supported.

Successful login rotates and invalidates the current cookie's previous session.
Logout removes the current token digest immediately and deletes its cookie;
replaying the logged-out token fails. Logout is idempotent; other device sessions
remain valid. Requests authorized before a concurrent logout may already be in
flight. Deactivation/deletion invalidates access on the next request, and role
changes are re-read rather than trusted from a cached session role.

**Single process only:** sessions and rate counters live in memory. Restart clears
them and invalidates all sessions. Multiple workers/instances are not supported:
they would not share sessions, revocations or rate limits. A future approved
shared session store, HTTPS and deployment controls are required before production.
This phase creates no refresh-token/session table and does not change users.

## First administrator: prepared tool, real execution not yet authorized

The users table remains empty. No registration or user-management endpoint exists,
and no default super_admin is created. `backend/bootstrap_admin.py` is prepared
and tested in a separate PostgreSQL cluster. No bootstrap role or administrator
was created in the real cluster. Real execution requires separate approval and
limited database credentials:

1. The SELECT-only runtime role has already been approved and configured. Do not
   change its privileges or use it for bootstrap INSERT.
2. Separately approve a one-use bootstrap connection with only CONNECT, schema
   USAGE, SELECT on users and column-scoped INSERT on first_name, last_name, email,
   password_hash, role, is_active. **No sequence grant is needed for the existing
   GENERATED ALWAYS identity**; this was verified by an actual insert in the
   isolated test cluster. Do not use
   the runtime read-only connection, or normal administrative credentials.
3. In an explicitly approved bootstrap tool, prompt for operator-supplied real
   first/last name, exact email and password via getpass (never CLI arguments).
   Confirm the password and generate Argon2id with `hash_password()`; do not log it.
4. Before any write, reject elevated/bootstrap-overprivileged credentials and
   verify the existing identity and users is empty in one SERIALIZABLE transaction.
   No strong table lock or additional MAINTAIN/UPDATE/DELETE privilege is needed.
   Refuse if an administrator/user already exists; never overwrite a record.
5. Only after that approval, use a parameterized INSERT for the explicitly chosen
   first super_admin. Verify exactly one user, allowed role and Argon2id hash
   before COMMIT; rollback on mismatch. Never create/link a historical customer.
6. Remove access to bootstrap credentials after use. Future creation/role changes
   belong to a separately approved super_admin-only user-management phase.

The bootstrap function requires an explicit execute flag. The CLI without
`--execute` stops before connecting or collecting data. It never creates roles,
grants privileges, updates rows, links customers or overwrites an existing user.
It validates names (1-100 characters), email (ASCII local/domain syntax, exact
case preserved), and a 12-128 character password/confirmation with Argon2id. It
accepts neither admin/runtime database credentials nor sequence grants. Database
errors are sanitized, and serialization failure stops without automatic retry.
An identity may advance on a failed INSERT even if row changes roll back; review
state before retrying. The normal second-run refusal happens before INSERT and
was verified not to advance the identity sequence.

**Do not run this command against the real database until separately approved.**
After a restricted bootstrap role has been provisioned/activated by an approved
operator, the future interactive procedure from the project root is:

```powershell
.\.venv\Scripts\python.exe -m backend.bootstrap_admin --execute
```

It prompts for actual first/last name, email, application password/confirmation,
and the separate PostgreSQL bootstrap password via getpass, then asks for the
literal confirmation `CREATE FIRST SUPER_ADMIN`. No secret is accepted in CLI
arguments, printed, saved in .env, or included in reports. The DB role is fixed
to `retail_admin_bootstrap`, DB to `retail_management_db`. Optional
BOOTSTRAP_PGHOST/BOOTSTRAP_PGPORT select the explicitly approved server; otherwise
the existing PGHOST/PGPORT are used. Never point these at a server unintentionally.
No command above has been executed against the original database.

After success close the tool's connection. An approved operator must disable
LOGIN, clear the bootstrap database password, revoke column-level INSERT
explicitly, revoke remaining direct table/schema/database grants and verify no
active bootstrap sessions. NOLOGIN does not stop existing sessions. PUBLIC
USAGE/CONNECT are not removed by a direct REVOKE; the crucial acceptance checks
are NOLOGIN, no effective INSERT in any users column, and closed sessions. Do
not delete roles/objects or change ownership. Detailed review SQL remains in
`database/POSTGRESQL_SECURITY_PLAN.md`; no live revocation was executed here.

The isolated tests use a separate cluster (different data_directory, system ID,
and loopback port), restore the existing seven-table backup, and create lab-only
roles. The INSERT itself authenticates directly as the limited bootstrap role.
There is no mock user lookup in the isolated successful login test. Histories
remain unchanged. `backend.test_bootstrap` skips by default unless the isolated
harness explicitly supplies its in-memory lab credentials; it cannot silently
create a user in the original database. No extra test tables are created.

Password-reset/refresh/payment/user-management endpoints remain absent.

Controlled tests (against the existing local database, SELECT only):

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest backend.test_api backend.test_auth -v
```

The test suite verifies table contents, constraints, table inventory and sequence
state before and after, without calling `nextval`. It does not certify production
security. Original API tests use explicit in-test identity/READ ONLY diagnostic
overrides to exercise historical data without creating PostgreSQL users. Auth
tests use in-memory user lookup mocks and real Argon2id; no test accounts or
grants are persisted. These overrides are never installed by the application or
launcher. Normal API credentials remain subject to the privilege gate.

Next phase requires approval of the limited bootstrap role and first administrator execution,
then separately scoped user management. Durable shared sessions/production hardening
and frontend work remain future scope; payment functionality is not implemented.
