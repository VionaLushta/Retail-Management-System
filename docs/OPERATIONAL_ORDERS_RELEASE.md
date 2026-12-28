# Operational release validation

This release extends Phase 5 commit `2f13047`. It keeps the existing order and shipment state machines, with individual courier assignment layered onto the current dispatch workflow. The [release ERD](RELEASE_CANDIDATE.md) and [API contract](API_CONTRACT.md) describe the new relationships and permissions.

- **Courier accounts.** Super Admin manages courier accounts and assigns or reassigns shipments. Couriers see their own jobs and history. Status changes are scoped to the current assignment in the same transaction as the update. Failed attempts require a reason. The shipment audit records who performed each change.
- **EUR checkout.** GBP catalog prices are converted with the backend's cached daily ECB reference rate, then rounded with Decimal to cents. Checkout snapshots source currency, selected currency, the applied rate/date, product prices and delivery fee, and validates pricing again at placement. Active percentage discounts can apply to both currencies. Fixed GBP amounts have no implied EUR equivalent. Finance reports require a single currency at a time. Historical GBP analytics retain their own source. The ECB rate is a reference rate, not a settlement guarantee.
- **Operational billing.** Confirmation issues one invoice per order. The ledger records payments, refunds, reviewer identity, timestamp and external reference. It serializes entries by order, requires recorded courier collection before cash reconciliation and rejects excess payment, excess refund and conflicting retries. PDF invoices show the original currency, totals, paid, refunded and outstanding amounts. Customers see their own invoices. Payment Admin has redacted, read-only access.

## Verification

- Both disposable PostgreSQL profiles, `main` and `pr2`, passed migration and workflow validation. The checks cover checkout contention, courier authentication and reassignment, cross-account access, failed delivery, cash and card reconciliation, refund bounds, duplicate event rejection, stock lifecycle and immediate BI visibility.
- The complete backend suite ran 431 tests with 428 passed and three opt-in tests skipped.
- The frontend production build, 56 frontend tests and Chromium browser checks passed. The dedicated browser check uses fixtures. The workflow assertions against PostgreSQL run separately with disposable data.
- Generated staging PDFs for both profiles were rendered and inspected, including line totals, currency and outstanding balances.

Fixture screenshots are under `local-artifacts/operations-screenshots/`: `eur-quote.png`, `courier-delivery.png` and `invoice-payment.png`. The sample PDFs are under `local-artifacts/bi-phase3/`.

## Approved rollout steps

1. Identify the installed migration profile and take the authorized database backup described in the [release runbook](BI_RELEASE_SECURITY.md). Restore to an isolated copy and run the matching migration manifest through 018. Keep the resulting validation output.
2. On a PR #2 profile, reconcile any prior operational payment evidence that migration 018 flags before retrying. Existing imported invoice rows stay intact. The migration does not guess prior payment amounts.
3. EUR checkout preserves the existing GBP storefront's zero delivery surcharge by default. An operator-approved `RETAIL_EUR_DELIVERY_FEE` may override that flat fee for both supported couriers and Kosovo municipalities. No courier-specific schedule or delivery-time rules are present in the current configuration. The EUR checkout scope is Kosovo. Confirm the merchant's invoice identity and tax configuration before production use. The generated PDF uses Retail Studio branding and has no separate tax breakdown.
4. Card on Delivery uses an external terminal. Staff use its transaction reference to record a payment or refund. Retail Studio does not charge cards, issue processor refunds or deposit courier cash. Super Admin reconciles the cash recorded at delivery against the amount handed over.
5. Obtain approval before pushing or merging the candidate, applying migration 018 to the active database, or deploying. If application rollback is required after financial writes begin, pause writes and retain the new ledger and audit rows. Reconcile any transactions since backup before considering a restore.
