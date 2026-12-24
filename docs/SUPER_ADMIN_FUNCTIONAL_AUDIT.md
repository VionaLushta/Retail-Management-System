# Super Admin functional audit

**Overall status: PARTIAL.** This report distinguishes browser actions from discovered controls. A rendered control or successful endpoint response alone does not establish that every action, input combination, persistence rule, or denial path works.

## Scope and results

The audit used authenticated Microsoft Edge against an isolated PostgreSQL main-profile database. The application used its real endpoints and protected writer role. All edited fixture data was disposable. Desktop, tablet and mobile widths were 1440, 820 and 390 pixels.

- Pages attempted: **38**. Pages rendered at their intended URL: **38**.
- Distinct search fields exercised successfully: **6**. Successful search submissions: **29**.
- Distinct filter controls exercised successfully: **1**. Successful filter choices: **4**.
- Distinct verified button-driven actions: **15**. This includes disclosure and tab actions. A workflow can use several buttons. Only the follow-up has a raw per-click event log.
- Follow-up instrumentation recorded **23** trusted button clicks across **15** named buttons and **11** form submissions. Counts apply to the follow-up only.
- Successful browser workflows: **4**. Form workflows verified: **3**.
- Viewport checks completed: **114**. Document overflow observations: **0**.

## Regression and integration

| Check | Result |
| --- | --- |
| Complete backend with PostgreSQL | PASS. The ordinary runner has two conditional skips. The disposable bootstrap lab runs separately. |
| Main PostgreSQL migration and operational integration | PASS. Includes checkout concurrency, order delivery, finance and return safeguards. |
| PR #2 PostgreSQL profile, search and card-ledger regression | PASS. |
| Existing cross-role authenticated browser regression | PASS. |
| Frontend regression | PASS. See runner output for the exact count. |
| Vite production build | PASS. |
| Separate authenticated Communication Center browser run | PASS. |

## Confirmed defects and remediation

- Logistics shipment and incoming-order search and sorting worked on the active page after pagination. They now run in PostgreSQL before pagination. Shipment collection filtering also runs on the server. Activity-log event search still operates on the displayed shipment page and is labeled accordingly.
- Logistics payment collection displayed an unavailable card outcome even for recorded payments. The shipment query now returns the status from the existing operational payment ledger.
- The mobile header overflowed on the initial Super Admin run. It now wraps shortcuts into a second row, with the search field and account actions accessible. Remaining viewport failures are listed by route below.
- The failed-delivery page pointed users to a nonexistent scheduling service. Its guidance now points to the existing shipment reschedule action.

## Route-by-route matrix

| Page | Render | Browser actions | Viewport overflow | Functional status |
| --- | --- | --- | --- | --- |
| `/admin` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/admin/messages` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/admin/notifications` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/admin/security` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/notification-settings` | PASS | 1 passed / 1 exercised | none observed | PARTIAL |
| `/change-password` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/products` | PASS | 4 passed / 4 exercised | none observed | PARTIAL |
| `/app/customers` | PASS | 4 passed / 4 exercised | none observed | PARTIAL |
| `/app/invoices` | PASS | 4 passed / 4 exercised | none observed | PARTIAL |
| `/app/inventory` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/orders` | PASS | 16 passed / 16 exercised | none observed | PARTIAL |
| `/app/reports` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/intelligence` | PASS | 8 passed / 9 exercised | none observed | PARTIAL |
| `/app/expenses` | PASS | 3 passed / 3 exercised | none observed | PARTIAL |
| `/app/users` | PASS | 4 passed / 4 exercised | none observed | PARTIAL |
| `/app/users/create` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/users/change-role` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/orders/1` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/operational-invoices` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/operational-invoices/1` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/orders` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/shipments` | PASS | 4 passed / 4 exercised | none observed | PARTIAL |
| `/logistics-manager/couriers` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/zones` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/map` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/payments` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/failed` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/returns` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/reports` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/activity` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/settings` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/messages` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/logistics-manager/notifications` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/products/1` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/products/1/preview` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/invoices/1` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |
| `/app/customers/1` | PASS | 0 passed / 0 exercised | none observed | PARTIAL |

## Browser interaction evidence

