# Storefront preferences and staff tools

The storefront announcement bar offers SQ and EN for the main shopping screens. Translation coverage is partial. Account management, some checkout messages and the staff workspace still use English. The moon button switches the theme. Preferences are stored in the browser and may be cleared when a guest session ends.

## Super Admin

Open Overview. The Excel and PDF buttons download delivered sales in GBP by order month for six calendar months, plus a separate all-time figure. The report refreshes from the database on download. It measures delivered orders regardless of whether payment collection has been confirmed.

Open Coupons and admin activity to create a code with 3–20 letters or digits and a discount from 1% to 90%. Saving an existing code replaces its percentage and activates it. Disable a code to stop new uses. There are no default active coupons. Codes are reusable and apply to the whole cart.

The activity list shows the 30 most recent recorded successful Super Admin changes for staff, inventory and team account routes in the protected Neon profile. It records UTC time, actor ID, method and route template. Logging is best effort and does not store submitted data.

## Customer

A customer can rate a product from one to five stars after delivery. A new vote replaces their previous rating. Guests can see the average and count.

Apply one coupon before submitting checkout. The server checks the catalog price and active discount again, rounds each discounted unit to the nearest penny (half up, minimum one penny), then multiplies by quantity. The order stores the code, percentage and final unit prices. Replaying a successful checkout with the same request ID and payload reuses its original receipt.

## Local storage

The single-machine installation uses local-artifacts/store.sqlite3 for ratings, coupons and activity. This file is excluded from Git. Protect and back it up separately. Do not share the same local installation across unrelated Neon databases. Other hosts do not share these records. Orders and invoice lines remain in PostgreSQL. No new database migration is required for these features after 011.
