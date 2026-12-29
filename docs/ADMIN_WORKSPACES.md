# Retail Studio administrative workspaces

## Inspection and gaps

The PostgreSQL schema already provides products, customers, historical invoices
and invoice items, users, and customer sales payments and payment documents.
The original role check accepts `super_admin`, `supervisor`, `payment_admin`
and `customer`. FastAPI rechecks account status, role and session version on
protected requests and opens a restricted, read-only database transaction.
Existing account operations use a separate, explicitly enabled writer.
The React customer storefront and its routes remain in place.

| Workspace | Implemented in this change | Remaining work |
| --- | --- | --- |
| Super Admin, `/admin` | Exclusive route, existing records UI, database-calculated historical sales | Product and customer mutations; images and exports; user management, role changes and account activity; audit UI and system settings |
| Read-Only Admin, `/readonly-admin` | Exclusive route for the existing `supervisor` role, existing search/pagination and records UI, shared sales reporting | Purchase history, purchasing patterns and product performance detail; database-backed invoice filters and authorized exports |
| Expense Manager, `/expense-manager` | Exclusive route for the existing, visibly marked synthetic demo; staged expense schema | Real `expense_manager` role, persistent API and workflow UI, scoped writers, private documents, budgets and finance reports |

## Permission matrix for the remaining implementation

| Capability | Super Admin | Supervisor | Expense Manager |
| --- | --- | --- | --- |
| Historical records and sales reporting | Read | Read | Limited finance aggregates only, pending implementation |
| Catalog and customer writes | Scoped | Denied | Denied |
| Invoice history changes | Denied | Denied | Denied |
| User provisioning, role and status changes | Scoped, audited, protect last active administrator | Denied | Denied |
| Expenses | Read, approve/reject using a dedicated operation | Aggregate read | Create and edit eligible records, submit |
| Expense payments | Scoped recording on approved records | Denied | Scoped recording on approved records |
| Budgets, categories, suppliers and documents | Scoped | Summary read | Scoped |
| Audit | Authorized read | Denied | Own permitted expense history |

Existing customer and payment-admin capabilities remain in force. All
new mutations require server-side role checks, matching Origin and a dedicated
database operation. Protect against concurrent approvals with conditional
state changes in one transaction. The reviewer and creator must differ.
Insert approval history and an audit event in the transaction that changes
the expense. Keep audit records append-only for runtime identities.

## API contract

`GET /api/reports/sales?start=YYYY-MM-DD&end=YYYY-MM-DD` accepts optional
inclusive dates. It requires the existing `reports:read` permission and
denies customer and payment-admin sessions. Reversed ranges return HTTP 422.
It returns global catalog/customer counts and range-filtered sales, invoices,
cancellations, monthly and country totals, up to ten top products and up to
ten recent invoices. Amounts are decimal strings. The reporting policy treats
positive non-cancellation lines as gross sales and cancellation or negative
lines as deductions. Zero-price lines do not contribute to monetary totals.
Historical net sales measure sales less deductions. Cash flow, operating
expenses and profit each require separate evidence.

Future expense endpoints should keep read, edit, submit, review and payment
operations distinct. Return 403 for an unauthorized session and 409 for a
conflicting state transition. Return 422 for invalid money and budget periods.
Use paginated reads and authorize exports and document downloads server-side.

## Database and deployment sequence

1. Review the current API and migration in a disposable PostgreSQL instance.
   The expense migration adds a private schema, indexed tables, foreign keys,
   money constraints and approval/payment consistency checks. Customer
   sales payments and original retail records are separate.
2. Implement and test the staged expense API and UI before enabling runtime
   grants. Use a dedicated expense writer and scoped database operations for
   approval and audit. Add the new account role to the users constraint,
   authentication and provisioning together. Coordinate the role-change grant
   with the existing exact-column privilege checks before granting `UPDATE(role)`.
3. Test the integrated release in a separate Neon branch, including failed
   grants, cross-role requests, concurrency, exports, attachments, mobile
   layouts and existing customer and payment workspaces.
4. After explicit production approval, apply reviewed migrations through the
   migration operator and deploy the matching backend and frontend. Roll the
   expense application back by disabling its access first. The included SQL
   rollback is for empty schemas and refuses to drop expense data.

The historical reporting API uses the current read-only schema and does not
require the expense migration. The existing launcher is local-only. A shared
deployment still requires a reviewed production session, transport and
hosting configuration.
