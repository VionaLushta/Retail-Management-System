# Retail Studio Business Workflow Readiness

Audit date: 2026-12-21
Database scope: fresh disposable PostgreSQL 18.6, main migration chain through 022
Browser: Microsoft Edge, separate authenticated contexts for Super Admin, Customer, Courier, Logistics Manager, Finance and read-only Supervisor

This report is separate from [Super Admin control coverage](SUPER_ADMIN_FUNCTIONAL_COVERAGE.html). The control inventory currently has 1,188 unique controls, 49 individually passing and 1,139 untested (4.12% control coverage). A passing workflow does not claim every button or conditionally displayed control is tested.

## Readiness summary

The core checkout, order lifecycle, courier, payment and inventory flows passed the exercised isolated scenarios. The suite was not used against the active database. This is a tested-scenario assessment, not a claim that all business functionality or all Super Admin controls are release-ready.

| Workflow | Result | Evidence and boundary |
|---|---|---|
| Customer catalog, cart and checkout | **PASS for exercised path** | Authenticated customer searched a real PostgreSQL-backed fixture product, added it to the cart, refreshed, completed checkout in the React UI, saw the receipt and opened the persisted pending order. API returned 201. A separate SQL query confirmed the GBP order, one line item, and its inventory reservation. The UI checkout test covered cash-on-delivery in GBP; EUR quote behavior is covered by isolated API scenarios and a prior UI fixture test, but a real-DB EUR browser submit is not claimed here. |
| Customer order history and tracking | **PASS for exercised lifecycle** | Customer session saw pending through confirmed, accepted/pickup/in-transit, failed, rescheduled, out-for-delivery, delivered and returned stages in the same order. The view survived refresh and sign-out/sign-in. Private failure notes were absent from the customer payload. |
| Super Admin orders and fulfillment | **PASS for exercised lifecycle; overall control set PARTIAL** | Admin confirmed, created shipment, assigned/reassigned courier and inspected the order, movement history and shipment. Lifecycle exports and database movement checks passed. The 1,139 untested controls mean all admin actions are not certified. |
| Product and inventory management | **PASS for tested stock cases; catalog CRUD PARTIAL** | Stock adjustment/history and movement ledger assertions passed. Concurrent checkout admitted one reservation only. Multi-product quantities and exact-once cancellation restoration passed. Product create/edit/archive/reactivation controls are not all individually verified; see coverage report. |
| Courier and logistics | **PASS for exercised lifecycle** | Assigned courier saw only assigned deliveries; courier updated accepted, picked up, in transit, failed with reason, rescheduled with time, out for delivery and delivered. Customer/admin/courier views synchronized. Shipment assignment does not imply physical handover; movement states distinguish those events. |
| Returns and inventory receipt | **PASS for exercised partial return** | Transport return did not restock stock. A one-unit return receipt increased available stock exactly once. Duplicate receipt was rejected/idempotent in the broader integration checks. |
| Payments, invoices and refunds | **PASS for tested ledger flows** | Operational invoice PDF download bytes started with `%PDF-`; duplicate payment replay did not add a second ledger event; refund and outstanding/net values reconciled. Finance and live BI aggregates were compared with independent SQL while keeping native EUR and GBP separate. |
| Communication and notifications | **PARTIAL** | Authenticated message/notification routes and notifications were loaded across role workspaces; persisted preferences and notifications were tested. End-to-end send/reply, attachment validation/download and every folder action are not claimed by this run. |
| AI & Business Intelligence | **PASS for data/export scenarios; remaining controls PARTIAL** | Live BI, finance and operations totals reconciled against PostgreSQL, including native-currency and cancellation definitions. CSV, Excel and PDF exports returned non-empty files. Forecast quality is only supportable by the existing model-evaluation report; this run does not add or claim new accuracy metrics. |
| Authentication, authorization and sessions | **PASS for tested roles** | Separate sessions used role-scoped APIs. Unauthorized staff, customer, courier and read-only attempts received 403; logout/session revocation returned 401 for revoked sessions. Password reset was one-use and old-password login denied. |
| Migration and database integrity | **PASS in isolated PostgreSQL 18.6** | Backup restored before migration rehearsal; migrations 001–022 applied, excluding dataset-pinned migration 006 by design. Stock, payment, shipment and metrics were checked with independent SQL. PostgreSQL 18.7-specific checks remain open. |

## Browser and database evidence

The latest focused authenticated run used six isolated browser workspaces and completed **73 route and control checks**, with zero uncaught browser errors. The browser evidence contains expected pre-login `/api/auth/me` 401 responses and explicit unauthorized 403 checks; these are expected security results, not unexpected failures.

The lifecycle test independently verified one order across Super Admin, courier and customer contexts without a page refresh for each status transition, then after refresh and re-login. Database evidence verified the transition actors/reasons, one warehouse receipt, the checkout reservation, operational payment/refund balances and the inventory movement totals.

