BEGIN;
ALTER TABLE public.customer_orders ADD COLUMN currency text NOT NULL DEFAULT 'GBP'
    CHECK (currency IN ('GBP','EUR'));
ALTER TABLE public.customer_orders ADD COLUMN delivery_address_details jsonb;
ALTER TABLE public.products ADD COLUMN unit_price_eur numeric(12,2)
    CHECK (unit_price_eur > 0 AND unit_price_eur < 'Infinity'::numeric);
ALTER TABLE public.customer_orders ADD CONSTRAINT kosovo_storefront_order_check CHECK (
    currency='GBP' OR (
        country='Kosovo' AND phone ~ '^\+383[0-9]{8}$' AND postal_code ~ '^[1-7][0-9]{4}$'
        AND delivery_address_details IS NOT NULL
        AND jsonb_typeof(delivery_address_details)='object'
        AND jsonb_typeof(delivery_address_details->'municipality') IS NOT DISTINCT FROM 'string'
        AND delivery_address_details->>'municipality'=city
        AND length(btrim(city)) > 0
        AND jsonb_typeof(delivery_address_details->'house_number') IS NOT DISTINCT FROM 'string'
        AND length(btrim(delivery_address_details->>'house_number')) BETWEEN 1 AND 40
    ) IS TRUE
);
GRANT SELECT (currency, delivery_address_details), INSERT (currency, delivery_address_details)
    ON public.customer_orders TO retail_account_writer;
GRANT SELECT (unit_price_eur) ON public.products TO retail_account_writer;
GRANT SELECT (currency) ON public.customer_orders TO retail_api_readonly;
COMMIT;
