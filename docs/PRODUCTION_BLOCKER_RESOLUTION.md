# Production blocker resolution

This review extends release candidate `438ba4e`. It does not authorize a production database connection or cutover.

## Payments and migration 018

The revised, unreleased migration drops the callable `collect_store_payment(bigint,bigint)` and both known competing invoice triggers in its transaction. Source invoice and payment tables are preserved. Each legacy document must identify one valid order and use a recognized `WEB-*` or `RMS-ORDER-*` number. Its number and issue date carry into the operational invoice. Historical queries exclude both namespaces. Unexpected links, unsupported currency, ambiguous status, unmatched evidence and invalid balances abort the transaction.

The owner runs the migration in the same **database session** as the approved evidence mapping. Prepare this session-local table before invoking 018, and load the signed-off register with a client-side parameterized import. Close the session after success or failure. Avoid storing the register in source control or shell history.

```sql
CREATE TEMP TABLE operational_payment_cutover (
    payment_id bigint PRIMARY KEY,
    request_id uuid NOT NULL UNIQUE,
    reference text NOT NULL,
    actor_id bigint NOT NULL,
    currency text NOT NULL
) ON COMMIT PRESERVE ROWS;
```

For each supported historic completed receipt, supply one row tied to the original payment ID. Use a stable event UUID, external receipt reference, verified actor and currency. The migration validates the source amount, timestamp, method, currency and available actor metadata and imports the original settlement timestamp. It refuses extra mapping rows. Legacy failed, pending, refunded, or otherwise ambiguous records need a separately reviewed mapping if detected. Do not reclassify them or replay them through the operational payment API. Imported events participate in balance limits and future refund checks.

Use the updated SHA-256 manifest matching the actual profile. The `rms` rehearsal tests the alternate invoice migration layered onto the main inventory profile; it is not a certified manifest for the complete alternate team branch, which also has separate courier schema/grants. Compare those objects before approving any database running the full branch. Databases that already applied the earlier 018 checksum require a reviewed follow-up rather than reapplying it. If the revised transaction aborts, PostgreSQL restores the previous writer and triggers. Keep writers frozen until the cutover issue is resolved. After a successful cutover, preserve all events and reconcile every write since the archived recovery point before considering any cutback. Use an isolated restore and verify paid, refunded and net amounts and event identities by order and currency.

## Protected hosting profile

Previously both the lifespan and database configuration rejected `APP_ENV=production`. The new profile accepts it only with an explicit `DB_ENV=neon_development`, canonical HTTPS origin and persistent sessions. The database profile name identifies the existing protected credential loader. Its DPAPI service account, endpoint pin, verified CA, TLS `verify-full`, read-only transaction, and restricted identities remain required. Both credentials must pass startup. The reader must lack payment execution, the writer must have the new posting function and both must lack the old function and direct ledger mutation. The writer password is injected for the production process, without the local file fallback. The approved process command binds to loopback with one worker and ignores forwarded headers.

Provision a dedicated Windows service account with the protected runtime artifact and an operator-approved direct endpoint. Configure the same-origin edge using the existing Caddy example and private readiness route. Verify public certificates, HTTP-to-HTTPS redirect, cookie flags and redirect origin, rejected foreign Origin, absent cross-origin API permission, private OpenAPI/readiness routes, and edge plus app rate limiting. The application-layer tests do not substitute for a deployed edge or an actual hosted TLS connection.

For SMTP, provision the Gmail app password and approved sender origin under the service account using the existing private SMTP configuration. Start with the [SMTP probe](../backend/README.md). After authorization, deliver a single recovery message to a controlled account and verify the approved HTTPS reset URL and redacted logs. Rotate and revoke test credentials afterward. No external email was sent in this work. For database recovery, use the [backup runbook](BI_RELEASE_SECURITY.md) and prove restore of the new operational tables with an isolated connection before setting an RPO/RTO.

## Verification results

| Check | Outcome |
| --- | --- |
| Full backend runner | 432 reported, 429 passed, three gated skip entries |
| Isolated follow-up to skipped entries | Nine bootstrap cases and the exact synthetic invoice case passed. The 18.7 harness reported no approved environment. The installed version is 18.6, and the seven 18.7 cases remain unrun. |
| PostgreSQL profiles | Main, PR #2 and main plus the alternate invoice migration passed. PR #2 and the alternate invoice profile proved refusal before reconciliation, rollback, retained legacy receipt, effective restricted-role grants, and duplicate denial. |
| Backup and restore | Both profile types restored the initial archive. The main 50,000-order rehearsal also restored a dedicated-reader backup and compared operational invoice and ledger rows exactly, as well as order/return counts and sequence state. |
| Frontend | 56 unit tests, production build, core Chromium workflow and operational Chromium check passed. Logout verification now observes the server acknowledgement before checking the redirected login screen. This removed the test's dependence on the SPA's exact login redirect and page load event. |
| Accessibility | Operational checkout, invoice and courier screens passed the scoped landmark, skip-link, label and 390 px overflow checks. |
| Historical model accuracy | No model changes. No new live accuracy measurement was made. |

## Release gate

**NO-GO for production.** The code and disposable database tests cover the known competing invoice/payment paths and a reviewed completed-receipt cutover. The authorized active payment inventory, target TLS and effective grants with real credentials, approved SMTP delivery, production recovery drill, full alternate team profile compatibility, and exact PostgreSQL 18.7 lab still require evidence. Automated browser accessibility checks cover landmarks, skip links, labeled controls and narrow viewport overflow on the operational screens. Contrast, screen-reader behavior and full route coverage remain open.
