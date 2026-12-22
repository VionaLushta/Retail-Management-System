# Retail Studio final system audit

**Candidate:** `438ba4e` on `release/retail-operational-completion`.
**Decision:** suitable for an isolated university demonstration. Hold production pending the gates below. This audit makes no application or migration changes.

## Release findings

| Priority | Finding | Evidence and release condition |
| --- | --- | --- |
| Blocker | PR #2 can retain a second payment writer after 018. | PR #2 migration 010 grants `collect_store_payment` to `retail_account_writer`. Migration 018 drops `sync_store_invoice` but leaves the legacy function and its execute grant. A legacy caller can still update a pending legacy invoice and insert into legacy payments. Retire that callable path in an approved follow-up, then verify effective grants and prove that the old and new paths cannot both record a payment. |
| Blocker | Migration 018 has no executable, rehearsed migration for previously collected payments. | Its guard checks only `WEB-%` invoices with status `completed`. It neither imports events nor checks for payment rows with inconsistent or missing invoice status. Treat any legacy payment evidence as a stop condition and follow the [reconciliation procedure](PAYMENT_RECONCILIATION_018.md). |
| Blocker on alternate profile | The invoice/courier branch has a competing trigger and numbering scheme. | `e13f183` issues `RMS-ORDER-*` via `issue_invoice_after_order_confirmation`. Migration 018 disables only `sync_store_invoice` and adopts only `WEB-*`. Existing `RMS-ORDER-*` also fall outside the operational exclusion on legacy invoice routes. Do not apply either tested manifest to this installation before reconciling objects, identifiers, grants and historical classification. |
| Blocker | Hosted runtime and profile-specific privileges are unverified. | Startup rejects `APP_ENV=production` and depends on a protected local environment. Staging uses a restricted test adapter. An approved hosted runtime and real role/TLS preflight must pass, including the PR #2 inventory ACL differences, worker/session behavior, edge configuration and credential provisioning. |
| High | Courier assignment is an application invariant with mixed dispatch authority. | Assignment checks active courier status on write and locks the shipment. The foreign key only guarantees a user exists. Staff can progress deliveries through the established logistics workflow. Add tests for deactivation or role changes during dispatch, unassignment, and concurrent staff/courier completion and reassignment before operating with real PII. |
| High | Finance reports are order value, while cashier totals are per invoice. | Finance filters order amounts by currency and discloses the absence of realized revenue. It still queries GBP expenses during EUR report requests, without an explicit expense currency field in the payload. Results must not be operated as net revenue or cross-currency profit. Keep GBP expense and settlement reporting visibly scoped and verify preview/export consumers. |
| Medium | Invoice backfill and document layout need edge-case verification. | Backfill uses order creation as issue date and matches legacy number strings instead of the legacy foreign key. Preserve original issue times and verify every exception before cutover. Invoice snapshots intentionally allow historical names/prices to differ from live data. Add long/multipage, discount/fee, Unicode and merchant identity checks before issuing production documents. |
| Medium | UI, profiling and dependency evidence are incomplete. | The signed-in catalog displays GBP before EUR review. Checkout includes a visible question-mark separator before the regular EUR price. Large JSX screens couple layout, validation and requests. The build warns about a bundle above 500 kB. Core flows rendered in Chromium, but keyboard, focus, screen-reader, contrast and accessible chart checks are incomplete. No dependency vulnerability clearance or code coverage percentage is claimed. |

## Feature inventory and roles

| Area | Features | Primary access |
| --- | --- | --- |
| Storefront | Public catalog, search, product detail, promotional pricing, cart, registration and password recovery | Guest and customer |
| Customer operations | Profile/address, GBP/EUR quote and checkout, cash/card at delivery, order history and tracking, own operational invoice and PDF | Customer |
| Staff records | Historical invoices, catalog/customer lookup, reports and permitted read-only views | Super Admin and Supervisor according to route policy |
| Store administration | Team accounts and roles, customer management, product/catalog edits and promotions, native EUR prices, expenses, inventory adjustments and scheduled replenishment | Super Admin |
| Delivery operations | Confirm orders, manage courier company coverage, dispatch, status history, cash and CSV reports | Logistics Manager and Super Admin |
| Individual delivery | Assigned deliveries, attempts, failure reasons, cash collected at delivery and history | Courier |
| Billing | Confirmation invoices, PDF, outstanding balance, append-only payments/refunds, cash reconciliation, restricted invoice projection | Super Admin writes; Payment Admin reads redacted invoices; customer reads own |
| Inventory and order lifecycle | Reservation, release on cancellation, restock on return, inventory history and expected receipts | Authorized staff by route |
| BI | Historical sales forecast, RFM, recommendations, market basket, ABC, anomalies, smart inventory, interactive reports, PDF/CSV/XLSX, model performance, live order/stock views and readiness | Super Admin |
| Operations | Health probes, sanitized logs, protected connections, Gmail SMTP, isolated import/restore tools and manual GitHub review handoff | Operator or DBA |

