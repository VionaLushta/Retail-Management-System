-- Review and apply as owner after 004_order_status_and_profile.sql.
-- The logistics migrations are independent. Historical invoices stay unlinked.
BEGIN;

ALTER TABLE public.invoices
    ADD COLUMN order_id bigint UNIQUE REFERENCES public.customer_orders(order_id) ON DELETE RESTRICT,
    ADD COLUMN currency text CHECK (currency IN ('GBP', 'EUR')),
    ADD COLUMN billing_snapshot jsonb,
    ADD CONSTRAINT issued_invoice_requires_snapshot CHECK (
        order_id IS NULL OR (currency IS NOT NULL AND billing_snapshot IS NOT NULL
                             AND jsonb_typeof(billing_snapshot) = 'object')
    );

ALTER TABLE public.invoice_items
    ADD COLUMN stock_code_snapshot text,
    ADD COLUMN description_snapshot text;

CREATE FUNCTION public.issue_invoice_on_confirmation() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $invoice$
DECLARE
    issued_id bigint;
    calculated_total numeric;
    valid_lines boolean;
    expected_lines integer;
    inserted_lines integer;
    order_snapshot jsonb := to_jsonb(NEW);
BEGIN
    IF jsonb_typeof(NEW.items) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'Invalid invoice line snapshot' USING ERRCODE = '23514';
    END IF;

    expected_lines := jsonb_array_length(NEW.items);

    SELECT sum(line.quantity * line.unit_price),
           bool_and(line.product_id IS NOT NULL AND line.product_id > 0
                    AND line.stock_code IS NOT NULL AND btrim(line.stock_code) <> ''
                    AND line.quantity IS NOT NULL AND line.quantity BETWEEN 1 AND 99
                    AND line.unit_price IS NOT NULL AND line.unit_price > 0
                    AND line.unit_price < 10000000000
                    AND line.unit_price = round(line.unit_price, 2))
        INTO calculated_total, valid_lines
    FROM jsonb_to_recordset(NEW.items) AS line(
        product_id bigint, stock_code text, quantity integer, unit_price numeric);

    IF valid_lines IS DISTINCT FROM true OR calculated_total IS DISTINCT FROM NEW.total THEN
        RAISE EXCEPTION 'Invoice lines do not match the recorded order' USING ERRCODE = '23514';
    END IF;

    INSERT INTO public.invoices (invoice_no, customer_id, invoice_date, country,
                                order_id, currency, billing_snapshot)
    SELECT 'RMS-ORDER-' || NEW.order_id, customer.customer_id,
           statement_timestamp() AT TIME ZONE 'UTC',
           CASE WHEN char_length(NEW.country) <= 100 THEN NEW.country END,
           NEW.order_id,
           CASE WHEN order_snapshot ? 'currency' THEN order_snapshot->>'currency'
                ELSE 'GBP' END,
           jsonb_build_object(
               'name', concat_ws(' ',
                   coalesce(nullif(order_snapshot->>'recipient_first_name', ''), buyer.first_name),
                   coalesce(nullif(order_snapshot->>'recipient_last_name', ''), buyer.last_name)),
               'address', NEW.address, 'city', NEW.city,
               'postal_code', NEW.postal_code, 'country', NEW.country,
               'address_details', order_snapshot->'delivery_address_details')
    FROM public.users AS buyer
    LEFT JOIN public.customers AS customer ON customer.user_id = buyer.user_id
    WHERE buyer.user_id = NEW.user_id
    RETURNING invoice_id INTO issued_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invoice could not be issued for this order'
            USING ERRCODE = '23514';
    END IF;

    INSERT INTO public.invoice_items (invoice_id, product_id, quantity, unit_price,
                                      stock_code_snapshot, description_snapshot)
    SELECT issued_id, line.product_id, line.quantity, line.unit_price,
           line.stock_code, line.description
    FROM jsonb_to_recordset(NEW.items) AS line(
        product_id bigint, stock_code text, description text,
        quantity integer, unit_price numeric);

    GET DIAGNOSTICS inserted_lines = ROW_COUNT;
    IF inserted_lines <> expected_lines THEN
        RAISE EXCEPTION 'Not all invoice lines could be issued'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$invoice$;

REVOKE ALL ON FUNCTION public.issue_invoice_on_confirmation() FROM PUBLIC;

CREATE TRIGGER issue_invoice_after_order_confirmation
AFTER UPDATE OF status ON public.customer_orders
FOR EACH ROW
WHEN (OLD.status = 'pending' AND NEW.status = 'confirmed')
EXECUTE FUNCTION public.issue_invoice_on_confirmation();

COMMIT;
