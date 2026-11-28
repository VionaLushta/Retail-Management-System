-- Apply as database owner after 007_product_inventory.sql.
BEGIN;

ALTER TABLE public.products
    ADD COLUMN catalog_revision bigint NOT NULL DEFAULT 0
        CHECK (catalog_revision >= 0),
    ADD CONSTRAINT products_current_price_nonnegative
        CHECK (unit_price >= 0 AND unit_price <> 'NaN'::numeric);

GRANT SELECT (catalog_revision) ON public.products TO retail_account_writer;
GRANT INSERT (stock_code, description, unit_price) ON public.products TO retail_account_writer;
GRANT UPDATE (stock_code, description, unit_price, is_active, catalog_revision)
    ON public.products TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.products_product_id_seq TO retail_account_writer;

COMMIT;