## System architecture

```mermaid
flowchart LR
  Browser["React storefront and role workspaces"] --> Edge["Same-origin HTTPS edge"]
  Edge --> API["FastAPI routes, session and role enforcement"]
  API --> Ops["Checkout, dispatch, billing and inventory services"]
  API --> BI["BI queries, forecasting, ranking and report exports"]
  API --> Mail["Gmail SMTP via STARTTLS"]
  Ops --> Writer["Restricted account writer"]
  BI --> Reader["Read-only database role"]
  Writer --> DB[("PostgreSQL")]
  Reader --> DB
  DB --> Backup["Dedicated backup reader and encrypted archive"]
  Backup --> Restore["Isolated restore verification"]
  API --> Health["Readiness and structured logs"]
```

## Database ERD and architecture

```mermaid
erDiagram
  USERS ||--o| CUSTOMERS : links
  USERS ||--o{ CUSTOMER_ORDERS : places
  CUSTOMERS o|--o{ INVOICES : historical_buyer
  INVOICES ||--o{ INVOICE_ITEMS : historical_lines
  PRODUCTS ||--o{ INVOICE_ITEMS : identifies
  INVOICES ||--o{ PAYMENTS : legacy
  PAYMENTS ||--o{ PAYMENT_DOCUMENTS : evidence
  CUSTOMER_ORDERS ||--o| LOGISTICS_SHIPMENTS : ships
  USERS o|--o{ LOGISTICS_SHIPMENTS : assigned_courier
  LOGISTICS_COURIERS ||--o{ LOGISTICS_SHIPMENTS : delivery_provider
  LOGISTICS_COURIERS ||--o{ LOGISTICS_ZONES : coverage
  CUSTOMER_ORDERS ||--o{ ORDER_RETURNS : returns
  PRODUCTS ||--o{ ORDER_RETURNS : restocks
  PRODUCTS ||--o{ INVENTORY_ADJUSTMENTS : stock_events
  CUSTOMER_ORDERS ||--o| OPERATIONAL_INVOICES : confirmation
  OPERATIONAL_INVOICES ||--o{ OPERATIONAL_PAYMENT_EVENTS : ledger
  USERS ||--o{ OPERATIONAL_PAYMENT_EVENTS : records
```

Customer, product and historical invoice lines use relational keys. Operational line/billing snapshots and shipment history use JSONB. Snapshots preserve agreed prices but provide no per-line operational foreign key. Inventory and report queries expand order JSON, which raises cost as history grows. The order date index supports BI date ranges. The shipment assignment index supports courier keyset pagination. The payment index supports history by order and timestamp. Invoice number, invoice order ID, event UUID and external reference scope have uniqueness constraints. Confirmations issue invoices transactionally, and ledger writes lock the order before recomputing balances. Local migration testing exercises both manifest paths. Main uses the main 007 plus 016/017 inventory updates, and PR #2 uses its competing 007 and supporting scripts from the staged profile. Numeric filenames alone cannot determine execution order.

## API and security

The [API contract](API_CONTRACT.md) describes auth, scope and route behavior. [Generated OpenAPI](openapi.json) supplies methods, parameters and schemas. In particular, EUR goes through `POST /api/my/eur-quote` and normal placement. Couriers use `/api/courier/deliveries`, Super Admin assigns via `/api/staff/deliveries/{order_id}/courier`, and billing uses `/api/operational-invoices` with additional Super Admin checks on ledger mutations.

Password and session checks cover Argon2, HttpOnly cookies, HTTPS/SameSite rehearsal, role enforcement and origin validation on mutations. Invoice queries scope customers by user ID and redact billing address and internal references for Payment Admin. The restricted writer can execute sensitive definer functions, and customer ownership and courier assignment rely on the API trust boundary. Treat writer credentials as service secrets. Validate effective grants against both profiles, including legacy executable functions, before permitting traffic. Reports, auth and financial mutations return controlled errors for common failure cases. Structured logs record request IDs, route templates, status and latency. Public TLS, SMTP delivery, external error collection, exhaustive PII review and a full accessibility or application penetration assessment remain unverified.

