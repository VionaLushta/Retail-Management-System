-- Main-profile bridge only. Retains main 007 cancellation invariant.
BEGIN;
SET LOCAL lock_timeout='5s';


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

GRANT SELECT (description, stock_code) ON public.products TO retail_account_writer;
GRANT SELECT (stock_quantity), UPDATE (stock_quantity)
    ON public.products TO retail_account_writer;
GRANT INSERT (product_id, description, stock_code, previous_quantity, new_quantity,
              administrator_id, administrator, reason)
    ON public.inventory_adjustments TO retail_account_writer;



ALTER TABLE public.products
    ADD COLUMN inventory_manual_reserved bigint NOT NULL DEFAULT 0 CHECK (inventory_manual_reserved >= 0),
    ADD COLUMN inventory_order_reserved bigint NOT NULL DEFAULT 0 CHECK (inventory_order_reserved >= 0),
    ADD COLUMN inventory_incoming bigint NOT NULL DEFAULT 0 CHECK (inventory_incoming >= 0),
    ADD COLUMN inventory_expected_date date,
    ADD COLUMN inventory_supplier text CHECK (char_length(inventory_supplier) <= 120),
    ADD COLUMN inventory_reference text CHECK (char_length(inventory_reference) <= 120),
    ADD COLUMN inventory_notes text CHECK (char_length(inventory_notes) <= 500),
    ADD COLUMN inventory_discontinued boolean NOT NULL DEFAULT false,
    ADD COLUMN inventory_version bigint NOT NULL DEFAULT 0,
    ADD CONSTRAINT incoming_delivery_details CHECK (
        (inventory_incoming > 0 AND inventory_expected_date IS NOT NULL)
        OR (inventory_incoming = 0 AND inventory_expected_date IS NULL
            AND inventory_supplier IS NULL AND inventory_reference IS NULL AND inventory_notes IS NULL)
    );

-- Existing orders already had their stock deducted. Only new orders enter the new reservation ledger.
ALTER TABLE public.customer_orders ADD COLUMN inventory_track_reservation boolean NOT NULL DEFAULT false;
ALTER TABLE public.customer_orders ALTER COLUMN inventory_track_reservation SET DEFAULT true;

ALTER TABLE public.inventory_adjustments
    DROP CONSTRAINT inventory_adjustments_check,
    ALTER COLUMN administrator_id DROP NOT NULL,
    ADD COLUMN operation text NOT NULL DEFAULT 'set',
    ADD COLUMN previous_operational_status text[],
    ADD COLUMN new_operational_status text[],
    ADD COLUMN request_id uuid,
    ADD COLUMN request_hash text,
    ADD CONSTRAINT inventory_adjustments_request_unique UNIQUE (product_id, request_id);

GRANT SELECT (inventory_manual_reserved, inventory_order_reserved, inventory_incoming,
              inventory_expected_date, inventory_supplier, inventory_reference, inventory_notes,
              inventory_discontinued, inventory_version)
    ON public.products TO retail_account_writer;
GRANT UPDATE (inventory_manual_reserved, inventory_incoming, inventory_expected_date,
              inventory_supplier, inventory_reference, inventory_notes, inventory_discontinued)
    ON public.products TO retail_account_writer;
GRANT INSERT (operation, previous_operational_status, new_operational_status, request_id, request_hash),
      SELECT (product_id, request_id, request_hash, administrator_id)
    ON public.inventory_adjustments TO retail_account_writer;

CREATE FUNCTION public.bump_inventory_version() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF ROW(OLD.stock_quantity, OLD.inventory_manual_reserved, OLD.inventory_order_reserved,
           OLD.inventory_incoming, OLD.inventory_expected_date, OLD.inventory_supplier,
           OLD.inventory_reference, OLD.inventory_notes, OLD.inventory_discontinued)
        IS DISTINCT FROM
       ROW(NEW.stock_quantity, NEW.inventory_manual_reserved, NEW.inventory_order_reserved,
           NEW.inventory_incoming, NEW.inventory_expected_date, NEW.inventory_supplier,
           NEW.inventory_reference, NEW.inventory_notes, NEW.inventory_discontinued)
    THEN
        NEW.inventory_version := OLD.inventory_version + 1;
        NEW.stock_updated_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.bump_inventory_version() FROM PUBLIC;
DROP TRIGGER stamp_stock_update ON public.products;
CREATE TRIGGER bump_inventory_version BEFORE UPDATE ON public.products
    FOR EACH ROW EXECUTE FUNCTION public.bump_inventory_version();

CREATE FUNCTION public.inventory_flags(manual_units bigint, order_units bigint, incoming_units bigint,
                                       discontinued boolean) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT array_remove(ARRAY[
        CASE WHEN incoming_units > 0 THEN 'pending_restock' END,
        CASE WHEN manual_units > 0 OR order_units > 0 THEN 'reserved' END,
        CASE WHEN discontinued THEN 'discontinued' END
    ], NULL);
$$;
REVOKE ALL ON FUNCTION public.inventory_flags(bigint,bigint,bigint,boolean) FROM PUBLIC;

