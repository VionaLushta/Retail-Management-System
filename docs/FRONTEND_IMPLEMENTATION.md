# Frontend implementation and verification

The frontend now shares source-product images across roles. Backend adds only
authenticated read-only catalog routes and catalog:read application capability.
Database data/grants, runtime profile, credentials, ACL, TLS and provisioning
version policy remain unchanged. Existing
unrelated working-tree changes were preserved. No Git publishing or deployment.

## Pages and boundaries

- Super Admin: overview; products/customers/invoices with search, pagination,
  sorting and detail views; disabled management forms and deletion confirmation;
  team/role interfaces; sales, customer, product, country and monthly reports.
- Read-Only Admin (`supervisor`): overview, record views and reports; no write or
  user-management navigation. Backend permissions remain authoritative.
- Expense Manager: DEMO ONLY overview, expenses/search/details, in-memory
  add/edit/delete and monthly/category reports. No expense backend exists.
  Existing `payment_admin` remains a distinct staff invoice workspace.
- Customer: storefront, catalog/detail, memory-only cart/quantity/removal,
  disabled checkout preview, login, disabled registration, account/settings and
  own-invoice history/summaries. Catalog reads use the dedicated authenticated
  customer catalog. Offline preview products are source samples; other records
  remain synthetic. Checkout is still unavailable.

Admin demo management forms never persist. Expense edits are page-memory-only,
reset on navigation and explicitly labelled; report baselines remain synthetic.
No real order or payment success is simulated. Inventory and invoice status are
not invented. Live full financial reporting awaits dedicated endpoints.

## Verification

- 32 frontend component/service/routing tests passed after the image/catalog update.
- 7 new offline catalog tests passed for role boundaries, projections, input
  validation and no writes. Existing staff restrictions remain intact.
- Vite production build passed (approximately 256 KB JS / 80 KB gzip).
- Installed Edge: 1440px desktop, 390px mobile and 768px tablet checks passed,
  including role navigation, cart, disabled checkout and page overflow checks.
  Zero real API requests and zero browser runtime errors in that demo run.
  Screenshots were inspected; test artifacts remain ignored.
- 3 synthetic FastAPI ASGI tests passed: preserved Host/Origin and cookie
  sessions, foreign-origin rejection, and rejection when only Host is rewritten.
- Existing offline Python suite: 318 tests ran, 2 skipped. Six real-database or
  backend-listener tests excluded; real psycopg.connect blocked throughout.
- git diff --check passed.

Live authenticated Neon/HTTP integration was **not performed**. Mock tests do not
prove current accounts, credentials, backend uptime or real data-query success.

## Start and remaining work

See [frontend README](../frontend/README.md) for Windows npm.cmd commands, explicit
demo mode, proxy configuration, role mapping and tests. Frontend uses only
127.0.0.1:5173; live mode needs a separately started authorized backend.

Remaining work: authorized real login/E2E; live catalog verification and own-invoice detail;
registration/account updates; approved business CRUD; expense model/API/role;
orders/checkout/payments; full reporting endpoints; measured optimization and the
professor's advanced processing/ML, container/automation/orchestration and
presentation requirements. Do not broaden the read-only role automatically.

## File manifest

New files:

- frontend/.gitignore
- frontend/index.html
- frontend/package.json
- frontend/package-lock.json
- frontend/vite.config.js
- frontend/src/main.jsx
- frontend/src/components/UI.jsx
- frontend/src/contexts/AppContext.jsx
- frontend/src/demo/fixtures.js
- frontend/src/hooks/useResource.js
- frontend/src/layouts/AdminLayout.jsx
- frontend/src/layouts/StoreLayout.jsx
- frontend/src/pages/AdminPages.jsx
- frontend/src/pages/Expenses.jsx
- frontend/src/pages/Login.jsx
- frontend/src/pages/StorePages.jsx
- frontend/src/routes/AppRoutes.jsx
- frontend/src/services/api.js
- frontend/src/services/policy.js
- frontend/src/styles/app.css
- frontend/tests/app.test.jsx
- frontend/tests/dom-setup.mjs
- frontend/tests/test_proxy_contract.py
- frontend/tools/test.mjs
- frontend/tools/browser-check.mjs
- docs/FRONTEND_IMPLEMENTATION.md

Updated files (including pre-existing uncommitted documentation):

- frontend/README.md
- frontend/.env.example (public settings only)
- README.md
- docs/FRONTEND_ONBOARDING.md
- docs/PUBLICATION_READINESS.md
- docs/NEON_LOCAL_STARTUP.md


## Source-product image update

New files: backend/test_catalog.py; frontend/src/demo/dataset-products.json;
frontend/src/services/product-images.js; frontend/public/images/products/README.md;
eight product PNGs named by StockCode (85123A, 71053, 84406B, 84029G, 84029E,
22752, 21730, 22633). Updated backend/routes.py, backend/permissions.py and the
API contract/OpenAPI snapshot; shared ProductArt, fixtures, admin/store views,
role banners, API resource allowlist, CSS, tests and documentation. No credential,
profile, data import or database permission change.

Product sample prices are historical first-positive source rows, not verified
current database prices. Country of manufacture is explicitly unavailable.
Country-based demo analytics remain synthetic transaction geography. PNGs are
AI illustrations, not verified source photographs. Other catalog products without
an exact stock-code/description image match retain the missing-image placeholder.


## Complete source catalog follow-up

Offline preview expanded from eight records to all 4,070 distinct source StockCodes
across 541,909 workbook rows. 3,938 codes have a positive historical price; 132
remain visible with unavailable prices and cannot be added to the bag. No customer
IDs, real invoices or transaction countries were exported. The eight generated
illustrations remain the only covered images; other products use an honest
placeholder. Live API mode remains separate and never uses source data as fallback.

A reproducible read-only product projection tool lives at
frontend/tools/build_catalog_preview.py, with synthetic tests and a sanitized
summary in frontend/src/demo/dataset-catalog-summary.json. This does not import or
change any database. All role product views share the expanded offline catalog.


Complete-catalog verification: 34 frontend tests and 6 frontend-related Python
tests passed, including source projection and fractional-penny precision. Build
passed at approximately 466 KB JS / 148 KB gzip after removing repeated metadata
from the source catalog representation. Source prices retain their exact decimal
strings; values that cannot be represented in integer pennies are not accepted
into the preview bag. Missing prices are never displayed as zero.
