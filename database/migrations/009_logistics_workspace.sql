BEGIN;
ALTER TABLE public.users ADD CONSTRAINT users_logistics_role_check
    CHECK (role IN ('super_admin','supervisor','payment_admin','customer','logistics_manager'));
ALTER TABLE public.users DROP CONSTRAINT users_role_check;

CREATE TABLE public.logistics_couriers (
    courier_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 120)
);
CREATE TABLE public.logistics_zones (
    zone_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    courier_id bigint NOT NULL REFERENCES public.logistics_couriers,
    country text NOT NULL CHECK (length(country) BETWEEN 1 AND 100),
    city text NOT NULL CHECK (length(city) BETWEEN 1 AND 100)
);
CREATE UNIQUE INDEX logistics_zone_unique ON public.logistics_zones(courier_id, lower(country), lower(city));
CREATE TABLE public.logistics_shipments (
    order_id bigint PRIMARY KEY REFERENCES public.customer_orders,
    courier_id bigint NOT NULL REFERENCES public.logistics_couriers,
    tracking_code uuid NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered','ready','picked_up','in_transit','out_for_delivery','delivered','failed','returned')),
    collection_status text NOT NULL DEFAULT 'pending' CHECK (collection_status IN ('pending','collected','failed')),
    collected_at timestamptz,
    history jsonb NOT NULL CHECK (jsonb_typeof(history)='array'),
    CHECK ((collection_status='collected') = (collected_at IS NOT NULL))
);
CREATE INDEX logistics_shipments_status ON public.logistics_shipments(status);
REVOKE ALL ON public.logistics_couriers,public.logistics_zones,public.logistics_shipments FROM PUBLIC;
GRANT SELECT ON public.logistics_couriers,public.logistics_zones,public.logistics_shipments TO retail_account_writer;
GRANT INSERT (name) ON public.logistics_couriers TO retail_account_writer;
GRANT INSERT (courier_id,country,city) ON public.logistics_zones TO retail_account_writer;
GRANT INSERT (order_id,courier_id,tracking_code,history),
      UPDATE (status,collection_status,collected_at,history)
    ON public.logistics_shipments TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.logistics_couriers_courier_id_seq,public.logistics_zones_zone_id_seq TO retail_account_writer;
GRANT UPDATE (role) ON public.users TO retail_account_writer;
COMMIT;
