-- Apply as database owner. Earlier transition times were never recorded.
BEGIN;

CREATE TABLE public.order_status_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES public.customer_orders(order_id),
    status text NOT NULL CHECK (status IN ('pending','confirmed','processing','shipped','delivered','cancelled')),
    occurred_at timestamptz NOT NULL
);
CREATE INDEX order_status_events_order_idx ON public.order_status_events(order_id, event_id);
REVOKE ALL ON public.order_status_events FROM PUBLIC;
GRANT SELECT ON public.order_status_events TO retail_account_writer;

CREATE FUNCTION public.record_customer_order_status() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_RELID <> 'public.customer_orders'::regclass OR TG_OP NOT IN ('INSERT', 'UPDATE') THEN
        RAISE EXCEPTION 'Unexpected order status trigger';
    END IF;
    INSERT INTO public.order_status_events(order_id, status, occurred_at)
    VALUES (NEW.order_id, NEW.status, CASE WHEN TG_OP = 'INSERT' THEN NEW.created_at ELSE clock_timestamp() END);
    RETURN NULL;
END
$function$;

CREATE TRIGGER record_order_placement AFTER INSERT ON public.customer_orders
    FOR EACH ROW EXECUTE FUNCTION public.record_customer_order_status();
CREATE TRIGGER record_order_status AFTER UPDATE OF status ON public.customer_orders
    FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION public.record_customer_order_status();
REVOKE EXECUTE ON FUNCTION public.record_customer_order_status() FROM PUBLIC;

INSERT INTO public.order_status_events(order_id, status, occurred_at)
SELECT order_id, 'pending', created_at FROM public.customer_orders;

COMMIT;
