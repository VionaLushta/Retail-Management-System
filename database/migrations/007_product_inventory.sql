-- Apply as database owner after 005_order_delivery_location.sql.
BEGIN;

ALTER TABLE public.products
    ADD COLUMN stock_quantity bigint NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0);

ALTER TABLE public.customer_orders
    ADD COLUMN stock_reserved boolean NOT NULL DEFAULT false;
ALTER TABLE public.customer_orders
    ALTER COLUMN stock_reserved SET DEFAULT true,
    ADD CONSTRAINT customer_orders_cancelled_stock_released
        CHECK (status <> 'cancelled' OR NOT stock_reserved);

GRANT SELECT (stock_quantity), UPDATE (stock_quantity)
    ON public.products TO retail_account_writer;

CREATE FUNCTION public.adjust_order_inventory() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $inventory$
DECLARE
    line record;
    direction integer;
BEGIN
    IF TG_OP = 'INSERT' THEN
        direction := -1;
    ELSE
        direction := 1;
    END IF;

    IF jsonb_typeof(NEW.items) IS DISTINCT FROM 'array' OR NEW.items = '[]'::jsonb THEN
        RAISE EXCEPTION 'Order inventory requires at least one line'
            USING ERRCODE = '23514', CONSTRAINT = 'customer_orders_inventory_items';
    END IF;

    FOR line IN
        SELECT product_id, quantity
        FROM jsonb_to_recordset(NEW.items) AS item(product_id bigint, quantity integer)
        ORDER BY product_id
    LOOP
        IF line.product_id IS NULL OR line.product_id <= 0 OR line.quantity IS NULL
           OR line.quantity NOT BETWEEN 1 AND 99 THEN
            RAISE EXCEPTION 'Invalid order inventory line'
                USING ERRCODE = '23514', CONSTRAINT = 'customer_orders_inventory_items';
        END IF;

        UPDATE public.products
           SET stock_quantity = stock_quantity + direction * line.quantity
         WHERE product_id = line.product_id
           AND (direction = 1 OR (is_active AND stock_quantity >= line.quantity));

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Order inventory changed'
                USING ERRCODE = '23514', CONSTRAINT = 'customer_orders_stock_available';
        END IF;
    END LOOP;
    IF TG_OP = 'UPDATE' THEN
        -- Consume the reservation in the same update that restores the stock.
        NEW.stock_reserved := false;
    END IF;
    RETURN NEW;
END;
$inventory$;

REVOKE ALL ON FUNCTION public.adjust_order_inventory() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.adjust_order_inventory() TO retail_account_writer;

CREATE TRIGGER reserve_order_inventory
    AFTER INSERT ON public.customer_orders
    FOR EACH ROW WHEN (NEW.stock_reserved)
    EXECUTE FUNCTION public.adjust_order_inventory();

CREATE TRIGGER restore_order_inventory
    BEFORE UPDATE OF status ON public.customer_orders
    FOR EACH ROW WHEN (OLD.stock_reserved AND OLD.status <> 'cancelled' AND NEW.status = 'cancelled')
    EXECUTE FUNCTION public.adjust_order_inventory();

COMMIT;
