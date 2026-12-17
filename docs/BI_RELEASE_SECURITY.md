# Retail Studio Phase 4 release preparation

**Disposition — hold production.** Main-profile staging and the prior exact
PR #2 SQL rehearsal succeeded. Production grants, migrations, merge and
deployment remain unapplied. The hosted target, approved owner backup, runtime
profile and GitHub environment controls still require operator validation.

## Database privilege audit

On PostgreSQL 18.6 the configured connection was read-only as
`retail_api_runtime` in `retail_management_db`. It can read 8/8 public
tables and has none of SELECT, USAGE or UPDATE on any of the following sequences.

| Sequence in public | Required backup privilege |
| --- | --- |
| customers_customer_id_seq | SELECT |
| invoice_items_invoice_item_id_seq | SELECT |
| invoices_invoice_id_seq | SELECT |
| payment_documents_document_id_seq | SELECT |
| payments_payment_id_seq | SELECT |
| products_product_id_seq | SELECT |
| retail_import_source_row_number_seq | SELECT |
| users_user_id_seq | SELECT |

SELECT is needed to record sequence state. USAGE and UPDATE are not required
for a read-only logical dump. Do not grant them to the backup login or any
sequence privileges to the application read role. The latter would violate
the protected Neon read profile.

The exact DBA proposal is `database/release/backup_reader_grants.sql`. If a
dedicated login does not already exist, the DBA first provisions it as follows
and installs its authentication secret through the approved credential process.

    CREATE ROLE retail_backup_reader LOGIN NOINHERIT NOSUPERUSER
      NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

The active catalog has no retail_backup_reader, retail_api_readonly, or retail_account_writer among the audited roles. Their absence is a release prerequisite, not a reason to rename or broaden retail_api_runtime.

The grant file requires the expected database and an existing unprivileged
login without memberships. It grants CONNECT on the database, USAGE on the
public schema, SELECT on the eight audited tables and SELECT on the eight
explicitly named sequences. It defaults that login to read-only. It does not
change the application runtime grants. Restrict the backup role to the backup
runner in database/network policy and keep its secret separate from application,
SMTP, migration owner and production deployment secrets. Because backup grants
include user data and stored password hashes, treat the archive as sensitive.

## Backup, restoration and scheduling

1. Use a protected libpq service that pins the database, host, dedicated user,
   CA and TLS verification settings. Keep the password in the platform's secure
   mechanism or a protected pgpass file. Run from a clean environment with only
   explicitly reviewed service/passfile paths. Use PostgreSQL client tools that
   support the source server version.
2. Approve a restricted, encrypted, off-repository destination. Run the backup
   command below on the designated host. It checks database and role identity,
   TLS and audited access, uses a custom archive, verifies sequence entries and
   writes a SHA-256 manifest. Inspect tool/platform logs for failures.
3. Collect provider recovery metadata separately. For a self-managed cluster,
   the owner exports dependencies such as role memberships and tablespace
   definitions separately, without role passwords. For hosted PostgreSQL, retain
   provider snapshots or PITR as the primary production recovery mechanism.
   A logical archive is a release checkpoint and does not replace PITR.
4. Restore into a new isolated, empty database after inspecting the archive
   catalog. Provision required roles as inert placeholders, plus matching
   extensions and tablespaces. With approved destination credentials run
   `pg_restore --exit-on-error --single-transaction --dbname service=retail_restore_isolated database.dump`.
   Do not use `--clean`, `--create`, or an application-target service. Validate
   SHA-256 first, then reconcile invoice/line counts, sequences, ownership,
   grants, constraints, indexes and representative operational totals.
5. Configure the approved scheduler to run daily backups and a weekly restore
   drill, with retention, encrypted off-host storage, locking against overlapping
   runs and alerts on failures or missing archives. Adjust times, retention and
   recovery targets with the owner before enabling. Monitor provider snapshots
   independently. Schedule `python -B -m tools.check_bi_readiness` after the UTC
   day closes, under the approved read-only profile. It emits data-quality and
   candidate evaluation results. Review candidate holdout evidence before
   promoting anything. No automatic promotion or production job is enabled.

    python -B -m tools.backup_database --service retail_backup --database retail_management_db --directory D:/private-encrypted/retail --postgres-bin "C:/Program Files/PostgreSQL/18/bin"

The isolated 50,000-order rehearsal successfully dumped with a dedicated
unprivileged login, restored into a second database, and reconciled order,
invoice and return counts plus the order sequence's last_value and is_called.
A separate disposable PostgreSQL rehearsal executed the exact DBA grant file,
used the backup command with a short-lived test CA and TLS verify-full, then
restored in one transaction and compared all eight sequence states. It verified
SELECT with no sequence USAGE or UPDATE. Neither rehearsal backed up the active
database or exercised its production TLS service. The production reader's grants must be expanded with explicit review
after new tables or sequences are introduced. The backup tool fails its
coverage check rather than silently omitting newly added public objects.

## Final migration order and PR #2 decision

For the configured historical database, select **main** because there is no
order table, available-stock column, or applied 007 trigger. Use
`database/release/main-manifest.sha256`, which indexes every file by name and
checksum from 001 account security through **014 BI live orders and 015
returns**. The separately guarded, dataset-specific 006 activation is outside
the release sequence. Run one approved migration at a time as the migration
owner, with `ON_ERROR_STOP=1`. Record each committed full filename and checksum.
Reconcile target capabilities and existing grants before applying anything;
numbers alone do not identify migrations.

