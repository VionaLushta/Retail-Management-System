-- Owner only. Use only for the legacy inventory schema identified in the rollout plan.
BEGIN;

DO $preflight$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_trigger
        WHERE tgrelid = 'public.customer_orders'::regclass
          AND tgname = 'restore_order_inventory'
          AND NOT tgisinternal
          AND tgtype = 17
          AND tgfoid = 'public.adjust_order_inventory()'::regprocedure
    ) THEN
        RAISE EXCEPTION 'Expected the original AFTER UPDATE inventory trigger.';
    END IF;
    IF EXISTS (
        SELECT FROM public.customer_orders
        WHERE status = 'cancelled' AND stock_reserved
    ) THEN
        RAISE EXCEPTION 'Reconcile cancelled reservations before applying inventory compatibility.';
    END IF;
END;
$preflight$;

ALTER TABLE public.customer_orders
    ADD CONSTRAINT customer_orders_cancelled_stock_released
    CHECK (status <> 'cancelled' OR NOT stock_reserved);

GRANT UPDATE (stock_quantity) ON public.products TO retail_account_writer;

CREATE OR REPLACE FUNCTION public.adjust_order_inventory() RETURNS trigger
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

DROP TRIGGER restore_order_inventory ON public.customer_orders;
CREATE TRIGGER restore_order_inventory
    BEFORE UPDATE OF status ON public.customer_orders
    FOR EACH ROW WHEN (OLD.stock_reserved AND OLD.status <> 'cancelled' AND NEW.status = 'cancelled')
    EXECUTE FUNCTION public.adjust_order_inventory();

COMMIT;
