-- Apply once as owner before deploying the updated API.
BEGIN;
ALTER TABLE public.customer_orders
    DROP CONSTRAINT customer_orders_courier_check,
    ADD CONSTRAINT customer_orders_courier_check CHECK
        (courier IN ('lumi','mali','ylli','dhl','posta_ks','eds','albanian_courier')),
    ADD COLUMN tracking_id text UNIQUE CHECK (tracking_id ~ '^[0-9]{10}$'),
    ADD COLUMN dispatch_state jsonb,
    ADD CHECK (dispatch_state IS NULL OR (courier IS NOT DISTINCT FROM 'dhl'
        AND status IN ('processing','shipped','delivered'))),
    ADD CHECK (tracking_id IS NULL OR dispatch_state IS NOT NULL);
GRANT SELECT (tracking_id,dispatch_state), UPDATE (tracking_id,dispatch_state)
    ON public.customer_orders TO retail_account_writer;
CREATE INDEX customer_orders_dispatch_idx ON public.customer_orders(order_id)
    WHERE dispatch_state IS NOT NULL AND status <> 'delivered';
COMMIT;