Checkout computes native EUR prices and the configured fee using Decimal and server-side rounding, rechecks stale quotes, and reserves stock transactionally. Fixed GBP discounts have no implicit EUR equivalent. Payment event reference uniqueness is scoped by event kind and method. Payment retries reuse UUIDs, refunds are bounded by collected less refunded amounts, and cash reconciliation requires delivery collection evidence. The ledger records external card/cash actions. Storefront checkout never collects card details. A physical return can precede any money movement and is not proof of a refund.

## BI and evaluation

Historical GBP invoices and live orders are queried separately. Live order forecast uses counts, which avoids aggregating currencies. Live order/stock reports are read fresh. Historical queries use a bounded in-process cache. Inventory projections use reservations already reflected in available stock and show conditional incoming receipts separately. Historical recommendation results were selected on an earlier validation window and assessed on a subsequent holdout. The reported sample has 13 eligible customers. Customer-neighbor precision@25 was 5.54% and recall@25 was 12.82%, compared with 5.54% and 10.95% for earlier co-purchase ranking. Item cosine reached 6.77% and 11.12%. These are offline ranking metrics, with no measured sales uplift.

| Historical horizon | Earlier WAPE | Candidate family WAPE | Candidate daily MAE |
| --- | ---: | ---: | ---: |
| 7 days | 18.49% | 18.49% | GBP 10,185.31 |
| 30 days | 24.77% | 20.79% | GBP 10,800.24 |
| 90 days | 43.87% | 43.87% | GBP 18,999.13 |

The audit reproduced these figures using read-only historical data queries. The historical inventory model recorded WAPE of 63.98%, 49.95% and 58.80% over 7, 30 and 90 days. At 30 days it trailed the prior 47.89% baseline. The audit timed a single basket query at 7.14 seconds.

These are historical holdouts with earlier rolling-origin selection, documented in the [BI evaluation report](BI_QUALITY_REPORT.md). Forecast or stock accuracy on real live data is unmeasured. Synthetic workflow evidence verifies source separation and immediate visibility only. Scheduled evaluation readiness is separate from a verified production retraining schedule. The local main-profile audit load used 50,000 fixture orders and 32 concurrent report/inventory requests with eight workers. Latency was 524.1 ms p50, 881.2 ms p95 and 958.9 ms max. That benchmark does not establish hosted performance.

## Automated coverage and gaps

Both Chromium suites passed on a sequential rerun. An earlier run alongside the BI benchmark reached a logout navigation timeout. Keep that path under observation in CI. The production build passed with a 748 KB minified JavaScript bundle.

The read-only backend run reported **431 tests, 428 passed and 3 skip entries**. Frontend regression has 56 tests. The PostgreSQL staging harness checks both profiles, and the dedicated Chromium operational suite covers the quote/confirm, courier failure and invoice payment screens with fixtures. See [testing commands](TESTING.md).

| Areas | Meaningful evidence | Remaining gap |
| --- | --- | --- |
| Auth, roles, team, recovery, PII | Auth/account/API tests, session tests, role matrix and isolated courier login | Deactivation/role switch during an assigned job, hosted multi-worker sessions and SMTP delivery |
| Catalog, checkout, profile, orders | Catalog/order tests, form tests, real staging stock contention and delivery | Spoofed fee, stale promotion boundary, maximum-value rounding cases and end-to-end browser tests against the real restricted DB |
| Inventory, logistics, courier, returns | Logistics tests, existing and operational browser checks, isolated crossed courier assignments and cancellation/return replays | Two concurrent courier updates and unassignment while status changes |
| Invoice, payment and refund | Staging duplicate/replay, refund bounds, cash and card, owner/non-owner and Payment Admin redaction, PDF inspection | Simultaneous ledger requests, legacy trigger and payment evidence, alternate profile backfill, multipage PDF and refund races |
| BI, reports and exports | Forecast/insufficient-data and authorization tests, exports and stock tests, staging visibility and model evaluation | Direct regression or independent correctness fixture for each RFM, basket, ABC, anomaly and ranking metric, and live holdout accuracy |
| Accessibility and responsive UI | Chromium logistics on mobile, tablet and desktop. Fixture screenshots for operational screens. | Automated accessibility rules, keyboard/screen reader review, full viewport and cross-browser matrix |
| Backup and provisioning | Restore harness, safe import tests, role/launcher tests | Current active restore drill, ledger reconciliation on restore, signed-off restore time and data loss targets |

