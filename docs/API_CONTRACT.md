# Backend API contract for Frontend

This documents current code, not a deployed shared API. The machine-readable
[OpenAPI snapshot](openapi.json) is generated from `backend.main.app.openapi()`.
Source of truth is `backend/routes.py`, `backend/auth.py` and `backend/schemas.py`.

## Availability and authentication

Local docs: `http://127.0.0.1:8000/docs`; live local schema: `/openapi.json`.
No shared development URL or default account exists yet. The normal launcher
accepts localhost peers/hosts only. All business routes require a valid login;
no role supplied in headers, query parameters or request JSON is trusted.

| Endpoint | Method | Success | Meaning |
| --- | --- | --- | --- |
| `/api/auth/login` | POST | 200 AuthUser + session cookie | Verify an existing active user |
| `/api/auth/me` | GET | 200 AuthUser | Current active user |
| `/api/auth/logout` | POST | 204, no body | Invalidate session; safe to repeat |
| `/api/auth/register` | POST | 201 AuthUser | Public customer creation; separate opt-in writer |
| `/api/auth/accounts` | POST | 201 AuthUser | Staff/customer creation; requires users:create |
| `/api/auth/accounts/role` | PATCH | 200 AuthUser | Super Admin changes another account's role by email. An effective change revokes sessions and pending reset links. |
| `/api/auth/change-password` | POST | 200 message | Authenticated self; current password required; sessions revoked |
| `/api/auth/forgot-password` | POST | 202 generic message | Background one-use reset-link request |
| `/api/auth/reset-password` | POST | 200 message | Consume unexpired token once; sessions revoked |
| `/api/products` | GET | 200 Page<Product> | Product listing |
| `/api/products/{product_id}` | GET | 200 Product | One product |
| `/api/catalog/products` | GET | 200 Page<Product> | Authenticated customer/staff read-only catalog |
| `/api/catalog/products/{product_id}` | GET | 200 Product | One catalog product; product fields only |
| `/api/customers` | GET | 200 Page<Customer> | Customer listing |
| `/api/customers/{customer_id}` | GET | 200 Customer | One customer |
| `/api/invoices` | GET | 200 Page<Invoice> | All-invoice listing for staff |
| `/api/invoices/{invoice_id}` | GET | 200 InvoiceDetail | Header, linked customer, full line occurrences |
| `/api/my/invoices` | GET | 200 Page<Invoice> | Customer's linked invoices only |
| `/api/my/orders` | POST | 201 OrderReceipt | Save a signed-in customer's order and delivery details |
| `/api/public/products` | GET | 200 Page<Product> | Guest catalog with product fields only |
| `/api/public/products/{product_id}` | GET | 200 Product | Guest product detail |
| `/api/auth/me` | PATCH | 200 AuthUser | Update the authenticated user's first and last names |
| `/api/my/orders` | GET | 200 Page<OrderDetail> | Customer's own orders with saved product snapshots |
| `/api/my/orders/{order_id}` | GET | 200 OrderDetail | Customer's own order detail |
| `/api/my/orders/purchases` | GET | 200 Page<PurchaseEntry> | Customer's own purchase lines |
| `/api/my/orders/{order_id}/products/{product_id}` | GET | 200 Product | Current price and availability for a product on an owned order |
| `/api/my/orders/{order_id}/cancel` | POST | 200 OrderSummary | Cancel an owned pending order |
| `/api/staff/orders` | GET | 200 Page<OrderSummary> | Order list for Super Admin |
| `/api/staff/orders/{order_id}/status` | PATCH | 200 OrderSummary | Advance or cancel an order as Super Admin |

Customer order and purchase lists accept `page`, `page_size`, `search` (product
name or stock code), `order_number`, `status`, `payment_method`, `from_date`,
`to_date` and `sort`. Date filters are inclusive UTC calendar dates. Purchase entries retain
order-time names, quantities and prices. Orders are sorted newest first.

Migration `007_order_status_history.sql` records new status changes transactionally.
For orders placed before the migration, it records the known placement time.
Earlier transitions cannot be reconstructed. A delivered status alone does not
prove payment was collected.

Public and customer catalog lists accept `sort` (`default`, `low`, `high`, `name`),
`min_price`, `max_price` and `availability` (`all`, `available`, `unavailable`).
Filters and sorting apply before pagination. Catalog products report `in_stock`
as true, false or null when inventory is unavailable.
`GET /api/public/products/{product_id}/reviews` returns a rating average,
distribution and paginated verified reviews, without account identity fields.
It accepts `page` and `sort` (`recent`, `highest`, `lowest`).

Customer account endpoints require a customer session and derive ownership from it.