| Page | Control or workflow | Expected | Actual and endpoint | PostgreSQL persistence | Status |
| --- | --- | --- | --- | --- | --- |
| /admin | Business overview | Render the intended authorized page | actual: /admin | Read only or unverified | PASS |
| /admin/messages | Messages | Render the intended authorized page | actual: /admin/messages | Read only or unverified | PASS |
| /admin/notifications | Notifications | Render the intended authorized page | actual: /admin/notifications | Read only or unverified | PASS |
| /admin/security | Account security | Render the intended authorized page | actual: /admin/security | Read only or unverified | PASS |
| /notification-settings | Save notification preference and reload | Complete the action and show the persisted result | endpoint: /api/auth/notification-preferences | Fresh request after page reload | PASS |
| /change-password | Change password | Render the intended authorized page | actual: /change-password | Read only or unverified | PASS |
| /app/products | Search products | Render the matching authorized records and settle the request | input: Staging fixture; count: 1; endpoint: /api/products | Read only or unverified | PASS |
| /app/products | Search products | Render the matching authorized records and settle the request | input:  %_! ; count: 0; endpoint: /api/products | Read only or unverified | PASS |
| /app/products | Search products | Render the matching authorized records and settle the request | input: NoSuchRecordAudit; count: 0; endpoint: /api/products | Read only or unverified | PASS |
| /app/products | Search products | Render the matching authorized records and settle the request | input: ; count: 2; endpoint: /api/products | Read only or unverified | PASS |
| /app/customers | Search customers | Render the matching authorized records and settle the request | input: buyer; count: 0; endpoint: /api/customers | Read only or unverified | PASS |
| /app/customers | Search customers | Render the matching authorized records and settle the request | input:  %_! ; count: 0; endpoint: /api/customers | Read only or unverified | PASS |
| /app/customers | Search customers | Render the matching authorized records and settle the request | input: NoSuchRecordAudit; count: 0; endpoint: /api/customers | Read only or unverified | PASS |
| /app/customers | Search customers | Render the matching authorized records and settle the request | input: ; count: 0; endpoint: /api/customers | Read only or unverified | PASS |
| /app/invoices | Search invoices | Render the matching authorized records and settle the request | input: 10001; count: 1; endpoint: /api/invoices | Read only or unverified | PASS |
| /app/invoices | Search invoices | Render the matching authorized records and settle the request | input:  %_! ; count: 0; endpoint: /api/invoices | Read only or unverified | PASS |
| /app/invoices | Search invoices | Render the matching authorized records and settle the request | input: NoSuchRecordAudit; count: 0; endpoint: /api/invoices | Read only or unverified | PASS |
| /app/invoices | Search invoices | Render the matching authorized records and settle the request | input: ; count: 2; endpoint: /api/invoices | Read only or unverified | PASS |
| /app/inventory | Inventory | Render the intended authorized page | actual: /app/inventory | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: QA Buyer; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: QA ; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: 1; count: 13; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: QA BUYER; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: qa buyer; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input:  QA Buyer ; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: %_!; count: 0; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: ; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Search orders | Render the matching authorized records and settle the request | input: NoSuchOrderAudit; count: 0; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Order status | Apply the selected filter | input: delivered; count: 29; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Order status | Apply the selected filter | input: cancelled; count: 1; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Order status | Apply the selected filter | input: rescheduled; count: 0; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Order status | Apply the selected filter | input: ; count: 30; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | More filters | Expose the selected options | PASS | Unverified | PASS |
| /app/orders | Export CSV | Return the selected file | file: orders.csv; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/orders | Export Excel | Return the selected file | file: orders.xlsx; endpoint: /api/staff/order-lifecycle | Read only or unverified | PASS |
| /app/reports | Reports & analytics | Render the intended authorized page | actual: /app/reports | Read only or unverified | PASS |
| /app/intelligence | Sales forecasting | Activate the module and load its endpoint | detail: Default tab activated; endpoint may already have loaded | Read only or unverified | PARTIAL |
| /app/intelligence | Customer segmentation | Activate the module and load its endpoint | endpoint: /api/bi/segments; status: 200 | Read only or unverified | PASS |
| /app/intelligence | Recommendations | Activate the module and load its endpoint | endpoint: /api/bi/recommendations; status: 200 | Read only or unverified | PASS |
| /app/intelligence | Market basket | Activate the module and load its endpoint | endpoint: /api/bi/basket; status: 200 | Read only or unverified | PASS |
| /app/intelligence | Smart inventory | Activate the module and load its endpoint | endpoint: /api/bi/inventory; status: 200 | Read only or unverified | PASS |
| /app/intelligence | ABC analysis | Activate the module and load its endpoint | endpoint: /api/bi/abc; status: 200 | Read only or unverified | PASS |
| /app/intelligence | Anomaly detection | Activate the module and load its endpoint | endpoint: /api/bi/anomalies; status: 200 | Read only or unverified | PASS |
| /app/intelligence | AI Model Performance | Activate the module and load its endpoint | endpoint: /api/bi/performance; status: 200 | Read only or unverified | PASS |
| /app/intelligence | Advanced reports | Activate the module and load its endpoint | endpoint: /api/bi/reports; status: 200 | Read only or unverified | PASS |
| /app/expenses | Create expense form and reload | Complete the action and show the persisted result | endpoint: /api/finance/expenses | Restored from PostgreSQL after reload | PASS |
| /app/expenses | Edit expense form | Complete the action and show the persisted result | endpoint: /api/finance/expenses/{id} | Updated API value and reloaded list | PASS |
| /app/expenses | Cancel expense confirmation | Complete the action and show the persisted result | endpoint: /api/finance/expenses/{id} | Cancelled timestamp returned from database | PASS |
| /app/users | Search users | Render the matching authorized records and settle the request | input: staff@example.invalid; count: 1; endpoint: /api/auth/accounts | Read only or unverified | PASS |
| /app/users | Search users | Render the matching authorized records and settle the request | input:  %_! ; count: 0; endpoint: /api/auth/accounts | Read only or unverified | PASS |
| /app/users | Search users | Render the matching authorized records and settle the request | input: NoSuchRecordAudit; count: 0; endpoint: /api/auth/accounts | Read only or unverified | PASS |
| /app/users | Search users | Render the matching authorized records and settle the request | input: ; count: 7; endpoint: /api/auth/accounts | Read only or unverified | PASS |
| /app/users/create | Create a team account | Render the intended authorized page | actual: /app/users/create | Read only or unverified | PASS |
| /app/users/change-role | Change account role | Render the intended authorized page | actual: /app/users/change-role | Read only or unverified | PASS |
| /app/orders/1 | Order #1 | Render the intended authorized page | actual: /app/orders/1 | Read only or unverified | PASS |
| /operational-invoices | Operational invoices | Render the intended authorized page | actual: /operational-invoices | Read only or unverified | PASS |
| /operational-invoices/1 | Operational invoice | Render the intended authorized page | actual: /operational-invoices/1 | Read only or unverified | PASS |
| /logistics-manager | Overview | Render the intended authorized page | actual: /logistics-manager | Read only or unverified | PASS |
| /logistics-manager/orders | Incoming Orders | Render the intended authorized page | actual: /logistics-manager/orders | Read only or unverified | PASS |
| /logistics-manager/shipments | Search shipments | Render the matching authorized records and settle the request | input:   staging courier  ; count: 26; endpoint: /api/logistics/shipments | Read only or unverified | PASS |
| /logistics-manager/shipments | Search shipments | Render the matching authorized records and settle the request | input: older fixture %_; count: 1; endpoint: /api/logistics/shipments | Read only or unverified | PASS |
| /logistics-manager/shipments | Search shipments | Render the matching authorized records and settle the request | input: %_!; count: 0; endpoint: /api/logistics/shipments | Read only or unverified | PASS |
| /logistics-manager/shipments | Search shipments | Render the matching authorized records and settle the request | input: NoSuchShipmentAudit; count: 0; endpoint: /api/logistics/shipments | Read only or unverified | PASS |
| /logistics-manager/couriers | Courier Companies | Render the intended authorized page | actual: /logistics-manager/couriers | Read only or unverified | PASS |
| /logistics-manager/zones | Coverage Zones | Render the intended authorized page | actual: /logistics-manager/zones | Read only or unverified | PASS |
| /logistics-manager/map | Delivery Map | Render the intended authorized page | actual: /logistics-manager/map | Read only or unverified | PASS |
| /logistics-manager/payments | Payment Collection | Render the intended authorized page | actual: /logistics-manager/payments | Read only or unverified | PASS |
| /logistics-manager/failed | Failed Deliveries | Render the intended authorized page | actual: /logistics-manager/failed | Read only or unverified | PASS |
| /logistics-manager/returns | Returns | Render the intended authorized page | actual: /logistics-manager/returns | Read only or unverified | PASS |
| /logistics-manager/reports | Reports | Render the intended authorized page | actual: /logistics-manager/reports | Read only or unverified | PASS |
| /logistics-manager/activity | Activity Log | Render the intended authorized page | actual: /logistics-manager/activity | Read only or unverified | PASS |
| /logistics-manager/settings | Account Settings | Render the intended authorized page | actual: /logistics-manager/settings | Read only or unverified | PASS |
| /logistics-manager/messages | Messages | Render the intended authorized page | actual: /logistics-manager/messages | Read only or unverified | PASS |
| /logistics-manager/notifications | Notifications | Render the intended authorized page | actual: /logistics-manager/notifications | Read only or unverified | PASS |
| /app/products/1 | Staging fixture | Render the intended authorized page | actual: /app/products/1 | Read only or unverified | PASS |
| /app/products/1/preview | Staging fixture | Render the intended authorized page | actual: /app/products/1/preview | Read only or unverified | PASS |
| /app/invoices/1 | Invoice 10001 | Render the intended authorized page | actual: /app/invoices/1 | Read only or unverified | PASS |
| /app/customers/1 | Audit Customer | Render the intended authorized page | actual: /app/customers/1 | Read only or unverified | PASS |

