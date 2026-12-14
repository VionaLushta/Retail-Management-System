# Order invoices and courier access

The first pending-to-confirmed transition issues one invoice in the same database transaction as confirmation. Admin and Logistics Manager use the same issuance trigger. The invoice snapshots line prices, quantities, currency and authorized billing data. Existing invoices are preserved.

- Authorized administrative roles can use Invoices to open, download and print. Payment Admin does not receive the billing identity.
- Customers can open their invoices from My Invoices or Order History. The API verifies ownership for each request.
- Super Admin links an active Courier account to its company. Logistics Manager assigns or reassigns shipments to an active Courier from that company. The former assignee loses access immediately. Deactivation or role changes clear assignments.
- Courier can open, download or print the invoice and see the delivery address and applicable cash due for current assignments. Logistics Manager records collection. An order confirmation does not imply payment. The document is non-fiscal.

## Configuration and rollout

Use the configured read-only and account-writer profiles. Keep database credentials, test endpoint identifiers and SMTP credentials outside version control. Provision roles and apply reviewed migrations through a database owner. Application startup never applies migrations. Use a disposable fixture account for recovery testing.

Review migration files by their full names. Logistics tables come from `009_logistics_workspace.sql`, invoice snapshots from `011_issue_order_invoices.sql`, and individual Courier assignment from `012_courier_assignments.sql`. Verify these and the earlier account, checkout and stock prerequisites in an isolated environment before enabling the integrated backend.

`010_kosovo_storefront.sql` adds the optional order currency and structured address fields. Existing orders default to GBP. The integrated checkout still omits currency on INSERT. The Kosovo feature branch contains an implementation to review alongside pricing and stock preservation. Hold EUR activation until the financial and customer-history monetary aggregates are separated by currency. A reporting read role will need SELECT on the currency column if the reports query it; the migration's current writer grant is limited to SELECT and INSERT on the two new columns. Check grants explicitly before rollout.

Exercise the same invoice through Admin, Customer and Courier in Edge. Verify the PDF and print path, price snapshots, denied access across customers, payment-role redaction, reassignment and inactive Courier handling. Verify GBP and EUR independently before enabling mixed-currency checkout.
