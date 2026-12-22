# Retail Studio release candidate

The candidate lives on the local branch `release/retail-studio-phase5`, based
on `a8fbfa8`. It carries the Phase 1–4 BI working changes and the integrated
inventory ledger. The existing protected local runtime still gates hosting.

## Branch decisions

| Source | Integration decision |
| --- | --- |
| Main and Super Admin upgrade | Base for pricing, team management, notifications, account security and communications. |
| PR #1 / account-role-backend | Already represented in main. No extra role reassignment path. |
| Account email security | Already in main's ancestry. Kept the protected local password and mail workflows. |
| PR #2 / audit fixes, head 5dfe7f4 | Integrated inventory operation logic, management dialog, stock history and an exact grant profile. Kept main admin, storefront, pricing and logistics entry points. |
| Kosovo logistics and local redesign | Retained the integrated main layout, routing, messaging and dispatch. Applying the older layout would replace working notification and messaging integrations. |
| Invoice/courier/EUR, head e13f183 | Reviewed the distinct invoice issuance, per-courier assignment and native EUR checkout work. Held out of the unified candidate. Its invoice issuance and operational inventory overlap PR #2, and its line-price and role assumptions still need a joint design with main's pricing and existing logistics grants. |
| Local work branches | Read-only catalog and logistics-merge branches are historical ancestors of main. |

GitHub listed PR #2 as the only open pull request at review time. This candidate
does not implement the separate courier-account portal, native EUR checkout,
or the competing invoice and payment interfaces. The current logistics-manager
courier workflow, GBP checkout and return recording are included. No customer
label, stock count or model result is synthesized in the app.

## Migration and security decisions

The main profile retains 007 and adds 016 to introduce the ledger. Existing
orders continue to use their original reservation semantics. The cancellation
trigger continues to clear the reservation flag before the checked row is
written. New orders use the ledger and release reserved quantities atomically.
The PR #2 staging profile takes the PR's alternate 007 and ledger SQL and skips
016. Both profiles use 017. The existing profile-aware release manifests use
LF-normalized SHA-256 checksums.

The ledger grants allow the read-only runtime to select approved movement
columns. Staff identity, notes and idempotency hashes are absent from the
history response and unavailable to the read role. The writer gets the exact
PR ledger INSERT columns, permitted product-operation updates and identity
sequence USAGE. It does not receive ledger update or delete privileges.
The staging checkout uses restricted roles on disposable PostgreSQL. The
production Neon TLS, login-identity and role preflight still require a rehearsal
with an approved deployed profile.

## Architecture

```mermaid
flowchart LR
    U[Customer, staff and logistics browsers] --> H[Same-origin HTTPS edge]
    H --> R[React workspace]
    H --> A[Loopback FastAPI]
    A --> S[Authentication and role checks]
    S --> W[Restricted account writer]
    S --> B[Read-only operational and historical analytics]
    W --> O[(Orders, shipments, returns and stock ledger)]
    W --> C[(Private messages, notifications and wishlists)]
    S --> M[Gmail SMTP for enabled mail]
    B --> O
    B --> I[(Imported GBP invoices and invoice items)]
    B --> X[BI forecasts, model checks and report exports]
```

```mermaid
erDiagram
    USERS ||--o{ CUSTOMER_WISHLIST : saves
    PRODUCTS ||--o{ CUSTOMER_WISHLIST : appears_in
    USERS ||--o{ COMMUNICATION_THREADS : creates
    USERS ||--o{ COMMUNICATION_THREADS : receives
    USERS ||--o{ COMMUNICATION_MESSAGES : sends
    COMMUNICATION_THREADS ||--o{ COMMUNICATION_MESSAGES : contains
    USERS ||--o{ COMMUNICATION_NOTIFICATIONS : receives
    COMMUNICATION_THREADS o|--o{ COMMUNICATION_NOTIFICATIONS : links
    CUSTOMER_ORDERS o|--o{ COMMUNICATION_THREADS : context
    CUSTOMER_ORDERS o|--o{ COMMUNICATION_NOTIFICATIONS : context
    USERS ||--o{ CUSTOMER_ORDERS : places
    USERS ||--o| CUSTOMERS : links
    CUSTOMERS o|--o{ INVOICES : associated_with
    INVOICES ||--o{ INVOICE_ITEMS : contains
    PRODUCTS ||--o{ INVOICE_ITEMS : identifies
    CUSTOMER_ORDERS ||--o| LOGISTICS_SHIPMENTS : dispatches
    LOGISTICS_COURIERS ||--o{ LOGISTICS_SHIPMENTS : transports
    USERS o|--o{ LOGISTICS_SHIPMENTS : assigned_account
    CUSTOMER_ORDERS ||--o| OPERATIONAL_INVOICES : issued_on_confirmation
    OPERATIONAL_INVOICES ||--o{ OPERATIONAL_PAYMENT_EVENTS : records
    USERS ||--o{ OPERATIONAL_PAYMENT_EVENTS : records_as_admin
    LOGISTICS_COURIERS ||--o{ LOGISTICS_ZONES : covers
    CUSTOMER_ORDERS ||--o{ ORDER_RETURNS : receives
    PRODUCTS ||--o{ ORDER_RETURNS : restocks
    USERS ||--o{ ORDER_RETURNS : records
    PRODUCTS ||--o{ INVENTORY_ADJUSTMENTS : movement_history
```

