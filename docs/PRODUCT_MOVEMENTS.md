# Product Movement & Tracking

Open **Super Admin → Inventory → Product Movement & Tracking**. Select a SKU in the table or use **Movement history** on an Inventory row to view that product's order events, return receipts, and warehouse inventory transactions. Order numbers open the existing order details and shipment timeline.

- Warehouse availability and reservations are current inventory values. They apply to the entire catalog unless a product ID is selected.
- Fulfillment quantities come from order lines and the latest order or shipment status. A courier assignment appears in its own column. Only a recorded pickup or in-transit status is shown as a handover.
- Returned shipment markers leave the unreceived quantity awaiting confirmation. A return receipt can be recorded with or without restocking. Only the existing return procedure changes stock.
- Historical event quantities can repeat across order and shipment stages. The latest view shows only the unreceived remainder alongside distinct receipt rows. Its delivered amount excludes recorded returns. The full delivered quantity remains in shipment history.
- Historical courier names are omitted when the event does not reliably identify the assigned person. Current assignment is shown on current records.
- Dates filter recorded events in UTC. CSV and Excel exports use the same applied filters and are capped at 5,000 rows.

The workspace reads the existing PostgreSQL tables and uses the existing Super Admin authorization. Migration 022 grants only SELECT on the existing customer_orders.stock_reserved column to the protected writer role used by operational queries. No tracking table, stock write, or migration backfill is installed. Rollback the application route before revoking that column grant, and verify no subsequent release relies on it.

## API

`GET /api/inventory-movements` requires a Super Admin session. Optional parameters are `view=current|history`, `product_id`, `search`, `status`, `start`, `end`, `page`, and `export=csv|xlsx`. Dates use YYYY-MM-DD. The response includes the matching rows and stage totals, pagination, and the independently reported current warehouse balances. Detailed stock adjustments use the existing `GET /api/inventory/{product_id}/history` endpoint.

Customer names open the linked customer record when there is exactly one match. Otherwise the link opens the buyer section of the existing order details. Courier names open the order's courier section, which shows the assignment without exposing the courier's account settings. The SKU opens product movement history, with a link to the product details.

## Functional verification

**PASS for the tested scenarios.** The isolated PostgreSQL lifecycle and three authenticated browser sessions verified reservation, assignment, explicit pickup, failed delivery, rescheduling, delivery, return awaiting receipt, and confirmed warehouse restocking. The browser opened the order, linked customer record, SKU history and product details, and the order's courier section. Customer and Courier access to the Super Admin movement API was denied. One unit occupied one latest-stage or receipt row in each tested state, and independent SQL confirmed one warehouse receipt and restoration of the original stock balance. Historical rows intentionally retain repeated observations of the same unit at different stages.

The Super Admin framework includes the movement route, SKU search, date and status filters, reset, pagination, both exports and ledger access after reload. The broader Super Admin coverage report tracks remaining control permutations separately.
