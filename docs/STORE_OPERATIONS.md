# Store operations

Install the pinned requirements in the backend virtual environment and restart the API.
Deploy [010_store_operations.sql](../database/migrations/010_store_operations.sql) after migration 009 as the owner of the tables. Use one execution of the complete transaction. The migration locks order and invoice tables while it creates links. Run it during a quiet period. Run ROLLBACK if an error leaves the session inside a failed transaction.

The migration creates customer records for registered customers and existing buyers using user IDs. It leaves historical anonymous identities alone. It creates a single WEB invoice per order using the original order price and description. The receipt of money is independent of delivery. Even a previously delivered order starts pending until a Super Admin confirms collection. Cancelled orders retain their invoice for reference. No catalog products are activated during deployment.

Check deployment using a read-only session.

```sql
SELECT to_regprocedure('public.collect_store_payment(bigint,bigint)') IS NOT NULL AS collection_ready,
       to_regprocedure('public.save_store_product(bigint,text,text,numeric,boolean,text,numeric,boolean,bigint)') IS NOT NULL AS catalog_ready;
SELECT count(*) AS linked_invoices FROM public.invoices WHERE order_id IS NOT NULL;
```

## Daily use

- In Products select Add product or Edit. Check the SKU and price, then tick Verified and active only after review. SKU stays fixed on edit. Add stock separately in Inventory.
- Use Manage stock to reserve units manually, release them, schedule deliveries, receive units or discontinue an item. Available stock excludes reserved quantities.
- Overview shows delivered order values grouped by order creation month. It refreshes every minute while visible. Pending order and stock alerts open filtered lists.
- Customers can cancel their own pending orders from My orders. Cancellation restores stock through the existing database trigger.
- After delivery, open the order and confirm receipt only when cash or card collection is verified. This records an offline payment. It does not charge a card.
- Download PDF on an invoice or linked order. Historical sample payments stay labeled in the interface. PDF files report unverified payment when no payment was recorded.
- Without migration 010 the catalog and order history remain readable. New product writes, linked invoices, automatic customer records and payment collection need the migration.

## Endpoints

| Method | Path | Access |
| --- | --- | --- |
| GET | /api/staff/overview | Super Admin |
| POST | /api/staff/catalog | Super Admin |
| POST | /api/staff/orders/{order_id}/collect | Super Admin |
| POST | /api/my/orders/{order_id}/cancel | Customer, own pending order |
| GET | /api/invoices/{invoice_id}/pdf | Staff with invoice read access |
| GET | /api/my/invoices/{invoice_id}/pdf | Customer linked to invoice |

Public and authenticated catalog reads accept category, min_price and max_price before pagination. Order changes and catalog writes require same-origin requests.
