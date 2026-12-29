# Backend API contract for Frontend

This documents current code, not a deployed shared API. The machine-readable
[OpenAPI snapshot](openapi.json) is generated from `backend.main.app.openapi()`.

Staff historical sales reporting is available at `GET /api/reports/sales`.
See [administrative workspaces](ADMIN_WORKSPACES.md#api-contract) for date filters,
permission rules and the calculation policy for cancellations and returns.
Source of truth is `backend/routes.py`, `backend/auth.py` and `backend/schemas.py`.

## Availability and authentication

Local docs: `http://127.0.0.1:8000/docs`; live local schema: `/openapi.json`.
No shared development URL or default account exists yet. The normal launcher
accepts localhost peers/hosts only. All business routes require a valid login;
no role supplied in headers, query parameters or request JSON is trusted.

| Endpoint | Method | Success | Meaning |
| --- | --- | --- | --- |
| `/api/ready` | GET | 200 `{"status":"ready"}` | Verify the restricted database connection and read schema without a session |
| `/api/auth/login` | POST | 200 AuthUser + session cookie | Verify an existing active user |
| `/api/auth/me` | GET | 200 AuthUser | Current active user |
| `/api/auth/sessions` | GET | 200 ActiveSession[] | Current account's unexpired sessions in the local API process |
| `/api/auth/sessions/revoke-others` | POST | 204, no body | Revoke other sessions for this account, retaining the requesting session |
| `/api/auth/logout` | POST | 204, no body | Invalidate session; safe to repeat |
| `/api/auth/register` | POST | 201 AuthUser | Public customer creation; separate opt-in writer |
| `/api/auth/accounts` | POST | 201 AuthUser | Staff/customer creation; requires users:create |
| `/api/auth/accounts` | GET | 200 Page<AuthUser> | Team listing, requires users:read |
| `/api/auth/accounts/{user_id}` | PATCH | 200 AuthUser | Update or reactivate another account, requires users:update |
| `/api/auth/accounts/{user_id}` | DELETE | 204 | Deactivate another account, requires users:delete |
| `/api/auth/accounts/lookup` | POST | 200 AuthUser | Super Admin lookup by exact email, with role and account status |
| `/api/auth/accounts/role` | PATCH | 200 AuthUser | Super Admin changes another account's role by email. An effective change revokes sessions and pending reset links. |
| `/api/auth/change-password` | POST | 200 message | Authenticated self; current password required; sessions revoked |
| `/api/auth/forgot-password` | POST | 202 generic message | Background one-use reset-link request |
| `/api/auth/reset-password` | POST | 200 message | Consume unexpired token once; sessions revoked |
| `/api/products` | GET | 200 Page<Product> | Product listing |
| `/api/products/{product_id}` | GET | 200 ProductDetail | One product, including the catalog revision when installed |
| `/api/products` | POST | 201 ProductDetail | Super Admin creates an inactive product with zero stock |
| `/api/products/{product_id}` | PATCH | 200 ProductDetail | Super Admin updates stock code, description and current price |
| `/api/products/{product_id}/status` | PATCH | 200 ProductDetail | Super Admin deactivates or reactivates a product without deleting it |
| `/api/catalog/products` | GET | 200 Page<StockProduct> | Authenticated customer/staff read-only catalog |
| `/api/catalog/products/{product_id}` | GET | 200 StockProduct | One catalog product; product fields only |
| `/api/customers` | GET | 200 Page<Customer> | Customer listing |
| `/api/customers/{customer_id}` | GET | 200 CustomerDetail | Staff record with contact details and account-link indicator |
| `/api/customers` | POST | 201 CustomerDetail | Super Admin creates an unlinked commercial record |
| `/api/customers/{customer_id}` | PATCH | 200 CustomerDetail | Super Admin updates contact fields with the expected revision |
| `/api/customers/{customer_id}/history` | GET | 200 CustomerHistory | Staff reads independently paged orders and invoices |
| `/api/my/customer` | GET | 200 CustomerDetail or null | Customer reads the record linked to their own authenticated account |
| `/api/invoices` | GET | 200 Page<Invoice> | All-invoice listing for staff |
| `/api/invoices/{invoice_id}` | GET | 200 InvoiceDetail | Header, linked customer, full line occurrences |
| `/api/my/invoices` | GET | 200 Page<Invoice> | Customer's linked invoices only |
| `/api/my/orders` | POST | 201 OrderReceipt | Save a signed-in customer's order and delivery details |
| `/api/public/products` | GET | 200 Page<StockProduct> | Guest catalog with product fields only |
| `/api/public/products/{product_id}` | GET | 200 StockProduct | Guest product detail |
| `/api/inventory` | GET | 200 Page<StockProduct> | Super Admin inventory, with optional `low_stock=true` |
| `/api/inventory/{product_id}` | PATCH | 200 StockLevel | Super Admin sets `stock_quantity` with the last-read `expected_quantity` |
| `/api/auth/me` | PATCH | 200 AuthUser | Update the authenticated user's first and last names |
| `/api/my/orders` | GET | 200 Page<OrderSummary> | Customer's own orders |
| `/api/my/orders/{order_id}` | GET | 200 OrderDetail | Customer's own order detail |
| `/api/staff/orders` | GET | 200 Page<OrderSummary> | Order list for Super Admin |
| `/api/staff/orders/{order_id}` | GET | 200 OrderDetail | Super Admin reads purchased items, status and delivery details |
| `/api/staff/orders/{order_id}/status` | PATCH | 200 OrderSummary | Advance or cancel an order as Super Admin |
| `/api/my/orders/requests/{request_id}` | GET | 200 RecoveredOrder | Recover a receipt after an uncertain submission |
| `/api/my/orders/quote` | POST | 200 list of quote items | Refresh current prices and availability without placing an order |
| `/api/finance/report` | GET | 200 FinanceReport | Recorded orders and expenses, requires reports:read |
| `/api/finance/expenses` | GET | 200 Page<Expense> | Expense listing for Super Admin |
| `/api/finance/expenses` | POST | 201 Expense | Record an expense as Super Admin |
| `/api/finance/expenses/{expense_id}` | PATCH | 200 Expense | Replace editable fields of an active expense |
| `/api/finance/expenses/{expense_id}` | DELETE | 200 Expense | Cancel an active expense and retain its audit history |

The finance report includes all order statuses in `order_count`, `order_value`,
and `top_products`. The fields `cancelled_order_count` and
`cancelled_order_value` show the cancelled subset within the same UTC date
range, based on when the order was created. Both fields are null until
migration 010 grants the read-only runtime access to the order status column.
Order values do not represent collected payments.

`GET /api/ready` returns `503 database_unavailable` if the read profile cannot
connect or its required read schema or privileges are unavailable. It does
not validate the optional account/order writer or SMTP.

Team reads support `search`, `role`, `status`, `sort`, `direction` and
pagination. Administrative products, customers and invoices support allowlisted
sorts before pagination, and products support a catalog-status filter. Team
updates require migration `004_team_management.sql`. Deactivation preserves
linked records and invalidates sessions and outstanding reset tokens.

Order history and recovery require [migration 005](../database/migrations/005_order_history.sql).
Order details display the current fulfilment status, the saved line-price snapshot and
the selected payment-on-delivery method. A recovered receipt omits delivery
details and does not confirm payment. Catalog availability checks active status,
a positive price, and tracked quantity when the inventory migration is present.
Codes D and POST are excluded from checkout. Staff order lists accept
`status`, `sort`, `direction` and pagination.

Catalog writes require [008_product_catalog_management.sql](../database/migrations/008_product_catalog_management.sql).
Stock codes keep the existing case-sensitive uniqueness rule. A duplicate returns
`409`. Edit and status requests require the string `expected_revision` from the
latest staff detail response. A stale revision returns `412`. Catalog mutations do
not change stock or historical line prices. The products table has no category
field. Public and authenticated storefront catalogs only return available
products. The legacy `available_only` query parameter remains accepted.

Customer writes require [009_customer_management.sql](../database/migrations/009_customer_management.sql).
A supplied source ID must be unique. It is immutable after creation, and
customer writes never set an account link. Edits include every contact field and
use null to clear an optional field. An outdated revision returns
`412`. History matches orders through the existing account link and invoices
through the existing customer ID. Unlinked historical customers can have
invoices, and their order count and value remain zero. Recorded order value
includes all statuses and does not represent confirmed payment.

Inventory writes and order stock reservations require
[007_product_inventory.sql](../database/migrations/007_product_inventory.sql).
Without it stock is reported as untracked and stock changes are unavailable.
After it is applied new orders reserve stock and cancelling a reserved order
restores stock. Existing orders do not restore stock they never reserved.
The initial quantity is zero. An isolated environment needs separately approved
opening quantities before checkout is tested with the migration applied.

Finance reports accept inclusive dates `start` and `end`, interpreted in UTC,
and `group=day|month|year`. Without dates the range is the latest 30 UTC days.
Reported order value is the total of recorded orders in the range, irrespective
of payment. Customer and product counts are all-time counts. The report does not
infer realized revenue or profit from orders. Expense-only totals exclude
cancelled records, and are unavailable until
[migration 006](../database/migrations/006_finance_expenses.sql) is applied.
Expense updates and cancellation are audited in the same transaction, and
cancelled records cannot be changed. Super Admin can include them with
`status=cancelled` or `status=all` on the expense list route.

Account lifecycle routes are documented in [Account security](ACCOUNT_SECURITY.md):
registration, restricted staff creation, password change and one-use reset. They
require reviewed migrations and a separate opt-in writer.

Checkout uses the protected Neon profile and the opt-in writer after applying
[`002_customer_orders.sql`](../database/migrations/002_customer_orders.sql) and
[`003_order_delivery_details.sql`](../database/migrations/003_order_delivery_details.sql).
Send a UUID `request_id`, delivery `address`, `city`, `postal_code`, `country`,
`phone`, `payment_method` (`cash` or `card` on delivery), and `items` containing
`product_id`, `quantity` and the displayed `unit_price` as a decimal string.
The storefront sends `delivery` with `first_name`, `last_name` and a test
`courier` (`lumi`, `mali` or `ylli`). Older clients may omit `delivery`.
An optional `location` contains `latitude` and `longitude` for the delivery
pin. Apply [migration 005](../database/migrations/005_order_delivery_location.sql)
before enabling this workflow. The order detail returns the saved coordinates
when present. Shipment progress comes from the order status.
The server verifies the products and prices and calculates the total in GBP.
Retry an identical request with the same UUID to retrieve the original receipt.
A changed price, unavailable product or reused UUID with different input returns
409. The receipt contains `order_id`, `customer_id` (the customer's generated
account ID), `payment_method`, `total` and the test `courier` when selected.

Login JSON accepts `email`, `password` and optional `remember_me`. Extra fields are rejected. Email
identity is case-sensitive and must not have surrounding whitespace. Login
passwords have 1-128 characters / at most 512 UTF-8 bytes; this is distinct from
the stricter future account-creation password policy. Never put passwords in URLs.

AuthUser fields: `user_id: integer`, `first_name: string`, `last_name: string`,
`email: string`, `role: string`, `is_active: boolean`. Password hashes never appear.

Cookie name is `retail_session`, HttpOnly, path `/api`, SameSite=Strict, 30-minute
lifetime by default, and currently `Secure=false` for local development only.
Customers who opt in with `remember_me=true` receive a persistent cookie and
server-side session with a seven-day lifetime. Staff retain the 30-minute
lifetime. Sessions and
rate limits are in one process's memory and are lost on restart. The user's role
and activation are re-read from PostgreSQL on every authenticated request.

Authentication routes reject query parameters. If Origin is supplied, it must
equal the request base origin; `Sec-Fetch-Site: cross-site` is also rejected.
CORS is disabled. Remote deployment, cookie changes and development origins need
review before a frontend can log in against a shared API. An OpenAPI description
does not itself provision accounts or grant access.

## Authorization matrix

| Role | Staff products | Catalog products | Customers | All invoices/detail | My invoices |
| --- | --- | --- | --- | --- | --- |
| `super_admin` | Yes | Yes | Yes | Yes | No |
| `supervisor` | Yes | Yes | Yes | Yes | No |
| `payment_admin` | No | No | No | Yes (customer redacted) | No |
| `customer` | No | Yes | No | No | Own linked invoices only |

`catalog:read` permits only the two authenticated GET catalog routes. It is granted
to customer, supervisor and super_admin in application policy, not as a new
PostgreSQL grant. Catalog queries project the existing Product fields only and
use the same READ ONLY sessions, pagination and literal search validation as staff
reads. No public/anonymous access, writes, personal records or invoice access is
introduced. Restarting the backend is necessary to load new routes; no startup or
live database verification was performed while implementing them.

Products do not have images, country-of-manufacture or stock quantities in the
schema. Frontend AI illustrations are explicit local presentation assets matched
by stock code AND description. Excel Country belongs to transactions/customer
location and must not be presented as product origin. Preview source-row prices
are historical; live current_price remains the database value returned by the API.

The centralized capability policy is `backend/permissions.py`. `super_admin` has
read/create/update/delete capabilities for products, customers, invoices, payments
and users, plus report reads. `supervisor` has business/report reads only and no
user-account access. `payment_admin` has invoice reads and payment
read/create/update/delete capabilities only. Unknown roles/capabilities deny access.
Business and session reads use the read-only role. Account and customer order
writes use the separate restricted writer.

For `payment_admin`, invoice list/detail always return `customer: null`, even
when a customer exists. No customer identity/contact fields are fetched for these
responses. Use `invoice_id` / `invoice_no` for payment references. For other
permitted roles, existing customer projection behavior is unchanged. A null
customer therefore means absent **or withheld**; clients must not infer a missing
database relationship from it. Historical product data embedded in invoice lines
remains available, but standalone product routes are denied to payment admins.

`/api/my/invoices` scopes queries through `customers.user_id` from the server-side
session. A customer without a link receives an empty page. There is no customer
detail endpoint under `/api/my/invoices/{id}`. UI visibility is not access control;
the backend enforces the matrix independently.

## Pagination and search

Catalog and record lists accept:

| Parameter | Default | Validation |
| --- | --- | --- |
| `page` | 1 | Integer 1-1,000,000 |
| `page_size` | 20 | Integer 1-100 |
| `search` | omitted | String of at most 200 characters |

Unknown or repeated query parameters yield 422. Blank search is ignored. Search
is a case-insensitive literal substring, with SQL wildcard characters escaped.
Products search stock code/description; customers search source customer ID;
invoice lists search invoice number. The public and authenticated storefront catalogs
also search illustrated product names and accept `available_only=true` to limit
results to active products with positive prices, excluding discount and postage entries.
Those catalogs place illustrated products first. They return `stock_quantity` as
null before inventory tracking is enabled. With tracking enabled, the availability
filter also requires positive stock. Inventory limits low-stock results to active
products with five units or fewer. Other record lists use ascending
primary key by default. The administrative product, customer and invoice lists
accept `catalog_status`, `country` (exact, case-insensitive), and `year`,
respectively. They honor the route's allowed `sort` values and `direction=asc|desc`.
Inventory supports sorting by description or stock quantity. Staff orders support
filtering by `status` and sorting by ID, creation date, total or status. Filters and
sorting run before pagination. An out-of-range page has empty items
and retains the filtered total. Detail routes accept no query parameters; IDs
must be positive signed-64-bit integers. Treat identifiers as opaque, not values
to compute with; future large IDs may need explicit JavaScript precision handling.

Every Page<T> has `items: T[]`, `total: integer`, `page: integer`, `page_size: integer`.

## Response models

| Model | Fields |
| --- | --- |
| Product | `product_id: integer`, `stock_code: string`, `description: string|null`, `current_price: decimal string`, `is_active: boolean` |
| Customer | `customer_id: integer`, `original_customer_id: string|null`, `first_name`, `last_name`, `email`, `phone`, `country`: each `string|null` |
| Invoice | `invoice_id: integer`, `invoice_no: string`, `invoice_date: ISO datetime string without timezone`, `customer: Customer|null`, `total: decimal string` |
| InvoiceDetail | All Invoice fields plus `items: InvoiceItem[]` |
| InvoiceItem | `invoice_item_id: integer`, `product: Product`, `quantity: integer`, `unit_price: decimal string`, `line_total: decimal string` |

Important semantics:

- `Product.current_price` maps to database `products.unit_price`. It is a catalog
  initializer, not an authoritative price for historical invoice lines.
- `Customer.original_customer_id` maps to `customers.source_customer_id`. It is
  opaque text: preserve leading zeros and never coerce it to a number.
- Line `unit_price` is historical. `line_total = quantity * unit_price`; invoice
  `total` is the signed sum of all line occurrences. Do not deduplicate or replace
  prices using Product.current_price. Monetary JSON values are strings; use exact
  decimal handling when calculating rather than binary floating point.
- Cancellation prefixes, negative quantities, zero-price lines and repeated
  occurrences are intentional. A negative quantity alone does not establish an
  explicit cancellation relationship or payment/refund state.
- Invoice timestamps are naive historical times. Do not append `Z` or silently
  treat them as UTC. Product descriptions come from the catalog; the current API
  does not expose a historical per-line description.
- Customer fields may be null. Do not invent names or email addresses. Imported
  products may all be inactive; this does not hide historical transactions.
- Invoice country and staging source-row numbers exist in PostgreSQL but are
  not exposed by current response models. Customer.country is not a substitute
  for an unexposed transaction-country field.

Use [synthetic examples](examples/) for mocks: product/customer pages, a repeated
negative invoice detail with a missing customer, the empty page, an AuthUser,
and an error envelope. Example IDs/accounts are not provisioned real records.

## Errors and browser handling

Application errors normally have:

```json
{"error":{"code":"unauthenticated","message":"Authentication required."}}
```

| Status | Meaning / action |
| --- | --- |
| 401 | Missing, invalid, expired or inactive session; show login |
| 403 | Wrong role or denied local/origin access; do not retry with spoofed roles |
| 404 | Resource does not exist |
| 405 | Unsupported method |
| 422 | Invalid body, path or query |
| 429 | Login throttled; honor Retry-After |
| 503 | Database unavailable or runtime credentials fail privilege checks |
| 500 | Sanitized unexpected server failure |

Untrusted Host headers can produce middleware-level 400 plaintext. Upstream
proxy/network errors may also be non-JSON. Parse defensively. Current local API
adds no-store/nosniff headers on its normal request path. Never display or log
passwords, cookies, database exception text or connection strings.

## Contract change workflow

Update response models/routes, relevant fixture tests, this document, synthetic
examples and the OpenAPI snapshot together in a reviewed change. Do not add an
authentication bypass, database password, default account or automatic import to
make an example runnable. Payment/CRUD/session/hosting changes are separate scope.

## Read-only database profiles (Phase 3 Step 1)

`DB_ENV=local` (default) uses existing `PGHOST`/`PGPORT`/`PGDATABASE` settings.
Host defaults to `127.0.0.1` and must be `127.0.0.1`, `localhost` or `::1`.
Database names are validated identifiers, not fixed to a particular database.
A complete `API_PGUSER`/`API_PGPASSWORD` pair takes precedence; partial pairs fail.
The existing local `PGUSER`/`PGPASSWORD` fallback remains subject to the
SELECT-only privilege gate. No default database credentials exist.

`DB_ENV=neon_development` now uses the existing Windows DPAPI CurrentUser runtime
artifact, not plaintext environment credentials. The dedicated operator command,
for a separately authorized local startup, is `python -B -m backend.neon_local`.
See [secure local Neon startup](NEON_LOCAL_STARTUP.md).

All Neon entry points enforce the approved direct-endpoint SHA-256 pin, port 5432,
database `neondb`, exact role `retail_api_readonly`, verify-full TLS and the fixed
CA path/byte pin. Optional legacy public NEON target settings must match the
protected profile; NEON_API_PGPASSWORD is rejected. Libpq service/hostaddr/options
redirection fails before connecting. A Neon-only process latch prevents fallback
on loading/session failure. Startup and every request-scoped session verify
identity, TLS, READ ONLY state and approved least privileges. Configuration and
session errors expose only static messages.

`APP_ENV` still permits only development/local/test; Neon selection does not
enable public hosting. The dedicated path does not load the local .env. Existing
local-profile .env loading and credentials remain unchanged. No pooling, writes,
provisioning or migrations are enabled; the provisioning version gate remains
180006. Offline tests do not establish live connectivity or prove current Windows
DPAPI/NTFS/certificate/grant behavior. A separately authorized live local startup
of the new path is still required.

## AI & Business Intelligence

The Super Admin-only workspace at `/app/intelligence` uses `GET /api/bi/{module}`
with the existing cookie session. Available modules are `forecast`, `segments`,
`recommendations`, `basket`, `inventory`, `abc`, `anomalies` and `reports`.
The response includes the effective inclusive date period and the module rows.
Forecast and inventory also include historical evaluation where enough history is
available. Segments include up to 100 customer-level classifications.

Use ISO dates in optional `start` and `end` filters. The maximum window is 731
days and the default is up to 365 observed days. Operational analytics omit the
last observed invoice date as potentially partial. Advanced reports can include
it. Forecast and inventory accept a `horizon` of 7, 30 or 90 (default 30).
Recommendations require `customer_id` from the customer record.
Segments accept an optional `segment` to filter the customer-level rows. ABC returns whole-period class totals and accepts `abc_class` (A, B or C) for the ranked product rows.

`GET /api/bi/reports/export/csv` and `GET /api/bi/reports/export/xlsx` accept the
same dates as the report. `GET /api/bi/reports/export/pdf` downloads a paginated
PDF generated by FastAPI. Reports, report exports and Smart Inventory accept
`source=live`. Live orders use UTC, retain native currencies and report
cancellations separately. Historical results exclude order-linked storefront
invoices. `GET /api/bi/performance` provides chronological evaluations and the
recorded recommendation benchmark. Recommendations accept a `strategy` of
`peers`, `items`, `popularity` or `hybrid`.

All endpoints are read-only. They count positive-price, positive-quantity
purchase lines and exclude cancellation invoices and returns. Money uses the
historical line price in GBP. Missing stock remains null and yields no shortage
estimate. Recommendations display current catalog status so historical product
signals are distinct from availability.

Live BI forecasts accept `source=live` and return daily order-count projections
from completed UTC order days. Live inventory returns projected shortage dates
and may include a conditional scheduled-receipt scenario. That scenario is
separate from the available-stock projection. Neither analytics route changes
inventory or creates orders.

### Operational returns and BI readiness

Super Admins use `POST /api/staff/orders/{order_id}/returns` to record a physical
return for a delivered order. The request contains `request_id`, `product_id`,
`quantity`, and `restock`. Repeating the order and request ID with the same
fields returns the original receipt timestamp. A conflicting request or a
quantity above the remaining delivered units returns 409. Restock changes
available inventory in the same transaction. Payment and historical invoices
are outside this operation.

Live report periods include returned and restocked units on the UTC return
receipt date when migration 015 is available. Order value remains gross order
value. Empty return fields indicate unavailable return data. Model Performance
reports live capability, quality checks and chronological candidate evaluation
readiness separately from the historical forecast and ranking metrics.

## Health and release rehearsal

`GET /api/live` checks whether the app can respond. It makes no database
connection. The existing `GET /api/ready` verifies the restricted database
connection and expected base schema. The rehearsal edge keeps readiness
private. Responses carry a server-generated `X-Request-ID` used in sanitized
structured logs. The HTTPS origin profile retains loopback binding and
rejects foreign authentication origins.

## Inventory ledger in the release candidate

`GET /api/inventory` returns optional ledger fields when installed.
`POST /api/inventory/{product_id}/operations` uses a product version and
request UUID to apply and audit a stock operation atomically.
`GET /api/inventory/{product_id}/history` returns paginated quantity changes
and operation flags. Both routes require Super Admin. The history projection
omits staff identity, internal notes and idempotency metadata.

## Operational EUR checkout, dispatch and billing

| Endpoint | Access | Contract |
| --- | --- | --- |
| `POST /api/my/eur-quote` | Customer | Reprices the basket in EUR using configured catalog prices and delivery fee. |
| `POST /api/my/orders` | Customer | Accepts `currency: "EUR"` for native checkout with Cash on Delivery or Card on Delivery. The server validates the saved quote against current pricing on submission. New EUR orders require address_details with a canonical municipality matching city and a nonblank house_number. The phone and postal code are validated for Kosovo. Legacy GBP callers can omit currency. |
| `PUT /api/staff/products/{product_id}/eur-price` | Super Admin | Sets an independent EUR price using `price`. An explicit null disables EUR checkout for that product. |
| `GET /api/staff/couriers` | Super Admin | Lists active courier accounts eligible for assignment. |
| `PUT /api/staff/deliveries/{order_id}/courier` | Super Admin | Assigns or reassigns the account identified by `user_id`. An explicit null clears the account assignment. |
| `GET /api/courier/deliveries` | Courier | Returns jobs assigned to the caller, including completed and failed deliveries. |
| `PATCH /api/courier/deliveries/{order_id}` | Assigned courier | Advances the existing shipment state, recording a reason for failed delivery and collection for delivered COD orders. |
| `GET /api/operational-invoices` and `GET /api/operational-invoices/{order_id}` | Owner, Super Admin, Supervisor, Payment Admin, currently assigned Courier | Returns invoices in their original currency. Payment Admin receives redacted billing data. Courier sees the assigned billing document and balance with payment event history withheld. |
| `GET /api/operational-invoices/{order_id}/pdf` | Owner, Super Admin, Supervisor, Payment Admin, currently assigned Courier | Streams an A4 PDF attachment using the authorized invoice projection. Each request checks current ownership or assignment. |
| `POST /api/operational-invoices/{order_id}/payments` | Super Admin | Accepts `request_id`, `kind` (payment or refund), positive decimal `amount` and an external `reference`. |

Retry a financial event using its original request UUID and payload. A conflicting retry, reused external reference, overpayment or excessive refund is rejected. Amounts inherit the invoice currency. Cash reconciliation requires recorded delivery collection. A refund records money returned outside Retail Studio and is reported separately from the invoice's original outstanding balance. See [OpenAPI](openapi.json) for field definitions.


## Communication and customer experience

See [Communication Center](COMMUNICATION.md), [customer experience](CUSTOMER_EXPERIENCE.md)
and the [OpenAPI snapshot](openapi.json) for request schemas and status codes.

| Path | Scope |
| --- | --- |
| GET /api/my/wishlist and /api/my/wishlist/ids | Authenticated customer, current account only |
| PUT or DELETE /api/my/wishlist/{product_id} | Authenticated customer, idempotent |
| GET or PUT /api/auth/notification-preferences | Authenticated account, current account only |
| GET /api/orders/{order_id}/tracking | Owning customer, assigned courier, Super Admin or Logistics Manager |
| PUT or DELETE /api/courier/deliveries/{order_id}/location | Assigned courier; publishing requires an active shipment and explicit boolean consent |
| PUT /api/logistics/shipments/{order_id}/estimate | Super Admin or Logistics Manager |
| /api/communication/* | Authenticated, with participant checks and same-origin enforcement |

See [Order lifecycle](ORDER_LIFECYCLE.md) for operational history, exports, polling and the courier state transitions.
## Financial performance analytics

`GET /api/finance/performance` requires `reports:read` (Super Admin or Supervisor).
Optional query parameters are `start`, `end` (inclusive ISO dates in UTC),
`group` (day, month, year), `currency` (GBP or EUR), and `format` (json, csv, xlsx).
JSON returns summary and period buckets with exact decimal strings, including
order value, gross issued invoices, collected payments, refunds, net collections,
current outstanding balance of the selected invoice cohort, order/cancellation
counts, weighted cancellation percentage and expenses. Expenses are returned
only when the caller has `expenses:read` and selects GBP. Null indicates an
unavailable expense total or a cancellation rate with no orders.
CSV and XLSX apply the same authorization and filters and include definitions.
The query reads operational invoices and confirmed payment events in a single
read-only transaction using the existing restricted operational account. Legacy
historical invoices and payments remain in their existing reporting modules.
See [financial performance verification](FINANCIAL_PERFORMANCE.md) for definitions
and the isolated rehearsal.