| Endpoint | Methods | Purpose |
| --- | --- | --- |
| `/api/my/orders/overview` | GET | Membership date, order counts by status, three most recent orders |
| `/api/my/account` | GET | Account preferences and saved addresses |
| `/api/my/account/preferences` | PUT | Update names and profile preferences together |
| `/api/my/account/addresses` | POST | Save a new address |
| `/api/my/account/addresses/{address_id}` | PUT, DELETE | Update or remove an owned address |
| `/api/my/account/wishlist` | GET | Read current product information for saved items |
| `/api/my/account/wishlist/{product_id}` | PUT, DELETE | Save or remove a product |
| `/api/my/account/recent` | GET, DELETE | Read or clear opted-in view history |
| `/api/my/account/recent/{product_id}` | PUT, DELETE | Record a timestamped view when enabled or remove one product from history |
| `/api/my/account/reviews` | GET | List the customer's saved verified-purchase reviews |
| `/api/my/account/reviews/{order_id}/{product_id}` | POST, PUT, DELETE | Create once, edit, or delete an owned verified-purchase review |
| `/api/my/account/notifications` | GET | List saved order events and total unread |
| `/api/my/account/notifications/read` | PUT | Mark current order notifications read |
| `/api/my/account/notifications/{event_id}/read` | PUT | Mark one owned order notification read |
| `/api/my/account/assistant` | POST | Read-only order assistance for the authenticated customer |

Migration `008_customer_account_preferences.sql` enables account preferences,
addresses, wishlists, view history, reviews and notification read states. Order
notifications also require migration 007. Viewing products is tracked only
after opt-in and stops when that preference is turned off.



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

Login JSON has exactly `email` and `password`. Extra fields are rejected. Email
identity is case-sensitive and must not have surrounding whitespace. Login
passwords have 1-128 characters / at most 512 UTF-8 bytes; this is distinct from
the stricter future account-creation password policy. Never put passwords in URLs.

AuthUser fields: `user_id: integer`, `first_name: string`, `last_name: string`,
`email: string`, `role: string`, `is_active: boolean`. Password hashes never appear.

Cookie name is `retail_session`, HttpOnly, path `/api`, SameSite=Strict, 30-minute
lifetime, and currently `Secure=false` for local development only. Sessions and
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

All list routes accept only:

| Parameter | Default | Validation |
| --- | --- | --- |
| `page` | 1 | Integer 1-1,000,000 |
| `page_size` | 20 | Integer 1-100 |
| `search` | omitted | String of at most 200 characters |

Unknown or repeated query parameters yield 422. Blank search is ignored. Search
is a case-insensitive literal substring, with SQL wildcard characters escaped.
Products search stock code/description; customers search source customer ID;
invoice lists search invoice number. There is no sort/filter API beyond this.
Lists are ordered by ascending primary key. An out-of-range page has empty items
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


## Logistics workspace

Migration `009_logistics_workspace.sql` adds the logistics application role and
operational tables. Apply it as the database owner on the intended branch. It
does not transfer existing supervisor accounts or change historical reporting
grants. Supervisor accounts retain their identities and lose staff access in the
new application. A Super Admin can explicitly assign Logistics Manager through
Team & access after migration, which invalidates the target's existing sessions.

| Endpoint | Methods | Purpose |
| --- | --- | --- |
| `/api/logistics/overview` | GET | Shipment stage counts and cash collection totals |
| `/api/logistics/orders` | GET | Incoming orders without a shipment |
| `/api/logistics/orders/{order_id}/confirm` | POST | Confirm a pending order |
| `/api/logistics/couriers` | GET, POST | List coverage and companies or register a courier company |
| `/api/logistics/zones` | POST | Register city and country coverage for a courier |
| `/api/logistics/shipments` | GET | List shipments with optional status filter and pagination |
| `/api/logistics/shipments/{order_id}` | POST, PATCH | Register a shipment or record an authorized transition |

Logistics Manager and Super Admin can use these endpoints. Courier registration
is recorded internally. The system does not call a carrier API. Successful cash
collection must be confirmed when marking a cash shipment delivered. Payment by
card remains unverified. Customers see tracking only on orders they own.


## Kosovo storefront

New checkout requests require a Kosovo municipality, locality, street, house
number, five-digit postal code and a +383 phone number. The structured address
snapshot is saved separately from the existing address fields. New delivery zones
accept only Kosovo municipalities. Courier recommendations select the first
configured provider by name among providers covering the municipality.

Migration `010_kosovo_storefront.sql` preserves GBP for earlier storefront orders
and stores EUR with new orders. The storefront currently uses the existing
numeric catalog price as its EUR list price. No exchange-rate conversion is
performed. Historical Online Retail invoices retain GBP. Logistics totals group
cash collections by currency. Existing international orders remain visible for
historical reference and cannot be registered as new shipments.
