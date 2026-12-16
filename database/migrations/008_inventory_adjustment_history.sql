-- Review and apply as database owner after 007_product_inventory.sql.
BEGIN;

ALTER TABLE public.products ADD COLUMN stock_updated_at timestamptz;

CREATE FUNCTION public.stamp_stock_update() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    NEW.stock_updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.stamp_stock_update() FROM PUBLIC;

CREATE TRIGGER stamp_stock_update
    BEFORE UPDATE OF stock_quantity ON public.products
    FOR EACH ROW WHEN (OLD.stock_quantity IS DISTINCT FROM NEW.stock_quantity)
    EXECUTE FUNCTION public.stamp_stock_update();

CREATE TABLE public.inventory_adjustments (
    adjustment_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id bigint NOT NULL,
    description text NOT NULL,
    stock_code text NOT NULL,
    previous_quantity bigint NOT NULL CHECK (previous_quantity >= 0),
    new_quantity bigint NOT NULL CHECK (new_quantity >= 0),
    administrator_id bigint NOT NULL,
    administrator text NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reason text CHECK (char_length(reason) <= 500),
    CHECK (previous_quantity <> new_quantity)
);

CREATE INDEX inventory_adjustments_product_time
    ON public.inventory_adjustments (product_id, changed_at DESC, adjustment_id DESC);

REVOKE ALL ON public.inventory_adjustments FROM PUBLIC;
GRANT SELECT ON public.inventory_adjustments TO retail_api_readonly;
GRANT SELECT (description, stock_code) ON public.products TO retail_account_writer;
GRANT SELECT (stock_quantity), UPDATE (stock_quantity)
    ON public.products TO retail_account_writer;
GRANT INSERT (product_id, description, stock_code, previous_quantity, new_quantity,
              administrator_id, administrator, reason)
    ON public.inventory_adjustments TO retail_account_writer;

COMMIT;