## Discovered control inventory

The inventory records controls found in the rendered browser. **PARTIAL** means the control was seen but its individual behavior was not verified. Conditional dialogs, rows, account states and unavailable fixtures can expose controls beyond this inventory.

### `/admin`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Open Logistics — PARTIAL
- a — Orders — PARTIAL
- a — Orders awaiting confirmation0 — PARTIAL
- a — Orders awaiting courier0 — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Shipments currently failed0 — PARTIAL
- a — Shipments currently returned0 — PARTIAL
- a — Staging fixture — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL

### `/admin/messages`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PASS
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Archived — PARTIAL
- button — Inbox — PARTIAL
- button — New Message — PARTIAL
- button — Sent — PARTIAL
- button — Sign out — PARTIAL
- button — Starred — PARTIAL
- button — Unread — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL
- input — Search conversations — PARTIAL

### `/admin/notifications`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Mark all as read (disabled at capture) — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL
- select — ShowAll notificationsUnread — PARTIAL

### `/admin/security`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PASS
- a — Change password — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL

### `/notification-settings`

- a — Back to workspace — PARTIAL

### `/change-password`

- a — Back to sign-in — PARTIAL
- a — Request a reset link — PARTIAL
- button — Change password — PASS
- form — Current passwordNew passwordConfirm passwordUse 12–128 characters. Password changes sign out existin — PARTIAL
- input — Confirm password — PARTIAL
- input — Current password — PARTIAL
- input — New password — PARTIAL

