-- Apply as database owner to enable saved addresses and wishlists.
BEGIN;
ALTER TABLE public.users ADD COLUMN storefront_preferences jsonb NOT NULL DEFAULT '{}'::jsonb
    CHECK (jsonb_typeof(storefront_preferences) = 'object' AND octet_length(storefront_preferences::text) <= 65536);
GRANT UPDATE (storefront_preferences) ON public.users TO retail_account_writer;
COMMIT;
