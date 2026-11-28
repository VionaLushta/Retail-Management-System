-- Apply as database owner after 003_order_delivery_details.sql.
BEGIN;
ALTER TABLE public.customer_orders
    ADD COLUMN status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled'));
CREATE INDEX customer_orders_user_history_idx ON public.customer_orders (user_id, order_id DESC);
GRANT SELECT (status, address, city, postal_code, country, phone, items, created_at,
    recipient_first_name, recipient_last_name, courier)
    ON public.customer_orders TO retail_account_writer;
GRANT UPDATE (status) ON public.customer_orders TO retail_account_writer;
GRANT UPDATE (first_name, last_name) ON public.users TO retail_account_writer;
COMMIT;
