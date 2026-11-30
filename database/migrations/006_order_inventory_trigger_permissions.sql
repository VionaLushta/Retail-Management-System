-- Apply as the owner of the existing inventory trigger function on the Neon branch.
-- This repair assumes the branch already reserves inventory on order creation.
BEGIN;

CREATE OR REPLACE FUNCTION public.adjust_order_inventory()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
AS $function$
DECLARE
    line record;
    direction integer;
BEGIN
    IF TG_RELID <> 'public.customer_orders'::regclass OR TG_OP NOT IN ('INSERT', 'UPDATE') THEN
        RAISE EXCEPTION 'Unexpected order inventory trigger';
    END IF;

    direction := CASE WHEN TG_OP = 'INSERT' THEN -1 ELSE 1 END;

    FOR line IN
        SELECT product_id, quantity
        FROM jsonb_to_recordset(NEW.items) AS item(product_id bigint, quantity integer)
        ORDER BY product_id
    LOOP
        IF line.quantity IS NULL OR line.quantity NOT BETWEEN 1 AND 99 THEN
            RAISE EXCEPTION 'Invalid order item quantity' USING ERRCODE = '23514';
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
    RETURN NULL;
END
$function$;

-- Existing triggers continue to execute the function. Do not expose it publicly.
REVOKE EXECUTE ON FUNCTION public.adjust_order_inventory() FROM PUBLIC;

COMMIT;
