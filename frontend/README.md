Account lifecycle update: real registration, forgot/reset password and authenticated
password change forms now call the FastAPI account endpoints. Super Admin can create
accounts for the four real roles. These require the reviewed migration and separate
writer; see [Account security](../docs/ACCOUNT_SECURITY.md). Neon integration remains
unverified while connectivity is blocked. Demo never performs account writes.

# Retail Studio frontend

React + Vite + React Router, with responsive administrative workspaces and a
separate customer storefront. Protected profiles and database data/grants are unchanged. Application policy adds
only authenticated catalog:read for customer and authorized product-reading staff.

## Start on Windows

Use Node 22.12+ (tested with Node 26.13.0). From the repository root:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open **http://127.0.0.1:5173**. Use `npm.cmd` if PowerShell blocks npm.ps1; do
not change execution policy. Vite binds only loopback and refuses an occupied
5173 port. Frontend startup does not start FastAPI, PostgreSQL or any importer.
Live sign-in requires the separately authorized secure backend launcher running.

Default mode is **live**. The sign-in page has explicit demo-role buttons which
switch to an offline preview with public source-product samples and synthetic
business fixtures, without credentials. For a database-free
demo from first render:

```powershell
$env:VITE_DATA_MODE = 'demo'
npm.cmd run dev
# After stopping the dev server:
Remove-Item Env:VITE_DATA_MODE
```

Demo starts as Super Admin; sign out to choose another demo role. Role, cart and
edits are memory-only and reset on reload. Expense edits additionally reset on
leaving that page. Overview/reports explicitly use baseline synthetic fixtures.
No tokens, passwords, profile data or carts are stored in localStorage/sessionStorage.

## Experiences and existing backend roles

| Experience | Backend role | Pages and boundaries |
| --- | --- | --- |
| Super Admin | `super_admin` | Overview, products/customers/invoices and details, team/role interfaces, reports. Management forms/deletion confirmations cannot persist. |
| Read-Only Admin | `supervisor` | Overview, products/customers/invoices and details, reports. No team or write controls. |
| Expense Manager | **DEMO ONLY** `expense_demo` | Overview, expense listing/details, in-memory add/edit/delete, search, category distribution and monthly baseline reports. Never sent as an authenticated backend role. |
| Customer | `customer` | Store, catalog, bag, delivery checkout, account settings, registration and linked invoices. |

The existing **payment_admin is not an expense role**. It receives only the
supported staff invoice workspace. Customer information remains withheld by the
backend; existing permissions are not expanded.

Guests use `/api/public/products` and `/api/public/products/{id}`. Signed-in
customers use the authenticated catalog. Both return product fields only.
Guest checkout redirects to sign-in and preserves the bag during the navigation.

Preview mode includes all 4,070 distinct StockCodes from the supplied Online Retail.xlsx,
with the first positive historical row price per StockCode and a source-row number.
All 541,909 source rows were scanned. 3,938 codes have a positive historical price;
132 have no positive price and explicitly show Price unavailable (no cart addition).
These are not live database results or verified current prices. Other preview
customers, invoices, users, expenses and reports remain synthetic. No original
customer IDs or real invoice data are exported into frontend fixtures.

Local AI-generated product illustrations are matched by StockCode AND
normalized description and shared by staff/customer views. Unmatched products or
failed images show an honest placeholder; no unrelated image is assigned by ID.
See public/images/products/README.md for attribution and exact coverage. Country
of manufacture is unavailable. Source Country is a transaction/customer location,
not product origin. Flags and product descriptions do not prove manufacture origin.

Signed-in customers enter the recipient name, delivery address and phone number.
They can look up the address in Google Maps or use browser location permission
to open their current position as a pin. Orders store the typed delivery address.
The pin is available in the current checkout and confirmation. Posta Lumi,
Posta Mali and Posta Ylli are test couriers. Customers choose cash or card on
delivery. Live checkout requires the protected Neon backend,
configured account writer and migrations
[`002_customer_orders.sql`](../database/migrations/002_customer_orders.sql)
through [`004_order_status_and_profile.sql`](../database/migrations/004_order_status_and_profile.sql).
My Account lets customers edit their names and view their own order history.
Super Admin manages statuses under Orders. The demo catalog supports browsing
and preview bags. Placing orders requires real sign-in. SMTP account and order
notifications use the backend's Gmail configuration in `backend/.env`.

