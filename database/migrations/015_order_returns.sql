-- After 007 inventory and 014 BI grants. Physical returns only, no payment changes.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.order_returns (
    order_id bigint NOT NULL REFERENCES public.customer_orders(order_id),
    request_id uuid NOT NULL,
    product_id bigint NOT NULL REFERENCES public.products(product_id),
    quantity integer NOT NULL CHECK (quantity > 0),
    restock boolean NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    actor_id bigint NOT NULL REFERENCES public.users(user_id),
    PRIMARY KEY (order_id, request_id)
);
CREATE INDEX order_returns_received_idx ON public.order_returns(received_at);
REVOKE ALL ON public.order_returns FROM PUBLIC;
GRANT SELECT (order_id, product_id, quantity, restock, received_at)
    ON public.order_returns TO retail_api_readonly;

CREATE FUNCTION public.record_order_return(
    target bigint, request_key uuid, sku bigint, units integer, resellable boolean, actor bigint
) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $body$
DECLARE
    order_row public.customer_orders%ROWTYPE;
    previous public.order_returns%ROWTYPE;
    ordered bigint;
    returned bigint;
    recorded_at timestamptz;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.users
                   WHERE user_id=actor AND role='super_admin' AND is_active) THEN
        RAISE insufficient_privilege;
    END IF;

    SELECT * INTO order_row FROM public.customer_orders WHERE order_id=target FOR UPDATE;
    IF NOT FOUND OR order_row.status <> 'delivered' OR units IS NULL OR units <= 0
       OR request_key IS NULL OR sku IS NULL OR resellable IS NULL THEN
        RAISE check_violation;
    END IF;
    SELECT * INTO previous FROM public.order_returns WHERE order_id=target AND request_id=request_key;
    IF FOUND THEN
        IF ROW(previous.product_id,previous.quantity,previous.restock) IS DISTINCT FROM ROW(sku,units,resellable) THEN
            RAISE check_violation;
        END IF;
        RETURN previous.received_at;
    END IF;
    SELECT coalesce(sum(item.quantity),0) INTO ordered
    FROM jsonb_to_recordset(order_row.items) AS item(product_id bigint, quantity integer)
    WHERE item.product_id=sku;
    SELECT coalesce(sum(quantity),0) INTO returned FROM public.order_returns
    WHERE order_id=target AND product_id=sku;
    IF returned+units>ordered THEN
        RAISE check_violation;
    END IF;

    INSERT INTO public.order_returns(order_id,request_id,product_id,quantity,restock,actor_id)
    VALUES(target,request_key,sku,units,resellable,actor)
    RETURNING received_at INTO recorded_at;
    IF resellable THEN
        UPDATE public.products SET stock_quantity=stock_quantity+units WHERE product_id=sku;
    END IF;
    RETURN recorded_at;
END;
$body$;
REVOKE ALL ON FUNCTION public.record_order_return(bigint,uuid,bigint,integer,boolean,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.record_order_return(bigint,uuid,bigint,integer,boolean,bigint) TO retail_account_writer;
COMMIT;
