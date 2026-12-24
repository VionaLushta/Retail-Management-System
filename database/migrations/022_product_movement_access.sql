-- Product movement reports distinguish real order allocations from imported orders.
BEGIN;
SET LOCAL lock_timeout = '5s';
GRANT SELECT (stock_reserved) ON public.customer_orders TO retail_account_writer;
COMMIT;