-- Record unchanged operational flags for the existing inline and bulk set operations.
CREATE FUNCTION public.fill_inventory_audit_flags() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF NEW.previous_operational_status IS NULL AND NEW.new_operational_status IS NULL THEN
        SELECT public.inventory_flags(inventory_manual_reserved, inventory_order_reserved,
                                      inventory_incoming, inventory_discontinued)
          INTO NEW.new_operational_status FROM public.products WHERE product_id = NEW.product_id;
        NEW.previous_operational_status := NEW.new_operational_status;
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.fill_inventory_audit_flags() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.inventory_flags(bigint,bigint,bigint,boolean) TO retail_account_writer;
CREATE TRIGGER fill_inventory_audit_flags BEFORE INSERT ON public.inventory_adjustments
    FOR EACH ROW EXECUTE FUNCTION public.fill_inventory_audit_flags();

-- Checkout reserves available units. Confirmation consumes the reservation without a second deduction.
-- Preserve the existing owner-owned trigger privilege boundary. The application cannot write order-reserved units.
CREATE OR REPLACE FUNCTION public.adjust_order_inventory() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    line record;
    before_row public.products%ROWTYPE;
    after_row public.products%ROWTYPE;
    available_delta bigint;
    reserved_delta bigint;
    event_type text;
BEGIN
    IF TG_RELID <> 'public.customer_orders'::regclass OR
       (TG_WHEN <> 'AFTER' AND NOT (TG_OP='UPDATE' AND TG_WHEN='BEFORE' AND NEW.status='cancelled')) THEN
        RAISE EXCEPTION 'Unexpected order inventory trigger';
    END IF;

    IF TG_OP = 'INSERT' AND NEW.stock_reserved THEN
        available_delta := -1;
        reserved_delta := CASE WHEN NEW.inventory_track_reservation AND NEW.status = 'pending' THEN 1 ELSE 0 END;
        event_type := 'order_reserved';
    ELSIF TG_OP = 'UPDATE' AND OLD.stock_reserved AND OLD.status <> 'cancelled' AND NEW.status = 'cancelled' THEN
        available_delta := 1;
        reserved_delta := CASE WHEN OLD.inventory_track_reservation AND OLD.status = 'pending' THEN -1 ELSE 0 END;
        event_type := 'order_cancelled';
    ELSIF TG_OP = 'UPDATE' AND OLD.stock_reserved AND OLD.inventory_track_reservation
        AND OLD.status = 'pending' AND NEW.status = 'confirmed' THEN
        available_delta := 0;
        reserved_delta := -1;
        event_type := 'order_confirmed';
    ELSE
        RETURN NULL;
    END IF;

    IF jsonb_typeof(NEW.items) IS DISTINCT FROM 'array' OR NEW.items='[]'::jsonb THEN
        RAISE check_violation;
    END IF;
    FOR line IN SELECT product_id, quantity
        FROM jsonb_to_recordset(NEW.items) AS item(product_id bigint, quantity integer)
        ORDER BY product_id
    LOOP
        IF line.product_id IS NULL OR line.product_id<=0 OR line.quantity IS NULL OR line.quantity NOT BETWEEN 1 AND 99 THEN
            RAISE EXCEPTION 'Invalid order item quantity' USING ERRCODE = '23514';
        END IF;
        SELECT * INTO before_row FROM public.products WHERE product_id = line.product_id FOR UPDATE;
        UPDATE public.products
            SET stock_quantity = stock_quantity + available_delta * line.quantity,
                inventory_order_reserved = inventory_order_reserved + reserved_delta * line.quantity
            WHERE product_id = line.product_id
              AND (available_delta >= 0 OR
                  (is_active AND NOT inventory_discontinued AND stock_quantity >= line.quantity))
              AND inventory_order_reserved + reserved_delta * line.quantity >= 0
            RETURNING * INTO after_row;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Order inventory changed'
                USING ERRCODE = '23514', CONSTRAINT = 'customer_orders_stock_available';
        END IF;

        INSERT INTO public.inventory_adjustments (
            product_id, description, stock_code, previous_quantity, new_quantity,
            administrator, reason, operation, previous_operational_status, new_operational_status)
        VALUES (
            line.product_id, coalesce(before_row.description, before_row.stock_code), before_row.stock_code,
            before_row.stock_quantity, after_row.stock_quantity, 'Order workflow', format('Order #%s', NEW.order_id), event_type,
            public.inventory_flags(before_row.inventory_manual_reserved, before_row.inventory_order_reserved,
                                   before_row.inventory_incoming, before_row.inventory_discontinued),
            public.inventory_flags(after_row.inventory_manual_reserved, after_row.inventory_order_reserved,
                                   after_row.inventory_incoming, after_row.inventory_discontinued));
    END LOOP;
    IF TG_WHEN='BEFORE' THEN
        NEW.stock_reserved := false;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION public.adjust_order_inventory() FROM PUBLIC, retail_account_writer;
CREATE TRIGGER consume_order_inventory
    AFTER UPDATE OF status ON public.customer_orders
    FOR EACH ROW WHEN (OLD.status = 'pending' AND NEW.status = 'confirmed')
    EXECUTE FUNCTION public.adjust_order_inventory();


COMMIT;