### `/app/products`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Storefront preview — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- a — View product — PARTIAL
- button — Activate — PARTIAL
- button — Apply product filters — PARTIAL
- button — Clear product filters — PARTIAL
- button — Create product — PARTIAL
- button — Deactivate — PARTIAL
- button — Edit product — PARTIAL
- button — Manage category promotions — PARTIAL
- button — Manage stock — PARTIAL
- button — Next page (disabled at capture) — PARTIAL
- button — Previous page (disabled at capture) — PARTIAL
- button — Price and promotion — PARTIAL
- button — Product — PARTIAL
- button — Regular price — PARTIAL
- button — Search — PARTIAL
- button — Sign out — PARTIAL
- button — Stock code — PARTIAL
- button — Use dark mode — PARTIAL
- form — CategoryMinimum selling priceMaximum selling priceApply product filtersClear product filtersManage c — PARTIAL
- form — Search — PARTIAL
- input — Category — PARTIAL
- input — Maximum selling price — PARTIAL
- input — Minimum selling price — PARTIAL
- input — Search business records — PARTIAL
- input — Search products — PASS
- input — Select BI-QA — PARTIAL
- input — Select SYNTHETIC-INVOICE — PARTIAL
- select — Catalog status — PARTIAL
- summary — Actions for BI-QA — PARTIAL
- summary — Actions for SYNTHETIC-INVOICE — PARTIAL

### `/app/customers`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Apply filter — PARTIAL
- button — Create customer — PARTIAL
- button — Search — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Apply filter — PARTIAL
- form — Search — PARTIAL
- input — Customer country — PARTIAL
- input — Search business records — PARTIAL
- input — Search customers — PASS

### `/app/invoices`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Operational invoices — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- a — View record Invoice 10001, ID 1 — PARTIAL
- a — View record Invoice CODEX-E2E-CATALOG-INVOICE-001, ID 2 — PARTIAL
- button — Apply filter — PARTIAL
- button — Invoice — PARTIAL
- button — Invoice date — PARTIAL
- button — Next page (disabled at capture) — PARTIAL
- button — Previous page (disabled at capture) — PARTIAL
- button — Search — PARTIAL
- button — Sign out — PARTIAL
- button — Total — PARTIAL
- button — Use dark mode — PARTIAL
- form — Apply filter — PARTIAL
- form — Search — PARTIAL
- input — Invoice year — PARTIAL
- input — Search business records — PARTIAL
- input — Search invoices — PASS

### `/app/inventory`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PASS
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Manage stock — PARTIAL
- button — Next page (disabled at capture) — PARTIAL
- button — Previous page (disabled at capture) — PARTIAL
- button — Search — PARTIAL
- button — Sign out — PARTIAL
- button — Stock history — PARTIAL
- button — Use dark mode — PARTIAL
- form — Search — PARTIAL
- input — Low stock only — PARTIAL
- input — Search business records — PARTIAL
- input — Search inventory — PARTIAL
- select — Sort all inventory — PARTIAL

### `/app/orders`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Apply filters — PARTIAL
- button — Export CSV — PASS
- button — Export Excel — PASS
- button — Reset filters — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Search ordersOrder statusAll OrdersPending OrdersConfirmed OrdersProcessing OrdersReady for Dispatch — PARTIAL
- input — Customer account ID — PARTIAL
- input — From (UTC) — PARTIAL
- input — Search business records — PARTIAL
- input — Search orders — PASS
- input — To (UTC) — PARTIAL
- select — CourierAll couriers — PARTIAL
- select — Order status — PASS
- select — Sort ordersNewest firstOldest firstOrder status — PARTIAL
- summary — Export orders — PARTIAL
- summary — More filters — PASS

### `/app/reports`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PASS
- a — Staging fixture — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Apply dates — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — FromThroughGroup byDayMonthYearOrder currencyGBPEURApply dates — PARTIAL
- input — From — PARTIAL
- input — Search business records — PARTIAL
- input — Through — PARTIAL
- select — Group byDayMonthYear — PARTIAL
- select — Order currencyGBPEUR — PARTIAL

### `/app/intelligence`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — ABC analysis — PASS
- button — AI Model Performance — PASS
- button — Advanced reports — PASS
- button — Anomaly detection — PASS
- button — Apply filters — PARTIAL
- button — Customer segmentation — PASS
- button — Market basket — PASS
- button — Recommendations — PASS
- button — Sales forecasting — PARTIAL
- button — Sign out — PARTIAL
- button — Smart inventory — PASS
- button — Use dark mode — PARTIAL
- form — Data source Historical invoicesLive Retail Studio ordersFrom Through Forecast horizon 7 days30 days9 — PARTIAL
- input — From — PARTIAL
- input — Search business records — PARTIAL
- input — Through — PARTIAL
- select — Data source Historical invoicesLive Retail Studio orders — PARTIAL
- select — Forecast horizon 7 days30 days90 days — PARTIAL

