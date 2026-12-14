# Order invoices and courier access

The first pending-to-confirmed transition issues one invoice in the same database transaction as confirmation. Admin and Logistics Manager use the same issuance trigger. The invoice snapshots line prices, quantities, currency and authorized billing data. Existing invoices are preserved.

- Authorized administrative roles can use Invoices to open, download and print. Payment Admin does not receive the billing identity.
- Customers can open their invoices from My Invoices or Order History. The API verifies ownership for each request.
- Super Admin links an active Courier account to its company. Logistics Manager assigns or reassigns shipments to an active Courier from that company. The former assignee loses access immediately. Deactivation or role changes clear assignments.
- Courier can open, download or print the invoice and see the delivery address and applicable cash due for current assignments. Logistics Manager records collection. An order confirmation does not imply payment. The document is non-fiscal.

## Configuration and rollout

Use the configured read-only and account-writer profiles. Keep database credentials, test endpoint identifiers and SMTP credentials outside version control. Provision roles and apply reviewed migrations through a database owner. Application startup never applies migrations. Use a disposable fixture account for recovery testing.

Review migration files by their full names. Logistics tables come from `009_logistics_workspace.sql`, invoice snapshots from `011_issue_order_invoices.sql`, and individual Courier assignment from `012_courier_assignments.sql`. Verify these and the earlier account, checkout and stock prerequisites in an isolated environment before enabling the integrated backend.

`010_kosovo_storefront.sql` adds the optional order currency and structured address fields. Existing orders default to GBP. Products start without an EUR price. A database owner sets independently approved prices in the EUR price column. Checkout blocks EUR purchases for products without a price and uses the separately priced EUR quote. Reporting filters orders by currency and lists customer-history totals separately. Expenses stay in GBP and logistics groups cash collection by currency.

The EUR migration grants order currency SELECT to the reporting role and limited currency, address and EUR price reads to the writer. The writer can insert order currency and address data. The writer cannot modify EUR catalog prices.

## Production rollout

Read-only inventory found the logistics workspace and stock quantity on production. It lacked the invoice-order link and snapshot, individual courier assignment, expenses table and EUR checkout columns. Before publishing, rehearse on an isolated clone of the production schema. Compare actual grants, migration prerequisites and trigger definitions by full file name. Apply the missing additive migrations in dependency order under separate approval. Verify that pending-to-confirmed issuance, checkout, permissions and status transitions work both before and after deploying the matching API and frontend. Keep EUR catalog prices unset until the GBP smoke tests and EUR staging tests pass. If application deployment fails, redeploy the previous version and keep the additive schema until compatibility and data retention have been reviewed.

Exercise the same invoice through Admin, Customer and Courier in Edge. Verify the PDF and print path, price snapshots, denied access across customers, payment-role redaction, reassignment and inactive Courier handling. Verify GBP and EUR independently before enabling mixed-currency checkout.
