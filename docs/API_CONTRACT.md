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
| `/api/products` | GET | 200 Page<Product> | Product listing |
| `/api/products/{product_id}` | GET | 200 Product | One product |
| `/api/customers` | GET | 200 Page<Customer> | Customer listing |
| `/api/customers/{customer_id}` | GET | 200 Customer | One customer |
| `/api/invoices` | GET | 200 Page<Invoice> | All-invoice listing for staff |
| `/api/invoices/{invoice_id}` | GET | 200 InvoiceDetail | Header, linked customer, full line occurrences |
| `/api/my/invoices` | GET | 200 Page<Invoice> | Customer's linked invoices only |

There are no registration, refresh, password-reset, user-management, payment,
product-write or invoice-write endpoints.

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

| Role | Products | Customers | All invoices/detail | My invoices |
| --- | --- | --- | --- | --- |
| `super_admin` | Yes | Yes | Yes | No |
| `supervisor` | Yes | Yes | Yes | No |
| `payment_admin` | Yes | No | Yes | No |
| `customer` | No | No | No | Own linked invoices only |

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