### `/app/expenses`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Add expense — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL
- select — Expense statusActiveCancelledAll expenses — PARTIAL

### `/app/users`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Change account role — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Account — PARTIAL
- button — Deactivate — PARTIAL
- button — Edit — PARTIAL
- button — Email — PARTIAL
- button — Find account — PARTIAL
- button — Member — PARTIAL
- button — Next page (disabled at capture) — PARTIAL
- button — Previous page (disabled at capture) — PARTIAL
- button — Role — PARTIAL
- button — Search — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Account emailFind account — PARTIAL
- form — Search — PARTIAL
- input — Account email — PARTIAL
- input — Search business records — PARTIAL
- input — Search users — PASS
- select — Filter account status — PARTIAL
- select — Filter team role — PARTIAL

### `/app/users/create`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to Team & access — PARTIAL
- a — Back to sign-in — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Create a team account — PASS
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — First nameLast nameEmail addressRoleCustomerRead-Only AdminLogistics ManagerCourierSuper AdminPasswo — PARTIAL
- input — Confirm password — PARTIAL
- input — Email address — PARTIAL
- input — First name — PARTIAL
- input — Last name — PARTIAL
- input — Password — PARTIAL
- input — Search business records — PARTIAL
- select — RoleCustomerRead-Only AdminLogistics ManagerCourierSuper Admin — PARTIAL

### `/app/users/change-role`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to Team Accounts — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Save role — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Account emailNew roleSelect a roleCustomerRead-Only AdminLogistics ManagerCourierSuper AdminSave rol — PARTIAL
- input — Account email — PARTIAL
- input — Search business records — PARTIAL
- select — New roleSelect a roleCustomerRead-Only AdminLogistics ManagerCourierSuper Admin — PARTIAL

### `/app/orders/1`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to orders — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Operational invoice — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View delivery location in Google Maps — PARTIAL
- a — View notification history — PARTIAL
- button — Record return — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Record received returnProduct Staging fixtureUnits Return to available stockRecord return — PARTIAL
- input — Return to available stock — PARTIAL
- input — Search business records — PARTIAL
- input — Units — PARTIAL
- select — Product Staging fixture — PARTIAL

### `/operational-invoices`

- a — Back to workspace — PARTIAL

### `/operational-invoices/1`

- a — Back to workspace — PARTIAL

### `/logistics-manager`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PASS
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/orders`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PASS
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/shipments`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/couriers`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PASS
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/zones`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PASS
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/map`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PASS
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/payments`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PASS
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/failed`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PASS
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/returns`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PASS
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/reports`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PASS
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/activity`