Skip entries investigated:

1. `BootstrapLabTests.setUpClass` gates nine first-admin/write tests behind an explicitly supplied empty isolated cluster. The regular read-only runner intentionally cannot supply it.
2. `PG187IntegrationTests.setUpClass` gates seven PostgreSQL 18.7 catalog, concurrency and ACL tests behind the version-specific lab. The installed PostgreSQL server binary is 18.6. The dedicated harness requires a verified fresh 18.7 cluster manifest. No 18.7 pass is claimed.
3. `test_synthetic_invoice_preserves_catalog_independent_prices_and_role_boundaries` expects the exact invoice `CODEX-E2E-CATALOG-INVOICE-001` with a 2 x GBP 12.50 line and no customer. It is absent from the read-only test target. Seed only a disposable database and run the exact case there.

## Code and dependencies

The shared checkout and dispatch paths reduce divergence. Separate historical and operational invoice models preserve reporting boundaries, while the legacy payment definer function is an actionable overlap. BI and invoice PDF renderers cover different document shapes and both use ReportLab. XLSX export uses openpyxl. The test requirements include both httpx and httpx2. Confirm framework/test-client requirements in a clean install before retiring either. This audit removed no dependencies.

## Branch compatibility

Reviewed local and cached origin refs. No remote discovery or branch merge was performed, so remote heads may have moved.

| Ref(s) | Result |
| --- | --- |
| `main`, `origin/main`, Super Admin local/origin branches, Phase 5, account-role-backend, account-email-security, readonly-catalog and work/merge-logistics-main | Ancestors of the candidate. The candidate already contains their history. |
| Local/remote `retail-studio/kosovo-logistics` | Candidate has separate logistics integration. Local branch has three unique commits, remote has two. Review equivalent changes individually and avoid replaying migration filenames by number. |
| `origin/feature/retail-studio-audit-fixes` at `5dfe7f4` | Three unique commits. PR #2 staged schema passed with the release app and restricted test adapter. Existing collected data and callable legacy functions block direct cutover. |
| `origin/feature/invoice-courier-eur` at `e13f183` | Eight unique commits. Competing invoice number, trigger and courier/EUR schema. No direct integration is certified. |

## Deployment and disaster recovery checklist

- [ ] Identify the installed profile and exact hashes, then review the full preflight against owner catalogs.
- [ ] Close payment and duplicate-trigger blockers. Sign off on the reconciliation dry run and rollback criteria.
- [ ] Verify the restricted backup account, encrypted off-repository retention, provider PITR and restore time. Staging restored the pre-migration archives on both profiles. The main rehearsal also restored a dedicated-reader full archive and compared order, invoice, return and sequence state.
- [ ] Validate final TLS and role preflights, same-origin HTTPS, cookie revocation, rate limits, Gmail sender/reset links and alert destinations. Rehearse loss of DB and mail connectivity.
- [ ] Confirm hosted app configuration, native EUR fee and catalog prices, merchant invoice information and operator card/cash procedures.
- [ ] Run CI and verify GitHub production reviewers and repository permissions. The checked-in workflow prepares a manual handoff.
- [ ] After explicit approval, freeze writes, archive a recovery point, deploy the reviewed migration/profile in order, verify granted objects and full workflow, and gradually reopen traffic.
- [ ] On rollback, freeze writes and preserve all new financial events. Restore or open PITR on a separate target. Compare transactions since the freeze and reconcile before changing connections. Never overwrite the active database with a rehearsal restore.

See the [backup and release runbook](BI_RELEASE_SECURITY.md) for backup commands, least privileges and recovery details.

## University demonstration

Use the isolated main profile with fixture credentials. Show customer EUR quote and checkout, capture the total, and verify order confirmation and stock reservation as staff. Assign a courier as Super Admin, demonstrate a failed attempt with a reason and complete delivery. Confirm cash collection, record settlement, download the invoice, retry the same payment request, and show the unchanged ledger. Record a physical return and separately record a refund. Switch to Supervisor and Payment Admin to show scoped access, then open Super Admin BI and compare imported GBP with isolated live orders, show the model holdouts and export a PDF. Finish by showing the ERD, source separation, migration checklist and restore proof.

## Follow-up to this audit

The [production blocker resolution](PRODUCTION_BLOCKER_RESOLUTION.md) documents the revised migration, controlled evidence import, production startup gate and remaining approval conditions. Findings above describe commit 438ba4e.