Screenshots are retained in ignored local artifacts:

- `local-artifacts/functional-audit/customer-checkout-live-isolated.png`
- `local-artifacts/functional-audit/lifecycle-super-admin.png`
- `local-artifacts/functional-audit/lifecycle-courier.png`
- `local-artifacts/functional-audit/lifecycle-customer.png`
- `local-artifacts/functional-audit/wishlist-mobile.png`
- `local-artifacts/functional-audit/notification-preferences.png`
- `local-artifacts/functional-audit/delivery-timeline.png`

The associated JSON evidence is `local-artifacts/functional-audit/browser-evidence.json`; the machine-readable database checks are `local-artifacts/bi-phase3/main-operational-audit-evidence.json`. Local artifacts may contain test-only account and order data and should not be published.

## Accounting and stock semantics retained

- Finance recorded order value includes cancelled orders and presents cancellation value separately; it is not presented as collected revenue.
- Operational paid, refunded, net-collected and outstanding amounts derive from payment events.
- Live BI excludes cancelled orders from its non-cancelled order-value metric and shows cancellations separately.
- EUR and GBP remain separate native-currency totals. Historical GBP dataset analytics remain separate from live operational orders.
- Available stock, reserved units, delivered units and return receipts are separate movement states. Historical delivery quantities are not added to current stock.
- Per-item partial delivery is unsupported; the API rejects that state with 422. Partial returns are supported. No partial-delivery result is fabricated.

## Code and module recommendations

| Item reviewed | Recommendation | Reason / action boundary |
|---|---|---|
| `OperationalOrders.jsx` import graph in `AppRoutes.jsx` and `StorePages.jsx` | **CONSOLIDATE** | The production build warns that this module is dynamically imported for courier/invoice routes and statically imported by store pages for shared components. Consolidate the import boundary before further bundle cleanup; preserve both customer and courier/invoice behavior. |
| Customer order endpoints in `backend/orders.py` and lifecycle endpoints in `backend/order_lifecycle.py` | **KEEP** | They serve different access shapes: customer-owned order data and staff/courier stage history. Role-scoped denials and lifecycle history are exercised. No endpoint was confirmed obsolete. |
| Legacy/historical invoices and operational invoice/payment ledger | **KEEP** | They represent different data eras and accounting semantics. Combining them would risk rewriting historical GBP invoices or conflating recorded order value with collected funds. |
| Inventory balance/adjustment routes and Product Movement ledger routes | **KEEP** | Current stock balance and historical per-order movements answer different questions; both are used in tested scenarios and reconcile against PostgreSQL. |
| Demo-only synthetic workspace pages and fixtures | **KEEP** | Demo mode is explicitly labeled and separate from live operational records. Test-only mocked fixtures remain in test tooling, not the live APIs. |
| Per-item partial-delivery workflow | **REVIEW** | Not implemented in the data model; endpoint rejects it. It needs a business decision and a safe schema/workflow design before it can be treated as a supported workflow. No feature was added here. |
| PostgreSQL 18.7-specific integration cases | **REVIEW** | The available disposable server is 18.6. Do not infer 18.7 catalog/concurrency behavior from 18.6 results. |
| Real Gmail SMTP delivery and physical-device GPS permission behavior | **REVIEW** | Network SMTP was not reachable in the sandbox and no phone/HTTPS origin was used. App-level location consent, access, revocation and expiry have isolated checks; real device prompts and delivery remain external verification. |
| ReportLab local development dependency | **FIX** | `reportlab==4.5.1` was already pinned in `requirements.txt` but absent from the local venv, causing one initial PDF check to 500. Installing declared requirements fixed the test; no application source change was needed. Keep setup instructions installing `requirements.txt` before tests. |
| Confirmed unused modules, dead routes or unnecessary dependencies | **REMOVE: none confirmed** | This audit found no safe deletion candidate supported by usage and regression evidence. Do not remove business code based on names or route overlap alone. |

## Remaining verification limits

1. Overall Super Admin functional-control coverage remains **4.12%**, with **1,139 controls UNTESTED**. Repeated controls are not counted as passed merely because they are visible or navigable.
2. The entire product create/edit/archive/reactivation surface and all user/role management combinations are not individually verified.
3. Communication send/reply, attachment security and every notification interaction need explicit authenticated end-to-end assertions.
4. Real-DB EUR browser checkout, SMTP delivery and physical-device GPS remain outside this run.
5. Per-item partial delivery is unsupported.
6. PostgreSQL 18.7-specific tests remain open; the run used PostgreSQL 18.6.
7. The production build has the `OperationalOrders.jsx` mixed static/dynamic import warning noted above.

No active database, remote branch, pull request or deployment was modified by this audit.