- a — Account Settings — PARTIAL
- a — Activity Log — PASS
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Refresh (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/settings`

- a — Account Settings — PASS
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Change password — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Manage notification preferences — PARTIAL
- a — Messages — PARTIAL
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/messages`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PASS
- a — Notifications — PARTIAL
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Archived — PARTIAL
- button — Inbox — PARTIAL
- button — New Message — PARTIAL
- button — Sent — PARTIAL
- button — Starred — PARTIAL
- button — Unread — PARTIAL
- input — Search conversations — PARTIAL
- input — Search logistics pages — PARTIAL

### `/logistics-manager/notifications`

- a — Account Settings — PARTIAL
- a — Activity Log — PARTIAL
- a — All Shipments — PARTIAL
- a — Courier Companies — PARTIAL
- a — Coverage Zones — PARTIAL
- a — Delivery Map — PARTIAL
- a — Failed Deliveries — PARTIAL
- a — Incoming Orders — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Notifications — PASS
- a — Overview — PARTIAL
- a — Payment Collection — PARTIAL
- a — Reports — PARTIAL
- a — Returns — PARTIAL
- a — View notification history — PARTIAL
- button — Account menu — PARTIAL
- button — Mark all as read (disabled at capture) — PARTIAL
- input — Search logistics pages — PARTIAL
- select — ShowAll notificationsUnread — PARTIAL

### `/app/products/1`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to products — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Manage stock — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Deactivate product — PARTIAL
- button — Edit product — PARTIAL
- button — Pricing and audit history — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL

### `/app/products/1/preview`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to Products — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Save EUR price — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- form — Native EUR priceSave EUR price — PARTIAL
- input — Native EUR price — PARTIAL
- input — Search business records — PARTIAL

### `/app/invoices/1`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to invoices — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL

### `/app/customers/1`

- a — AI & Business Intelligence — PARTIAL
- a — Account security — PARTIAL
- a — Back to customers — PARTIAL
- a — Communication Center — PARTIAL
- a — Create account — PARTIAL
- a — Customers — PARTIAL
- a — Expenses — PARTIAL
- a — Inventory — PARTIAL
- a — Invoices — PARTIAL
- a — Logistics — PARTIAL
- a — Messages — PARTIAL
- a — Notification preferences — PARTIAL
- a — Orders — PARTIAL
- a — Overview — PARTIAL
- a — Products — PARTIAL
- a — Reports & analytics — PARTIAL
- a — Team & access — PARTIAL
- a — View notification history — PARTIAL
- button — Edit customer — PARTIAL
- button — Sign out — PARTIAL
- button — Use dark mode — PARTIAL
- input — Search business records — PARTIAL

## Remaining limitations

- The interaction coverage is incomplete. Unverified items include all individual edit and delete dialogs, complete user and role changes, every search-field permutation, inventory edits, every advanced BI/chart interaction, print, and dedicated historical courier reporting. These cannot be called PASS from route navigation.
- Records that require specific data cannot be inferred from an empty result, and external map/provider behavior and device testing are outside this run.
- Browser network events are preserved in the JSON. Anonymous session probes may return 401 by design. A response code alone does not prove authorization for every negative case.

## Screenshots and machine-readable evidence

- [Browser evidence JSON](../local-artifacts/functional-audit/super-admin-browser-audit.json)
- [Focused follow-up evidence JSON](../local-artifacts/functional-audit/super-admin-browser-followup.json)
- [Overview](../local-artifacts/functional-audit/super-admin--admin.png)
- [Orders](../local-artifacts/functional-audit/super-admin--app-orders.png)
- [AI and Business Intelligence](../local-artifacts/functional-audit/super-admin--app-intelligence.png)
- [Shipments](../local-artifacts/functional-audit/super-admin--logistics-manager-shipments.png)

## Continuation audit and coverage accounting

The continuation retains the earlier 38-page browser evidence and adds a targeted inventory and operational-invoice batch. The [machine-readable coverage report](SUPER_ADMIN_FUNCTIONAL_COVERAGE.json) assigns an ID to each observed control and separates workflow evidence from control-level coverage. A test action matching no unique control remains in the workflow log and earns no element-level credit. A successful single input case is PARTIAL when the rest of that control's applicable cases are unverified.

A stock-history pagination defect was confirmed in the wired component: Inventory supplied `onChange` while Pagination calls `onPage`. The fix uses the existing callback contract. The targeted regression creates enough adjustment records to require a second page, then checks both the page-two response and the visible page indicator.

The continuation does not establish exhaustive coverage. Conditional dialogs and branches may expose elements beyond the recorded inventory. Untested controls require additional browser evidence and are not reclassified as external blockers. Dashboard and chart values still lack comprehensive independent PostgreSQL comparisons. DOM interactions and successful downloads do not certify physical printer output.


The initial continuation browser run found a second inventory-history defect. The client correctly sent `?page=1`, but the API query validator rejected pagination on that route with HTTP 422. The route now permits `page` and `page_size`; duplicate or unknown keys are still rejected. The targeted backend regression passed. An independent database query also confirmed that the browser stock adjustment increased the fixture by three exactly once. The invoice PDF was checked for both its PDF signature and expected invoice number.

The final focused retest passed Stock History page two, Close history, stock adjustment validation and save, and the operational invoice PDF check. Replaying the adjustment returned the existing result. The anonymous request was denied. Disposable PostgreSQL independently confirmed exactly one adjustment of three units. [Focused browser evidence](../local-artifacts/functional-audit/super-admin-browser-batch.json).

| Continuation coverage | Count |
| --- | --- |
| Discovered elements | 873 |
| Individually matched to browser evidence | 24 |
| PASS | 2 |
| FAIL | 2 |
| PARTIAL | 20 |
| UNTESTED | 849 |
| BLOCKED | 0 |
| Strict verified functional coverage | 0.23% |

PASS here requires complete evidence for the individual control. This is a conservative control-level metric, separate from the browser scenario and regression-suite pass rates. Existing failed outcomes in the combined inventory remain open unless a retest can be matched to the same control. Per-page counts and workflow evidence are in the JSON report.

The continuation's complete backend run reported 432 passes and two conditional skips before the API whitelist correction. The new query validation regression and the affected disposable PostgreSQL/browser workflow then passed. All 56 frontend tests and the production build passed. The prior main and PR #2 integration evidence, 66-check cross-role browser suite and authenticated Communication Center run are retained.

## Automated Playwright framework

Run from the release worktree with the same Python and frontend dependencies as the existing regression harness.

```powershell
.\.venv\Scripts\python.exe -B -m tools.run_super_admin_framework --postgres-bin 'C:/Program Files/PostgreSQL/18/bin' --edge 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --full-suite
node --test frontend/tools/super-admin-discovery.test.mjs
```

The runner initializes a new PostgreSQL cluster and runs one browser worker per cluster. Business mutations, downloads, login and database assertions use disposable identities and records. The optional `--routes` value selects explicit route retests. The runner preserves the legacy inventory, follows safe same-origin workspace links from known Super Admin entry points, and expands supported disclosures and known create dialogs. It records selector context, role, accessible label, option values, disabled state, legacy identifiers and repeat instances. Conditional states require explicit setup and a registered safe scenario.

Reports are [HTML](SUPER_ADMIN_FUNCTIONAL_COVERAGE.html) and [JSON](SUPER_ADMIN_FUNCTIONAL_COVERAGE.json). The JSON includes both the legacy inventory and the normalized functional inventory. A structurally discovered control remains UNTESTED until a scenario can be matched to its identity. Workflow failures named after page headings do not assign a failure to a same-named sidebar link. Both Stock History defects are linked to the passing page-two browser evidence and backend query validation.

The framework is incomplete. It does not synthesize safe mutations from arbitrary controls or invent assertions for unregistered business operations. A full run performs discovery and the registered scenarios across the workspace. Missing permutations, unregistered CRUD and state transitions, deeper chart assertions, and physical print remain open in the reports.

### Regression rerun

The complete backend suite after the inventory API correction ran 435 tests, with 433 passing and two conditional skips. The one-off synthetic invoice case and nine bootstrap lab cases also passed separately. All 56 frontend tests and the production build passed, along with both discovery helper tests. The isolated Communication Center browser regression passed. The first framework startup timed out before any page was inventoried while other browser suites were running. The runner now uses a separate navigation timeout for cold startup.

The full framework browser run discovered controls on 38 pages and retained every one of the 873 original control identifiers. Its normalized inventory initially contained 1,127 unique controls, with 11 passed, 15 partial and 1,101 untested. The HTML and JSON reports are the current source for per-page counts. The separate cross-role browser rerun passed 66 checks across six authenticated workspaces and independently confirmed persisted order transition actors, previous statuses, rescheduling reason and a profile edit in PostgreSQL.

The additional Products browser case reproduced a 503 from the restricted writer. The returning projection previously referenced the entire product row, requiring PostgreSQL column privileges outside the writer's grant. The correction names the columns explicitly and preserves the existing pricing expressions. The staging browser subsequently observed HTTP 201, a successful product detail request and HTTP 409 on a duplicate SKU. The focused product backend regression suite passed all four tests, including lifecycle, stale revision and authorization checks.

After the product writer correction, the complete suite on PostgreSQL 18 again ran 435 tests with 433 passes and two conditional skips. Both opt-in areas were exercised separately in the disposable lab (one synthetic invoice test and nine bootstrap tests). The final frontend rerun passed all 56 tests and produced a production build.

The targeted Orders and Products browser rerun passed its registered scenarios. It parsed the downloaded Excel workbook and verified its header and at least one data row. The Products case also verified that the duplicate error appeared in the dialog, the record survived a reload and a separate PostgreSQL query found exactly one inactive product at GBP 9.50. The refreshed inventory contains 1,144 unique controls, of which 11 passed at the individual-control level, 16 are partial and 1,117 are untested. Strict functional coverage is 0.96%. That denominator grew as additional controls were discovered. The scenario results are retained independently of individual-control coverage.

## Functional execution checkpoint

The authenticated dashboard retest checked six global-search cases through the real products, customers, invoices and staff order endpoints. PostgreSQL independently supplied the fixture identifiers. Escape, clearing, and opening the matching order all worked. Four fulfillment card values matched independent SQL and the overview response. Their destination behaviors remain partial. Keyboard activation of the skip link and the two compact-sidebar states passed. Returning to Overview from Products loaded the fulfillment endpoint and activated the current navigation link.

The product lifecycle retest passed create validation, cancellation, duplicate detection, editing, reactivation and deactivation. Status remained correct after reload. The inventory retest verified a single persisted +3 adjustment, Stock History pagination and closing the history panel. The independent PostgreSQL check also confirmed one inactive product at GBP 9.50. Existing Orders CSV and Excel assertions were rerun successfully while preserving their existing coverage classification.

The next six-route run added a successful combined category and selling-price filter on the seeded inventory record, verified the filter reset, and exercised every available team role plus the three account-status options. Customer creation passed invalid-name rejection, cancellation, valid submission, duplicate source-ID rejection, and the empty purchase-history view. A separate PostgreSQL query confirmed exactly one unlinked customer record. Combined account role/status filters and customer edits remain open. The complete backend rerun on PostgreSQL 18 reported 433 passes and two conditional skips out of 435 tests. The separate synthetic invoice and bootstrap runs passed all 10 cases.

The latest report has 1,145 unique controls, 17 PASS, 23 PARTIAL, 1,105 UNTESTED, zero FAIL and zero BLOCKED. The strict coverage is 1.48%. The growth in partial coverage reflects new evidence for previously untested controls. The 873 original identifiers remain in the JSON report.

Resume with Batch 1 control SA-F-9682bafe3d72b684249a, Open Logistics on /admin. Assert that activating the dashboard link loads /logistics-manager, receives the logistics overview response, and displays the shipment and intake summary backed by that response. Then finish the four fulfillment card destinations and remaining dashboard controls. The next outstanding Batch 2 control is SA-F-797dfed9c07302d097da, Low stock only on /app/inventory. Verify its on and off requests, compare totals and rendered rows with an independent PostgreSQL query, and combine it with stock sorting. Batch 3 still needs customer edit, user account changes, and combined role/status and authorization cases. Batches 4 through 9 have no new comprehensive verification in this checkpoint.

## Product Movement and migration 022 regression

Product Movement & Tracking is **functionally verified for the tested scenarios**. The existing authenticated lifecycle scenario covers the order, customer, SKU and courier links, warehouse reservation, pickup, failed delivery, rescheduling, successful delivery and confirmed warehouse return. The Super Admin framework separately executes the movement search, filters, reset, page-two navigation, exports and product ledger reload. Those workflow results do not imply full control-level coverage.

The full Super Admin framework run audited 60 routes. The generated reports record 1,176 unique controls, with 20 PASS, 23 PARTIAL, 1,133 UNTESTED and zero FAIL or BLOCKED. Strict coverage is 1.70%. The original 873 identifiers are retained. Newly exercised controls include the Inventory low-stock toggle and sort options, plus the Finance GBP/EUR selector. Sort order across several products remains partial.

Both migration profiles applied 022 in disposable PostgreSQL. The generated manifests use normalized LF checksums. Independent SQL reconciled stock, dated order counts, shipment status counts, and native-currency Finance and live BI totals in both profiles. Finance includes cancellations in recorded totals, and live BI excludes them from order value. The backend regression reported 433 passes and two conditional skips, and the separate opt-in labs passed ten checks. The frontend suite passed 59 tests and the production build succeeded.

The final PR #2 browser regression passed 70 checks across six authenticated workspaces. The standalone frontend browser suite and the PostgreSQL-backed Communication Center browser suite also passed. Next audit priority is the remaining movement filter combinations and multi-product inventory sort order.

## Follow-up execution — 2026-12-21

The latest run supersedes the earlier coverage totals above. The existing Playwright framework ran against a fresh disposable PostgreSQL cluster with migrations 001–022 and an authenticated Super Admin session. It visited 57 routes, recorded 425 API responses and 295 browser action events, and verified the registered route workflows. No active database was used.

Coverage in the generated JSON and HTML is now:

- 1,188 unique functional controls discovered: 49 PASS, 0 FAIL, 0 PARTIAL, 1,139 UNTESTED and 0 BLOCKED (4.12% verified).
- 1,527 legacy inventory entries: 54 PASS, 0 FAIL, 0 PARTIAL, 1,473 UNTESTED and 0 BLOCKED.
- All 23 controls that were PARTIAL in the prior JSON report now have passing evidence, including the four fulfillment queue cards, product filter application/reset, order CSV/XLSX exports, expanded filters, inventory adjustment validation/persistence, search/filter/forecast/recommendation controls.
- The original 873 control IDs remain in the report. New dynamic controls are also included.

The latest backend run passed 436 tests with two conditional skips. Migration and integration checks covered multi-product quantity reservation and exact-once cancellation restore, concurrent stock reservation, courier reassignment, payment/refund ledger reconciliation, partial return with restock only after warehouse receipt, inventory movement totals, and Finance/Live BI values against independent SQL. The frontend suite passed 59/59 tests, and the production build succeeded. Its output still includes a Vite warning that `OperationalOrders.jsx` is both dynamically and statically imported.

One response defect was fixed: an order detail containing a newer `regular_eur` product snapshot field returned HTTP 500 because the checkout item model rejected the extra field. The response model now ignores catalog-only snapshot fields and accepts absent historical SKU snapshots without fabricating a value. A regression test and updated OpenAPI snapshot cover that contract; authenticated order 4 then returned 200. The Windows launcher test cleanup was also corrected so it terminates and reaps only its own test process.

The machine-readable report records the current accounting meanings without changing them: Finance's recorded order count/value includes cancelled orders and reports cancellations separately; operational invoice paid/refunded/net-collected/outstanding values come from payment events; Live BI order values exclude cancelled orders and report cancellation separately; currencies stay native and separate; historical GBP BI remains separate from live operational data. It does not claim realized revenue/profit for Finance.

The order lifecycle integration evidence explicitly documents that per-item partial delivery is not supported. The API rejects that state rather than fabricating it. Partial returns are supported and verified at order-line quantity, with stock restored only when warehouse receipt is confirmed. Multiple simultaneous couriers can be assigned/reassigned; this does not imply multiple couriers handling one shipment.

**The audit is still incomplete.** The requested 1,133 remaining controls were not all executed; the latest discovery inventory has 1,139 unique controls UNTESTED because additional conditional controls were recorded. The exact continuation checkpoint is `SA-F-fc7c1d99a6d3e9c89780` — `/app/orders`, “Skip to content” — followed by the remaining controls in `SUPER_ADMIN_FUNCTIONAL_COVERAGE.json`. Routes being visited or controls being visible do not count as functional verification.


## Business-critical workflow follow-up — 2026-12-21

The existing multi-role Playwright scenario was extended to submit an order through the actual customer checkout form in the disposable PostgreSQL lab. Edge confirmed the receipt and reopened the order detail; an independent SQL assertion confirmed a persisted GBP order, one item and an inventory reservation. The later return check now compares stock against the post-checkout baseline rather than a fixed fixture quantity.

The focused isolated run passed 73 route/control checks across six authenticated workspaces, with zero uncaught browser errors. Its shared order scenario verified status synchronization across Super Admin, Customer and Courier views, persistence after refresh/re-login, role denials, duplicate payment handling, return receipt, and inventory movement consistency. This is workflow evidence and does not mark the remaining controls passed. Detailed results, limitations and code recommendations are in `BUSINESS_WORKFLOW_READINESS.md`.

Latest evidence: `local-artifacts/functional-audit/browser-evidence.json`; screenshots: `customer-checkout-live-isolated.png`, `lifecycle-super-admin.png`, `lifecycle-courier.png` and `lifecycle-customer.png` in that ignored artifact directory. Active database and remote repositories were not used.
