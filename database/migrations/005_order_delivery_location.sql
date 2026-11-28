-- Apply as database owner after 004_order_status_and_profile.sql.
BEGIN;
ALTER TABLE public.customer_orders
    ADD COLUMN delivery_latitude double precision,
    ADD COLUMN delivery_longitude double precision,
    ADD CONSTRAINT customer_orders_delivery_location_check CHECK (
        num_nonnulls(delivery_latitude, delivery_longitude) IN (0, 2)
        AND (delivery_latitude IS NULL OR delivery_latitude BETWEEN -90 AND 90)
        AND (delivery_longitude IS NULL OR delivery_longitude BETWEEN -180 AND 180)
    );
GRANT SELECT (delivery_latitude, delivery_longitude), INSERT (delivery_latitude, delivery_longitude)
    ON public.customer_orders TO retail_account_writer;
COMMIT;
