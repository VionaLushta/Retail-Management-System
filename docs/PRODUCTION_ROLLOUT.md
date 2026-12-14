# Production rollout rehearsal

The rehearsal reconstructs the public schema and the two application roles' relevant grants from read-only Neon catalog queries. It uses PostgreSQL 18.7 on loopback and synthetic rows. Production customer data, Neon-managed extensions, service identities, backup/restore workflows and external deployment hooks are outside that rehearsal.

## Preflight and maintenance window

1. Re-read the production catalog just before rollout. Confirm the original AFTER UPDATE inventory restore trigger, stock columns, logistics workspace, absence of the new schema objects, and account-writer grants. Confirm there are no negative or NaN GBP catalog prices, cancelled orders with a remaining reservation flag, duplicate non-null customer-to-user links or unexpected roles. Run these as aggregate checks.
2. Confirm the deployment trigger and operator access. Schedule a maintenance window and stop writes before changing schema or app-role grants. Attribute changes can affect runtime privilege verification, so keep older application replicas from serving requests against a partially upgraded schema.
3. Capture and verify an approved recovery point. Confirm that all replicas can be held offline until checks pass. Record the old app revision and prepare a compatible rollback pairing before applying any SQL.

## Order tested against the current production schema

1. `004_team_management.sql`
2. `005_order_history.sql`
3. `006_finance_expenses.sql`
4. [Production inventory compatibility](../database/rollout/production_inventory_compatibility.sql)
5. `008_product_catalog_management.sql`
6. `009_customer_management.sql`
7. `010_report_order_status.sql`
8. `010_kosovo_storefront.sql`
9. `011_issue_order_invoices.sql`
10. `012_courier_assignments.sql`

Use each full file name. The existing logistics workspace and stock columns explain the omission of `009_logistics_workspace.sql` and the clean-install `007_product_inventory.sql`. The inventory compatibility script updates the existing trigger in one transaction, grants stock update to the account writer and adds the reservation invariant. It aborts on an unexpected trigger or unreconciled cancelled reservations. The plan excludes illustrated-product activation and test pricing.

## Verification and recovery

The local rehearsal processed GBP and EUR orders as the writer, generated invoices on confirmation, verified historical prices, cancelled each order twice and checked the final stock. It queried each currency as the reporting role. Before reopening traffic, check the exact live grants, startup readiness, application identity, triggers and the deployment target. Run approved smoke tests with isolated fixtures. Keep production EUR prices empty until independently approved prices and the rollout are ready.

If a migration fails, stop and record which transactions committed. Keep traffic paused. Resume from the verified catalog state only after reviewing the failure. If an application must be reverted, verify the previous version against the resulting schema and grants before serving traffic; use the approved recovery plan if they are incompatible. Preserve any orders or invoices recorded after cutover.
