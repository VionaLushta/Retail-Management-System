-- Apply as the database owner after the account-writer migration and grants.
BEGIN;
CREATE TABLE public.customer_orders (
    order_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES public.users(user_id),
    request_id uuid NOT NULL,
    request_hash text NOT NULL,
    address text NOT NULL,
    city text NOT NULL,
    postal_code text NOT NULL,
    country text NOT NULL,
    phone text NOT NULL,
    payment_method text NOT NULL CHECK (payment_method IN ('cash', 'card')),
    items jsonb NOT NULL,
    total numeric(18,2) NOT NULL CHECK (total > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, request_id)
);
REVOKE ALL ON public.customer_orders FROM PUBLIC;
GRANT SELECT (order_id, user_id, request_id, request_hash, payment_method, total)
    ON public.customer_orders TO retail_account_writer;
GRANT INSERT (user_id, request_id, request_hash, address, city, postal_code, country,
    phone, payment_method, items, total) ON public.customer_orders TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.customer_orders_order_id_seq TO retail_account_writer;
GRANT SELECT (product_id, description, stock_code, unit_price, is_active)
    ON public.products TO retail_account_writer;
COMMIT;