## Existing API wiring

- POST `/api/auth/login`, GET `/api/auth/me`, POST `/api/auth/logout`.
- GET `/api/products`, `/api/products/{id}` for authorized staff.
- GET `/api/catalog/products`, `/api/catalog/products/{id}` for customers and authorized staff.
- GET `/api/customers`, `/api/customers/{id}` for authorized staff.
- GET `/api/invoices`, `/api/invoices/{id}` for authorized staff.
- GET `/api/my/invoices` for customers' own linked invoices.

Verified using mocks and synthetic ASGI fixtures, **not a live authenticated Neon
session**. Search and pagination use the documented contract. Sorting and catalog
status filters apply to the displayed page. Live dashboard counts use API totals;
complete revenue is not inferred from one page. There are no supported user-list,
expense, report, order, profile-update or business-write endpoints.
Those views are demo-only or disabled. Invoice status and inventory are not
invented. Historical invoice prices remain separate from current catalog prices.
Current display currency is GBP; cart arithmetic uses integer pence.

## Same-origin proxy and session security

Vite proxies only `/api` to fixed `http://127.0.0.1:8000`, with
`changeOrigin: false`. Browser Host and Origin are preserved together, retaining
FastAPI's origin equality check and HttpOnly cookie behavior. No permissive CORS,
origin rewrites, auth overrides or frontend database credentials. Requests use
same-origin credentials, bounded timeouts, safe errors and no automatic retries.
API failures never fall back to demo. Late live-session failures cannot replace
an explicitly selected demo session. No passwords, cookies or tokens are logged.

`VITE_API_BASE` accepts only `/api`; arbitrary remote URLs are rejected.
`VITE_DATA_MODE` accepts `live` or `demo`. All VITE settings are public, so never
place database credentials in them. The proxy is development-only and is not
bundled into dist. Production hosting needs a separately reviewed same-origin
reverse proxy and authentication policy. No deployment is configured.

## Architecture

- `src/components`: cards, tables, dialogs, pagination, placeholders and charts.
- `src/layouts`: administrative sidebar and storefront shells.
- `src/pages`, `src/routes`: domain views and guarded role-aware navigation.
- `src/services`: centralized API client, display permissions and decimal helpers.
- `src/contexts`, `src/hooks`: session/mode/cart state and abortable data loading.
- `src/demo`: invented fixtures, separate from API responses.
- `src/styles`: desktop/tablet/mobile CSS, focus states and reduced-motion support.

Charts use small accessible custom bars with text equivalents, without third-party
asset/service requests. Backend permissions remain authoritative.

## Verification

```powershell
npm.cmd test
npm.cmd run build
npm.cmd run test:browser
cd ..
.\.venv\Scripts\python.exe -B -m unittest discover -s frontend/tests -p test_*.py
.\.venv\Scripts\python.exe -B -m unittest backend.test_neon_runtime backend.test_foundation backend.test_auth
git diff --check
```

Component tests use jsdom and mocks. Browser tests use installed Windows Edge
(no download), own a temporary 127.0.0.1:5174 Vite server, block all API requests,
and close their own resources. Port 5174 must be free (override with RETAIL_TEST_PORT). Set RETAIL_TEST_BROWSER to
another installed Chromium executable if necessary. Screenshots are in ignored
`.test-build/`. Dependencies, test output and dist are ignored. `npm run preview`
serves static UI only; it does not proxy live API requests.

## Remaining course work

The frontend does not complete missing backend capabilities. Remaining work:
authorized live login/E2E verification; live catalog verification, registration,
expenses, business CRUD and report endpoints; and separately scoped
processing/ML, performance, Docker/CI/orchestration and presentation requirements.
Never enable database writes merely to make a demo button work.
