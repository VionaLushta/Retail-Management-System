-- Run with the database owner on the approved target.
BEGIN;
GRANT SELECT (order_id, user_id, request_id, items, total, created_at, payment_method)
    ON public.customer_orders TO retail_api_readonly;
CREATE INDEX IF NOT EXISTS customer_orders_user_history_idx
    ON public.customer_orders (user_id, order_id DESC);
COMMIT;
