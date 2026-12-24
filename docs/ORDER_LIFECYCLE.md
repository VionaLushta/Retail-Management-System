# Synchronized operational order lifecycle

The order manager, courier dashboard and customer history use the existing PostgreSQL order, shipment, return and payment records. Customer and courier pages refresh their scoped data periodically. A status change should appear on an open dashboard within the next successful poll, normally about 10 seconds for lists and 15 seconds for the tracking timeline. A failed poll surfaces an error and the application tries again.

## Migration and permissions

Migration 021 follows 020 in both manifests. It allows accepted and rescheduled shipment states and extends the existing order-stage trigger to append status history. Historical timestamps and actor identities are retained when available. The migration does not invent missing events, modify historical invoices or change inventory and payment ledgers. Current shipment history remains on the shipment record. The related return and payment details use their existing records and idempotency checks.

Super Admin can filter the complete operational order list and export up to 5,000 filtered records. Exports retain the original currency per row. Order-linked communications show only threads where the administrator is a participant, under the same rule as the Communication Center. Customers see only their own orders and the public shipment status and milestone fields. Couriers see only their current assignments. If an assignment moves, its old courier loses access. Cash delivery evidence and posted ledger reconciliation are distinct. A courier returning a failed shipment does not restock or refund it.

## API and operations

| Route | Access and purpose |
| --- | --- |
| GET /api/staff/order-lifecycle | Super Admin list by stage, customer, courier, UTC date and order search. Supports CSV and XLSX using the same filters. |
| GET /api/my/order-lifecycle | Customer's paginated purchase history. |
| GET /api/orders/{order_id}/lifecycle | Owning customer or Super Admin. Staff gets internal audit and participant-scoped conversation links. |
| GET /api/courier/deliveries | Assigned courier. Supports stage, order and pagination filters, including cash reconciliation. |
| PATCH /api/courier/deliveries/{order_id} | Assigned courier, validated shipment transition. Failure, reschedule and return require a reason. Reschedule requires a future timezone-aware date. |
| PATCH /api/logistics/shipments/{order_id} | Staff dispatch transition on the same shipment. |
| GET /api/orders/{order_id}/tracking | Existing private tracking route, including shipment milestones and optional active GPS. |

Keep payment, physical return and dispatch privileges separate. Maintain the same-origin configuration and enable `RETAIL_COMMUNICATION_ORDER_ALERTS` for order notifications. The existing delivery channel preferences apply. SMTP remains dependent on operator configuration.

Use the disposable PostgreSQL rehearsal with `--profile main --full-suite --browser` and the PR #2 rehearsal with `--profile pr2`. The browser script takes role-specific screenshots in the ignored `local-artifacts/functional-audit` directory. Before an approved production migration, save and verify a backup and check both manifests. Preserve the added history on rollback. If reverting to an application version that cannot handle the newer shipment states, freeze dispatch and consult the DBA before switching binaries or restoring. Keep later ledger events intact.

## Verification checklist

- Run the browser rehearsal with `RETAIL_LIFECYCLE_ONLY=1` to isolate the three-session workflow and create the three lifecycle screenshots.
- The browser uses an independent account and cookie jar for each role. It places and dispatches the same test order, checks the open views after failure, rescheduling and delivery, and verifies persisted state after all three roles sign back in. It also checks CSV and private-note redaction, records cash, retries the same receipt, and verifies a return and partial refund.
- The PostgreSQL profile exercises concurrent checkout, cancellation replay, refund and return idempotency, Excel export, stage authorization, and the condition that shipment advances operational delivery rather than a direct order edit. The API never stores real GPS positions during the rehearsal.

## Recorded evidence

- The dedicated three-session Edge scenario passed. PostgreSQL retained the delivery status, authorized actors, previous states and the private reschedule reason. The customer response omitted that reason.
- Both migration manifests matched their generated hashes. The main and PR #2 isolated PostgreSQL 18.6 profiles applied migration 021. Duplicate checkout, cancellation, ledger events and returns were tested through the existing safeguards.
- The frontend suite passed all 56 tests and the Vite production build succeeded.
- Evidence stays under `local-artifacts/functional-audit`. The three screenshots show the same rescheduled order from Super Admin, courier and customer perspectives. `lifecycle-browser-evidence.json` records the authenticated browser checks.

The complete backend suite on disposable PostgreSQL reported 434 tests, with 432 passing and two environment-dependent skips. The nine bootstrap cases passed separately in their disposable lab. PostgreSQL 18.7 remains a separate environment gate. The wider authenticated Edge pass covered 66 route and control checks across six workspaces and included the shared order scenario.