User rows store channel preferences. Order rows store known milestone times.
Shipment rows store ETA and a single consented approximate position. Message
rows store validated attachment bytes and metadata. Participant flags live on the thread row. No GPS history is kept.
Order lines use JSONB snapshots. The ledger uses product ID as its application
link. PR #2 additionally issues order-linked invoices. The historical BI source
excludes both those order links and WEB invoice references.

## Demonstration

1. Use the release worktree and a disposable migrated database. Run
   `python -B -m tools.verify_bi_staging --postgres-bin "C:/Program Files/PostgreSQL/18/bin" --profile main`
   and repeat with `--profile pr2`. This verifies migrations and the operational API.
2. Sign in on the candidate as Super Admin. Open Inventory, use **Manage stock**
   to schedule a receipt, then open **Stock history**. Open AI & Business
   Intelligence and compare historical sales with live orders.
3. Use a customer account to place a test order. Use Logistics Manager to
   confirm, assign the order to a courier with matching coverage, and complete
   the shipment. Return as Super Admin to record a physical return. The next
   live BI request reflects it. Use the historical view to show the imported
   purchase series stays separate.
4. Switch to Read-Only Admin and confirm the user can read approved records
   but cannot enter BI or operate inventory. Use the readiness view and export a
   PDF from the date-filtered report as Super Admin.

## Approval gates

1. Approve the dedicated backup login and the exact [grant SQL](../database/release/backup_reader_grants.sql).
   An authorized DBA must verify the active backup outside the checkout using
   the procedure in [Phase 4](BI_RELEASE_SECURITY.md).
2. Approve the reviewed main migration manifest and each outstanding migration
   after checking the target ledger, roles and sequence state. Keep 016 off
   any existing PR #2 ledger. The active database was not changed.
3. Approve publishing the local candidate branch and opening a review PR.
   Configure the GitHub production environment, required reviewers and branch
   protection. A merge requires separate approval.
4. Approve a hosting target, same-origin HTTPS configuration, secrets,
   hosted auth/role rehearsal, monitored backup and model-evaluation schedules,
   and a controlled Gmail delivery smoke test.
5. Approve production deployment and traffic cutover separately, after
   reconciling the remaining feature gaps and completing the restore drill.
   Follow the Phase 4 rollback procedure if any release gate fails.

## Validation results

- Backend full suite with read-only database integration: 428 passed, 3 skipped.
- Frontend: 56 passed, production bundle built. Vite reports a large bundle.
- Playwright passed Super Admin, supervisor, logistics and customer flows.
  Inventory management, receiving stock and supervisor BI denial were checked
  with browser fixtures. Backend permission and PostgreSQL tests independently
  exercised the access controls and data updates.
- Both disposable SQL profiles applied the candidate migrations and passed
  backup restoration, ledger read restrictions, restock replay, checkout
  contention, courier assignment, cash collection, delivery, return replay and
  live BI visibility. Catalog activation 006 was excluded from fixture staging.
- The read-only historical BI smoke test passed. Expected 7-, 30- and 90-day
  forecast errors remain 18.49%, 20.79% and 43.87% WAPE. The market-basket query
  took 7.80 seconds cold in this run. No fresh production load test or live model
  accuracy measurement was performed.
- Browser screenshots at `local-artifacts/phase5-screenshots/` use isolated
  fixtures. The active database backup, hosted preflight and SMTP remain open.

## Operational release extension

[Operational validation and rollout notes](OPERATIONAL_ORDERS_RELEASE.md) cover the local follow-up to commit `2f13047`. Migration 018 preserves imported invoice rows, honors existing PR #2 operational invoice numbers, and makes the operational ledger the billing write path for both release profiles.