PR #2 at `5dfe7f4a3b98d6d955029522c55bf18bebc7c4a8` has an alternate 007 and
adds 008 adjustment history, 009 operations, and 010 storefront operations.
The `pr2-staging-manifest.sha256` orders that variant without executing main
007 on top of it. Isolated testing confirmed BI compatibility with the PR's
schema and protected stock available after reservation. BI separates incoming
receipts, excludes order-linked storefront invoices, and reads stock without
replaying reservations. No PR code was merged or replaced.

The PR staging test uses restricted SQL roles and a test connection adapter.
It does not exercise the production Neon TLS/role preflights. In particular,
PR adjustment history adds table-wide read access and additional writer
permissions that the current protected preflights reject. Preserve those
features on the PR branch; do not silently revoke them or widen the main runtime
allowlists. A cutover from an existing PR-profile database needs a separate
owner-approved reconciliation of triggers, ledger states, API modules and
explicit privileges. Never apply the other 007 to that database.

## Hosted environment and security review

- **Network and HTTPS.** The Caddy rehearsal template terminates HTTPS, serves
  the static app and proxies only the same-origin API to the loopback listener.
  Configure a canonical origin via `RETAIL_HTTPS_ORIGIN`. Secure cookies are
  enabled in that rehearsal, and foreign Origin headers are rejected.
  The template blocks public API docs and DB readiness. No cross-origin CORS
  is needed for this architecture. Deploy only after verifying DNS, valid
  certificates, edge timeouts and login throttling with representative traffic.
- **Application gate.** The application still requires its protected local
  database profile and rejects `APP_ENV=production`. The candidate does not
  implement a general hosted or multi-worker authentication profile. Validate
  session persistence, revocation, rate limiting and cross-worker behavior
  before opening public traffic. The loopback proxy concentrates application
  peer-based throttling, so set and test edge limits separately.
- **Authenticated boundaries.** BI exports/performance and return mutations
  require Super Admin. Supervisors use read-only record/report routes.
  Customers are scoped to their own orders/invoices and cannot access staff
  routes. Logistics uses explicit shipment and courier policies. Finance uses
  its invoice/payment policy and its invoice projections redact customer
  details where required. Anonymous access is limited to intended public and
  auth routes, plus generic liveness on the rehearsal edge.
- **Secrets and SMTP.** Keep database writer, read profile, backup and Gmail
  secrets separate, with restricted secret-store or file permissions. Frontend
  build files receive no credentials. Gmail uses the existing STARTTLS SMTP
  flow. Provision the approved account and application password, verify the
  sender and approved HTTPS reset-link origin, then run an operator-approved
  smoke test to a controlled recipient. SMTP delivery and public TLS were not
  exercised in this release rehearsal.
- **Telemetry.** Monitor `/api/live` for process liveness and loopback
  `/api/ready` for database readiness. Collect JSON logs and alert on 5xx
  rates, missing probes, latency and failed/repeated backup checks. Use
  generated X-Request-ID to correlate errors. Request logs include a route
  template, status and duration. They exclude raw paths, request bodies,
  tokens and query text. An external collector and alert destination still
  need to be configured and verified.

## CI/CD and approval

The GitHub workflow runs offline backend tests, frontend tests, build and
migration-plan output. A manual dispatch from main can enter the production
environment review job, which produces a release handoff and has no deployment
credentials or execution step. An administrator must configure required
reviewers, prevent self-review, disable bypass where supported, restrict the
environment to main and verify the repository plan supports these controls.
Do not connect a deployment target until these protections and an explicit
release approval have been verified. Untrusted pull requests receive no
production secrets and never invoke the production environment job.

## Cutover and rollback

- Before approval, confirm owner backup/restore proof, checksum manifest,
  migration profile, credentials, telemetry, staging/load evidence and rollback
  ownership. Agree on maintenance window and write-freeze boundaries.
- After approval, preserve a recovery point, freeze writers, apply approved
  pending migrations, and verify grants and index readiness before enabling
  the candidate API. Verify login, logout, order scope, stock reservation,
  cancellation, return, BI and guarded readiness. Reopen traffic gradually.
- On failure, freeze writes, remove incoming traffic and switch to the last
  approved application artifact. Reconcile the grant delta before running an
  older protected runtime. Disable new mutation privileges where needed and
  keep return and stock records intact. Restore a complete archive or PITR to
  a separate target before evaluating a data cutover. Never restore over the
  active database. Reconcile writes accepted since the recovery point before
  switching connections.

### Performance and verification

The isolated main profile used 50,000 generated staging orders and 32 alternating
report/inventory reads at eight workers. Local results were 940.2 ms p50,
1,587.8 ms p95, and 1,605.5 ms maximum. The contention check rejected the second
competing checkout before overselling. These figures characterize that
disposable dataset and host only. Production catalog breadth, hosted latency,
read replicas, provider PITR and SMTP remain unverified.

The final read-only backend suite ran 430 tests with 427 passed and three
skipped. The frontend suite ran 56 passing tests and the production build
completed. HTTPS rehearsal unit tests verified Secure, HttpOnly and Strict
SameSite cookies and foreign-origin rejection. The current remote PR #2 head
was rechecked and matched the staged commit. GitHub Actions and environment
approvals have not been executed remotely.

References

- [PostgreSQL 18 pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html)
- [GitHub deployment environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)