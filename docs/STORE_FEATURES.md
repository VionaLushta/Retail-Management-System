# Storefront preferences and staff tools

The storefront announcement bar offers SQ and EN for the main shopping screens. Translation coverage is partial. Account management, some checkout messages and the staff workspace still use English. The moon button switches the theme. Preferences are stored in the browser and may be cleared when a guest session ends.

## Super Admin

In the local development workspace, open Overview and expand Sales exports, coupons and admin activity. Select EUR or GBP. The Excel and PDF buttons download delivered order totals including delivery in the selected currency by order month for six calendar months, plus a separate all-time figure. The report refreshes from the database on download. It measures delivered orders regardless of whether payment collection has been confirmed.

Use the same panel to create a code with 3–20 letters or digits and a discount from 1% to 90%. Saving an existing code replaces its percentage and activates it. Disable a code to stop new uses. There are no default active coupons. Codes are reusable and apply to all products after catalog promotions. Delivery fees are excluded.

The activity list shows the 30 most recent recorded successful Super Admin changes for staff, inventory and team account routes in the protected Neon profile. It records UTC time, actor ID, method and route template. Logging is best effort and does not store submitted data.

## Customer

A customer can rate a product from one to five stars after delivery. A new vote replaces their previous rating. Guests can see the average and count.

Apply one coupon before submitting checkout. The server checks the catalog price and active discount again, rounds each discounted unit to the nearest penny (half up, minimum one penny), then multiplies by quantity. The order stores the code, percentage and final unit prices. Replaying a successful checkout with the same request ID and payload reuses its original receipt.

## Local storage

The single-machine installation uses local-artifacts/store.sqlite3 for ratings, coupons and activity. This file is excluded from Git. Protect and back it up separately. Do not share the same local installation across unrelated Neon databases. Other hosts do not share these records. Orders and invoice lines remain in PostgreSQL. The SQLite features are for local development only. Production deployments use the release workspace without these local tools.

## Integration notes

The active database migrations, account roles, order lifecycle, inventory ledger, courier assignments and invoicing follow 70bf399. The original audit branch at e0d3f57 has a different migration sequence. Identical migration numbers do not imply compatible schemas. Reconcile the target database with the release migration plan on an isolated database before deploying this branch. Do not execute the older audit migration set on top of the release migrations.

On installations with the optional carrier columns and their grants from the audit branch, local checkout supports carrier preferences and order detail shows tracking IDs. The standalone DHL worker and its production dispatch endpoint are not enabled in the combined workspace. Existing carrier-managed orders require reconciliation before switching fulfillment systems.

The earlier Kosovo work on df25025 was adapted in b546f50. The integration uses the newer customer experience, addresses, wishlist, notifications and logistics implementations from main. The standalone AccountExtras page and its older API and schema are superseded. The phone input accepts spaced Kosovo numbers as in 0702ace while preserving other supported international formats.
