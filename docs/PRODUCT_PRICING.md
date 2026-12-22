# Product pricing and promotions

The existing Super Admin Products table includes item actions, stock and sale pricing, catalog and promotion filters, database totals and selection for bulk promotions. Use **Price and promotion** to change the regular price, apply or remove a promotion, and inspect pricing history. History entries show who made the change, the saved values and the reason. Select a previous regular price to restore it and save with a new reason.

Promotion schedules use timezone-aware timestamps. The start is inclusive and the expiry is exclusive. Empty start or end dates leave that end open. A promotion must reduce the selling price without reaching zero. Percentage calculations use PostgreSQL numeric arithmetic and round to two decimal places. Public catalog, quote and checkout use the same expression. Historical invoices and existing order item snapshots retain their own prices.

The bulk endpoint applies or removes a percentage promotion, changes category, or activates, deactivates, archives and restores up to 100 selected products. The Products table can export selected records as CSV. It locks products in ascending ID order, requires current revisions and rolls back the entire batch on failure. A protected PostgreSQL trigger records product creation and changes to SKU, descriptions, pricing, stock, metadata and visibility. Application changes record the authenticated actor and reason. SQL changes without application identity record a database event. Scheduled prices and promotions record their configuration changes. Their activation and expiry are calculated at read time.

## Run and verify

Review and apply `database/migrations/013_product_pricing.sql` as migration owner on an authorized development database with the product catalog migration 008 already installed. Start the protected backend and Vite, sign in with an existing Super Admin account, and open `/app/products`. Storefront and checkout retain the regular price on databases without promotion columns. The pricing mutation endpoints require migration 013.

```powershell
psql -X -v ON_ERROR_STOP=1 -f database/migrations/013_product_pricing.sql
powershell -File tools/start_local.ps1
.\.venv\Scripts\python.exe -B -m tools.verify_product_pricing --pg-bin 'C:/Program Files/PostgreSQL/18/bin'
```

The disposable PostgreSQL harness verifies percentage and fixed discounts, schedules and expiry, stale revisions, role isolation, checkout-price parity, history, rollback and historical invoice preservation. The reviewed shared database was not migrated.

The pricing form also supports categories, up to six HTTPS image links, featured placement, stock thresholds and one scheduled regular price. Stock quantity is changed through the product Actions menu using the existing Inventory API. Category-wide promotions and selected-product bulk changes are limited to 100 products per batch.

The shared Neon preflight found that migrations 008 and 013 are absent. Apply 008 before 013 using the migration owner only after obtaining and verifying a restorable backup of the target database. The app runtime roles are not migration owners.
