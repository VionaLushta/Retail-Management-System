# Super Admin upgrade

The existing application has separate historical invoices and storefront orders, product revision checks, inventory transaction tests, and a restricted logistics role. Authentication uses an opaque cookie and a single-process session store with fresh database role checks. Staff and customer mutations use a separate restricted database role.

## Implemented on this branch

- Account security lists active sessions for the signed-in user and can revoke other sessions. Responses expose timestamps and current-session state. The design inherits the local runtime's process-local session lifetime.
- Admin navigation includes business search, breadcrumbs, a persisted theme preference and a profile link. Product, customer and invoice searches use existing paginated APIs. Orders support exact order number lookup.
- The overview loads current fulfillment queue counts from the logistics API and links directly to the corresponding order or shipment list.
- The earlier admin routing fix remains on this branch. The default authenticated Super Admin route is /admin.

## Dependencies and remaining work

| Area | Finding and next implementation step |
| --- | --- |
| Security | Add persistent session storage and an append-only event ledger with separately granted read access. Capture minimal redacted before/after fields in the same transaction as each administrative change. Define finance permissions before extending the legacy payment role. |
| Catalog and inventory | Model categories, variants, verified costs and media, then add import preview and validated writes. Add a stock movement ledger and reconcile reservation semantics with the existing order inventory trigger. |
| Customers and orders | Link support and administrative notes through customer and order IDs. Authorize access to each contact or address projection. Model returns and refunds separately from delivery status. |
| Communication and support | Add staff conversation membership and customer ticket ownership, with separate customer notification events emitted from committed order changes. |
| Logistics and finance | Persist retry appointments, verified collection outcomes and reconciled courier settlements. Preserve legacy GBP and group storefront money by currency. |
| Reporting and analytics | Define dated source-specific aggregates before adding exports or model training. Gross and net profit require verified cost data. Forecasting requires a documented evaluation and sufficient dated records. |
| Performance | Split the admin bundle by route and measure large queries in a reviewed staging database before applying new indexes. |

Migrations for subsequent phases should be additive and verified with the restricted account writer. External courier telemetry and payment confirmation require provider contracts and credentials.

## Run locally

On Windows, run `powershell -File tools/start_local.ps1` from the repository root after configuring the protected local API and frontend dependencies. The launcher opens `http://127.0.0.1:5173/admin`. If those services are already running, restart the backend to load the session API changes, then open `/admin` with an existing authorized Super Admin account. Restarting the local API expires its process-local sessions.

This increment requires no new PostgreSQL migration. Existing logistics migration 009 is required for live fulfillment metrics.

For the subsequent integration, see [Phase 2 security integration](PHASE_2_SECURITY.md).
