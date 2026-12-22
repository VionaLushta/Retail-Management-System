BEGIN;
ALTER TABLE public.customer_orders ADD COLUMN currency text NOT NULL DEFAULT 'GBP'
    CHECK (currency IN ('GBP','EUR'));
ALTER TABLE public.customer_orders ADD COLUMN delivery_address_details jsonb;
ALTER TABLE public.customer_orders ADD CONSTRAINT kosovo_storefront_order_check CHECK (
    currency='GBP' OR (
        country='Kosovo' AND phone ~ '^\+383[0-9]{8}$' AND postal_code ~ '^[1-7][0-9]{4}$'
        AND delivery_address_details IS NOT NULL
        AND jsonb_typeof(delivery_address_details)='object'
        AND delivery_address_details ? 'municipality'
    )
);
GRANT SELECT (currency, delivery_address_details), INSERT (currency, delivery_address_details)
    ON public.customer_orders TO retail_account_writer;
COMMIT;
