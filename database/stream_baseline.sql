-- Optional, execute ONCE immediately after 022 during a write pause.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='120s';
LOCK TABLE public.customer_orders,public.products,public.operational_payment_events,
 public.operational_invoices,public.logistics_shipments,public.order_returns,public.communication_notifications IN SHARE MODE;
LOCK TABLE retail_stream.baseline_run, retail_stream.baseline, retail_stream.outbox, retail_stream.facts, retail_stream.minute_totals, retail_stream.failures IN SHARE ROW EXCLUSIVE MODE;
SET LOCAL search_path=pg_catalog,pg_temp;
DO $$ BEGIN
 IF EXISTS(TABLE retail_stream.baseline_run) OR EXISTS(TABLE retail_stream.outbox)
 OR EXISTS(TABLE retail_stream.baseline) OR EXISTS(TABLE retail_stream.facts)
 OR EXISTS(TABLE retail_stream.minute_totals) OR EXISTS(TABLE retail_stream.failures) THEN
   RAISE EXCEPTION 'Initial snapshot requires a fresh stream';
 END IF;
END $$;
INSERT INTO retail_stream.baseline SELECT 'orders.created',order_id::text,created_at,
 jsonb_build_object('status',status,'amount',total::text,'items',retail_stream.lines(items),'currency',currency)
 FROM public.customer_orders;
INSERT INTO retail_stream.baseline SELECT 'inventory.changed',product_id::text,now(),
 jsonb_build_object('stock',stock_quantity,'threshold',CASE WHEN catalog_metadata->>'low_stock_threshold' ~ '^[0-9]{1,9}$'
   THEN (catalog_metadata->>'low_stock_threshold')::int ELSE 5 END,'delta',0)
 FROM public.products;
INSERT INTO retail_stream.baseline SELECT 'payments.invoice_issued',order_id::text,issued_at,
 jsonb_build_object('amount',total::text,'currency',currency) FROM public.operational_invoices;
INSERT INTO retail_stream.baseline SELECT CASE kind WHEN 'payment' THEN 'payments.received' ELSE 'payments.refunded' END,
 request_id::text,recorded_at,jsonb_build_object('amount',amount::text,'currency',currency,'order_id',order_id::text)
 FROM public.operational_payment_events JOIN public.operational_invoices USING(order_id);
INSERT INTO retail_stream.baseline SELECT 'deliveries.created',order_id::text,now(),jsonb_build_object('status',status)
 FROM public.logistics_shipments;
INSERT INTO retail_stream.baseline SELECT 'orders.returned',order_id::text||':'||r.request_id::text,received_at,
 jsonb_build_object('items',retail_stream.lines(jsonb_build_array(to_jsonb(r))),'currency',o.currency)
 FROM public.order_returns r JOIN public.customer_orders o USING(order_id);
DO $$ BEGIN
 IF (SELECT count(*) FROM retail_stream.baseline) <>
    (SELECT count(*) FROM public.customer_orders)+(SELECT count(*) FROM public.products)
    +(SELECT count(*) FROM public.operational_invoices)+(SELECT count(*) FROM public.operational_payment_events)
    +(SELECT count(*) FROM public.logistics_shipments)+(SELECT count(*) FROM public.order_returns)
 THEN RAISE EXCEPTION 'Baseline source count mismatch'; END IF;
END $$;
INSERT INTO retail_stream.baseline_run(singleton) VALUES(true);
COMMIT;
