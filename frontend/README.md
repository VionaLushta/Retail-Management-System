# Retail Studio frontend

React + Vite + React Router, with responsive administrative workspaces and a
separate customer storefront. Protected profiles and database data/grants are unchanged. Application policy adds
only authenticated catalog:read for customer and authorized product-reading staff.

## Start on Windows

With dependencies and the Neon runtime configured, double-click **Open Retail Studio.cmd**
in the repository root. It opens the storefront in Chrome Guest, separate from
your regular Chrome profile. Close all Guest windows after shopping to end the
Guest session. If both project servers are already running, the launcher reuses them.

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

The login page offers three role choices. The selected role identifies the sign-in
form, and the backend account determines the destination. Customers can register
publicly. Staff accounts are created by a signed-in Super Admin through
**Create account**. Registration and account changes require the reviewed migration
and separate writer described in [Account security](../docs/ACCOUNT_SECURITY.md).

All workspaces require a session. No passwords, cookies or tokens are stored in
localStorage or sessionStorage.

## Experiences and existing backend roles

| Experience | Backend role | Pages and boundaries |
| --- | --- | --- |
| Super Admin | `super_admin` | Overview, products/customers/invoices and details, team/role interfaces, reports. Individual product edits and payment confirmations require migration 010. |
| Read-Only Admin | `supervisor` | Overview, products/customers/invoices and details, reports. No team or write controls. |
| Expense Manager | `payment_admin` | Existing accounts retain the invoice workspace. The role can no longer be assigned. |
| Customer | `customer` | Store, catalog, bag, delivery checkout, account settings, registration and linked invoices. |

The existing **payment_admin is not an expense role**. It receives only the
supported staff invoice workspace. Customer information remains withheld by the
backend; existing permissions are not expanded.

Guests use `/api/public/products` and `/api/public/products/{id}`. Signed-in
customers use the authenticated catalog. Both return product fields only.
Guest checkout redirects to sign-in and preserves the bag during navigation.
The bag and wishlist use tab-scoped session storage and clear on logout.
Restored bag items are checked against the authenticated catalog before checkout.
The storefront starts with available items. Categories are inferred from product descriptions.

Local AI-generated product illustrations are matched by StockCode AND
normalized description and shared by staff/customer views. Unmatched products or
failed images show an honest placeholder; no unrelated image is assigned by ID.
See public/images/products/README.md for attribution and exact coverage. Country
of manufacture is unavailable. Source Country is a transaction/customer location,
not product origin. Flags and product descriptions do not prove manufacture origin.

Signed-in customers enter the recipient name, delivery address and phone number.
They can look up the address in Google Maps or use browser location permission
to open their current position as a pin. Orders store the typed delivery address.
The pin is available in the current checkout and confirmation. See [shipping setup](../docs/SHIPPING.md) for courier availability. Customers choose cash or card on
delivery. Live checkout requires the protected Neon backend,
configured account writer and migrations
[`002_customer_orders.sql`](../database/migrations/002_customer_orders.sql)
through [009](../database/migrations/009_inventory_operations.sql).
See [store operations](../docs/STORE_OPERATIONS.md) for migration 010.
My Account lets customers edit their names and view their own order history.
Super Admin manages statuses under Orders. Placing orders requires sign-in. SMTP account and order
notifications use the backend's Gmail configuration in `backend/.env`.

## Existing API wiring

- POST `/api/auth/login`, GET `/api/auth/me`, POST `/api/auth/logout`.
- GET `/api/products`, `/api/products/{id}` for authorized staff.
- GET `/api/catalog/products`, `/api/catalog/products/{id}` for customers and authorized staff.
- GET `/api/customers`, `/api/customers/{id}` for authorized staff.
- GET `/api/invoices`, `/api/invoices/{id}` for authorized staff.
- GET `/api/my/invoices` for customers' own linked invoices.

Automated tests use mocks and synthetic ASGI fixtures. Search and pagination use the documented contract. Sorting and catalog
status filters apply to the displayed page. Live dashboard counts use API totals;
complete revenue is not inferred from one page. The sales chart uses delivered orders grouped by order month. Historical invoice prices remain separate from current catalog prices.
Current display currency is GBP; cart arithmetic uses integer pence.

## Same-origin proxy and session security

Vite proxies only `/api` to fixed `http://127.0.0.1:8000`, with
`changeOrigin: false`. Browser Host and Origin are preserved together, retaining
FastAPI's origin equality check and HttpOnly cookie behavior. No permissive CORS,
origin rewrites, auth overrides or frontend database credentials. Requests use
same-origin credentials, bounded timeouts, safe errors and one retry for transient record detail failures. Writes are never retried automatically.
No passwords, cookies or tokens are logged.

`VITE_API_BASE` accepts only `/api`; arbitrary remote URLs are rejected.
All VITE settings are public, so never
place database credentials in them. The proxy is development-only and is not
bundled into dist. Production hosting needs a separately reviewed same-origin
reverse proxy and authentication policy. No deployment is configured.

## Architecture

- `src/components`: cards, tables, dialogs, pagination, placeholders and charts.
- `src/layouts`: administrative sidebar and storefront shells.
- `src/pages`, `src/routes`: domain views and guarded role-aware navigation.
- `src/services`: centralized API client, display permissions and decimal helpers.
- `src/contexts`, `src/hooks`: session/cart state and abortable data loading.
- `src/demo`: synthetic test fixtures, excluded from the application bundle.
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

Component tests use jsdom. Browser tests use installed Chrome and an isolated
Vite server on port 5174. They simulate the API and check authorization redirects,
the three login flows, cookie restoration after refresh and logout.
Use RETAIL_TEST_PORT or RETAIL_TEST_BROWSER to override the port or executable.
`npm run preview` serves static UI without the development API proxy.

## Remaining course work

The frontend does not complete missing backend capabilities. Remaining work:
authorized live login/E2E verification; live catalog verification, registration,
expenses, business CRUD and report endpoints; and separately scoped
processing/ML, performance, Docker/CI/orchestration and presentation requirements.
