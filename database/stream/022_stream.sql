-- Run as the migration owner, once, after checking source compatibility (see docs/KAFKA.md). No application grants on source tables.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path=pg_catalog,pg_temp;
DO $preflight$
DECLARE bad text;
BEGIN
 IF to_regnamespace('retail_stream') IS NOT NULL THEN
   RAISE EXCEPTION 'Stream already present. Inspect before installation.';
 END IF;
 WITH required(tbl,col,expected) AS (VALUES
    ('customer_orders','order_id','bigint'),
    ('customer_orders','user_id','bigint'),
    ('customer_orders','status','text'),
    ('customer_orders','currency','text'),
    ('customer_orders','total','numeric(18,2)'),
    ('customer_orders','items','jsonb'),
    ('customer_orders','created_at','timestamp with time zone'),
    ('products','product_id','bigint'),
    ('products','stock_quantity','bigint'),
    ('products','stock_updated_at','timestamp with time zone'),
    ('products','inventory_version','bigint'),
    ('products','inventory_order_reserved','bigint'),
    ('products','catalog_metadata','jsonb'),
    ('products','unit_price','numeric(12,2)'),
    ('products','unit_price_eur','numeric(12,2)'),
    ('products','promotion_kind','text'),
    ('products','promotion_value','numeric(12,2)'),
    ('products','promotion_starts_at','timestamp with time zone'),
    ('products','promotion_ends_at','timestamp with time zone'),
    ('operational_invoices','order_id','bigint'),
    ('operational_invoices','currency','text'),
    ('operational_invoices','total','numeric(18,2)'),
    ('operational_invoices','issued_at','timestamp with time zone'),
    ('operational_payment_events','order_id','bigint'),
    ('operational_payment_events','request_id','uuid'),
    ('operational_payment_events','kind','text'),
    ('operational_payment_events','amount','numeric(18,2)'),
    ('operational_payment_events','recorded_at','timestamp with time zone'),
    ('logistics_shipments','order_id','bigint'),
    ('logistics_shipments','assigned_user_id','bigint'),
    ('logistics_shipments','status','text'),
    ('communication_notifications','recipient_id','bigint'),
    ('order_returns','order_id','bigint'),
    ('order_returns','request_id','uuid'),
    ('order_returns','product_id','bigint'),
    ('order_returns','quantity','integer'),
    ('order_returns','received_at','timestamp with time zone')
), inspected AS (
 SELECT r.*,format_type(a.atttypid,a.atttypmod) actual,a.attnotnull,
        c.relkind,c.relrowsecurity,c.relispartition,
        has_table_privilege(c.oid,'TRIGGER') can_attach,
        has_table_privilege(c.oid,'SELECT') can_read
 FROM required r LEFT JOIN pg_class c ON c.relnamespace='public'::regnamespace AND c.relname=r.tbl
 LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=r.col AND a.attnum>0 AND NOT a.attisdropped
)
 SELECT string_agg(tbl||'.'||col,', ' ORDER BY tbl,col) INTO bad FROM inspected
 WHERE actual IS DISTINCT FROM expected OR relkind IS DISTINCT FROM 'r'
    OR relrowsecurity OR relispartition OR NOT can_attach OR NOT can_read;
 IF bad IS NOT NULL THEN
   RAISE EXCEPTION 'Stream source mismatch, RLS or missing owner rights: %',bad;
 END IF;
 IF EXISTS (WITH expected_keys(tbl,cols) AS (VALUES
 ('customer_orders','order_id'),('products','product_id'),('logistics_shipments','order_id'),
 ('operational_invoices','order_id'),('operational_payment_events','request_id'),
 ('order_returns','order_id,request_id'))
 SELECT tbl,cols FROM expected_keys k WHERE NOT EXISTS (
   SELECT FROM pg_constraint c WHERE c.conrelid=to_regclass('public.'||tbl)
   AND c.contype='p' AND c.convalidated AND NOT c.condeferrable
   AND (SELECT string_agg(a.attname,',' ORDER BY u.ord) FROM unnest(c.conkey) WITH ORDINALITY u(num,ord)
        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=u.num)=k.cols)) THEN
   RAISE EXCEPTION 'Source primary key mismatch';
 END IF;
 IF EXISTS (SELECT FROM (VALUES
 ('customer_orders','stream_order'),('products','stream_product'),
 ('operational_invoices','stream_invoice'),('operational_payment_events','stream_payment'),
 ('logistics_shipments','stream_delivery'),('communication_notifications','stream_notice'),
 ('order_returns','stream_return')) AS target(tbl,proposed)
   JOIN pg_trigger t ON t.tgrelid=to_regclass('public.'||tbl) AND t.tgname=proposed) THEN
   RAISE EXCEPTION 'Stream trigger name collision. Existing triggers must be preserved.';
 END IF;
 IF EXISTS (SELECT FROM (SELECT 'customer_orders.items' issue,count(*) invalid FROM public.customer_orders o
 WHERE CASE WHEN jsonb_typeof(items)='array' THEN jsonb_array_length(items)=0 OR EXISTS (
   SELECT FROM jsonb_array_elements(items) AS x(v)
   WHERE jsonb_typeof(v->'product_id') IS DISTINCT FROM 'number'
      OR jsonb_typeof(v->'quantity') IS DISTINCT FROM 'number'
      OR v->>'product_id' !~ '^[1-9][0-9]*$' OR v->>'quantity' !~ '^[1-9][0-9]*$'
      OR NOT pg_input_is_valid(v->>'product_id','bigint') OR NOT pg_input_is_valid(v->>'quantity','integer')
 ) ELSE true END
UNION ALL SELECT 'products.catalog_metadata / stock',count(*) FROM public.products
 WHERE stock_quantity IS NULL OR stock_quantity<0 OR (catalog_metadata IS NOT NULL AND
 (jsonb_typeof(catalog_metadata)<>'object' OR (catalog_metadata ? 'low_stock_threshold'
 AND coalesce(catalog_metadata->>'low_stock_threshold','') !~ '^[0-9]{1,9}$')))
UNION ALL SELECT 'customer_orders values',count(*) FROM public.customer_orders
 WHERE created_at IS NULL OR currency IS NULL OR currency NOT IN ('GBP','EUR') OR total IS NULL OR total<=0
 OR status IS NULL OR status NOT IN ('pending','confirmed','processing','shipped','delivered','cancelled')
UNION ALL SELECT 'invoice values',count(*) FROM public.operational_invoices
 WHERE issued_at IS NULL OR currency IS NULL OR currency NOT IN ('GBP','EUR') OR total IS NULL OR total<=0
UNION ALL SELECT 'payment values or missing invoice',count(*) FROM public.operational_payment_events e
 LEFT JOIN public.operational_invoices i USING(order_id)
 WHERE i.order_id IS NULL OR e.kind IS NULL OR e.kind NOT IN ('payment','refund') OR e.amount IS NULL
 OR e.amount<=0 OR e.recorded_at IS NULL OR e.request_id IS NULL
UNION ALL SELECT 'return values or missing order',count(*) FROM public.order_returns r
 LEFT JOIN public.customer_orders o USING(order_id)
 WHERE o.order_id IS NULL OR r.product_id IS NULL OR r.product_id<=0 OR r.quantity IS NULL OR r.quantity<=0
 OR r.received_at IS NULL OR r.request_id IS NULL
UNION ALL SELECT 'shipment status',count(*) FROM public.logistics_shipments
 WHERE status IS NULL OR status NOT IN ('registered','ready','accepted','rescheduled','picked_up','in_transit','out_for_delivery','delivered','failed','returned')) checks WHERE invalid>0) THEN
   RAISE EXCEPTION 'Invalid historical data. Inspect database/stream_preflight.sql.';
 END IF;
END $preflight$;
CREATE SCHEMA retail_stream;
REVOKE ALL ON SCHEMA retail_stream FROM PUBLIC;

CREATE TABLE retail_stream.outbox (
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
 kind text NOT NULL, entity text NOT NULL, entity_id text NOT NULL,
 occurred timestamptz NOT NULL DEFAULT clock_timestamp(),
 correlation uuid NOT NULL, payload jsonb NOT NULL,
 recipient bigint, courier bigint,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','retry','published','failed')),
 attempts int NOT NULL DEFAULT 0 CHECK(attempts>=0), due timestamptz NOT NULL DEFAULT now(), published timestamptz
);
CREATE INDEX ready ON retail_stream.outbox(due,seq) WHERE state IN ('pending','retry');
CREATE INDEX ordering ON retail_stream.outbox(entity,entity_id,seq) WHERE state IN ('pending','retry');
CREATE TABLE retail_stream.facts (
 id uuid PRIMARY KEY, seq bigint NOT NULL UNIQUE, kind text NOT NULL, topic text NOT NULL,
 entity_id text NOT NULL, occurred timestamptz NOT NULL, payload jsonb NOT NULL,
 processed timestamptz NOT NULL DEFAULT clock_timestamp(), duration_ms numeric NOT NULL,
 latency_ms numeric NOT NULL, partition_no int NOT NULL, kafka_offset bigint NOT NULL
);
CREATE INDEX facts_time ON retail_stream.facts(occurred DESC);
CREATE INDEX facts_latest ON retail_stream.facts(topic,entity_id,seq DESC);
CREATE TABLE retail_stream.minute_totals (
 bucket timestamptz NOT NULL, kind text NOT NULL, currency text NOT NULL,
 events bigint NOT NULL, net numeric(30,2) NOT NULL, units bigint NOT NULL,
 PRIMARY KEY(bucket,kind,currency)
);
CREATE TABLE retail_stream.health (worker text PRIMARY KEY, updated timestamptz NOT NULL, broker boolean, lag bigint);
CREATE TABLE retail_stream.failures (topic text, part int, pos bigint, failed timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(topic,part,pos));
CREATE TABLE retail_stream.baseline (kind text, entity_id text, occurred timestamptz NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY(kind,entity_id));
CREATE TABLE retail_stream.baseline_run (singleton boolean PRIMARY KEY CHECK(singleton), captured_at timestamptz NOT NULL DEFAULT clock_timestamp());
REVOKE ALL ON ALL TABLES IN SCHEMA retail_stream FROM PUBLIC;
CREATE VIEW retail_stream.history AS
 SELECT kind,entity_id,occurred,payload,seq FROM retail_stream.facts
 UNION ALL SELECT kind,entity_id,occurred,payload,0::bigint FROM retail_stream.baseline;

REVOKE ALL ON retail_stream.history FROM PUBLIC;
CREATE FUNCTION retail_stream.lines(items jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
 SELECT coalesce(jsonb_agg(jsonb_build_object('product_id',v->'product_id','quantity',v->'quantity')),'[]')
 FROM jsonb_array_elements(items) v
$$;

CREATE FUNCTION retail_stream.capture() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,retail_stream,pg_temp AS $$
DECLARE
 n jsonb:=to_jsonb(NEW); prev jsonb:=to_jsonb(OLD);
 oid_key text:=n->>'order_id'; eid text:=oid_key; entity_name text:='order';
 owner_id bigint; driver bigint; kinds text[]:='{}'; k text;
 body jsonb:='{}'; qty bigint; before_qty bigint; threshold bigint; old_threshold bigint;
 corr uuid:=md5(current_database()||':'||pg_current_xact_id()::text)::uuid;
BEGIN
 IF TG_TABLE_NAME='products' THEN
   eid:=n->>'product_id'; entity_name:='product';
   qty:=NEW.stock_quantity; before_qty:=(prev->>'stock_quantity')::bigint;
   threshold:=CASE WHEN n#>>'{catalog_metadata,low_stock_threshold}' ~ '^[0-9]{1,9}$'
     THEN (n#>>'{catalog_metadata,low_stock_threshold}')::bigint ELSE 5 END;
   old_threshold:=CASE WHEN prev#>>'{catalog_metadata,low_stock_threshold}' ~ '^[0-9]{1,9}$'
     THEN (prev#>>'{catalog_metadata,low_stock_threshold}')::bigint ELSE 5 END;
   IF TG_OP='INSERT' THEN kinds:=ARRAY['products.created'];
   ELSIF n IS DISTINCT FROM prev THEN
     -- A reservation accompanying a stock movement is not a second catalog edit.
     IF (qty IS NOT DISTINCT FROM before_qty AND n->'inventory_order_reserved' IS DISTINCT FROM prev->'inventory_order_reserved')
     OR n - ARRAY['stock_quantity','stock_updated_at','inventory_version','inventory_order_reserved'] IS DISTINCT FROM prev - ARRAY['stock_quantity','stock_updated_at','inventory_version','inventory_order_reserved']
     THEN kinds:=ARRAY['products.updated']; END IF;
     IF (n->'unit_price',n->'unit_price_eur',n->'promotion_kind',n->'promotion_value',n->'promotion_starts_at',n->'promotion_ends_at')
       IS DISTINCT FROM (prev->'unit_price',prev->'unit_price_eur',prev->'promotion_kind',prev->'promotion_value',prev->'promotion_starts_at',prev->'promotion_ends_at')
     THEN kinds:=array_append(kinds,'products.price_changed'); END IF;
   END IF;
   IF qty IS DISTINCT FROM before_qty OR threshold<>old_threshold THEN
     kinds:=array_append(kinds,'inventory.changed');
     IF qty=0 AND before_qty IS DISTINCT FROM 0 THEN kinds:=array_append(kinds,'inventory.out'); END IF;
     IF qty>0 AND before_qty=0 THEN kinds:=array_append(kinds,'inventory.restocked'); END IF;
     IF qty BETWEEN 1 AND threshold AND (before_qty IS NULL OR before_qty NOT BETWEEN 1 AND old_threshold)
       THEN kinds:=array_append(kinds,'inventory.low'); END IF;
   END IF;
 ELSIF TG_TABLE_NAME='communication_notifications' THEN
   owner_id:=NEW.recipient_id; eid:=gen_random_uuid()::text; entity_name:='notification';
   kinds:=ARRAY['notifications.created'];
 ELSE
   SELECT user_id INTO owner_id FROM public.customer_orders WHERE order_id=oid_key::bigint;
   SELECT assigned_user_id INTO driver FROM public.logistics_shipments WHERE order_id=oid_key::bigint;
   IF TG_TABLE_NAME='customer_orders' THEN
     IF TG_OP='INSERT' THEN kinds:=ARRAY['orders.created'];
     ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
       kinds:=ARRAY[CASE NEW.status WHEN 'confirmed' THEN 'orders.confirmed'
          WHEN 'cancelled' THEN 'orders.cancelled' ELSE 'orders.status_changed' END];
     END IF;
     body:=jsonb_build_object('currency',NEW.currency,'amount',NEW.total::text,'status',NEW.status,'items',retail_stream.lines(NEW.items));
   ELSIF TG_TABLE_NAME='order_returns' THEN
     kinds:=ARRAY['orders.returned'];
     SELECT jsonb_build_object('currency',currency,'amount','0','status',status,'items',retail_stream.lines(jsonb_build_array(n)))
       INTO body FROM public.customer_orders WHERE order_id=NEW.order_id;
   ELSIF TG_TABLE_NAME='operational_invoices' THEN
     kinds:=ARRAY['payments.invoice_issued'];
     body:=jsonb_build_object('currency',NEW.currency,'amount',NEW.total::text);
   ELSIF TG_TABLE_NAME='logistics_shipments' THEN
     IF TG_OP='INSERT' THEN kinds:=ARRAY['deliveries.created'];
     ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
       kinds:=ARRAY[CASE WHEN NEW.status='delivered' THEN 'deliveries.completed' ELSE 'deliveries.changed' END];
     END IF;
     IF NEW.assigned_user_id IS DISTINCT FROM (prev->>'assigned_user_id')::bigint THEN
       kinds:=array_append(kinds,CASE WHEN NEW.assigned_user_id IS NULL THEN 'deliveries.unassigned' ELSE 'deliveries.assigned' END);
     END IF;
     body:=jsonb_build_object('status',NEW.status);
   END IF;
 END IF;
 FOREACH k IN ARRAY kinds LOOP
   IF k LIKE 'inventory.%' THEN body:=jsonb_build_object('stock',qty,'threshold',threshold,'delta',qty-coalesce(before_qty,qty)); END IF;
   INSERT INTO retail_stream.outbox(kind,entity,entity_id,correlation,payload,recipient,courier)
     VALUES(k,entity_name,eid,corr,body,owner_id,driver);
 END LOOP;
 RETURN NEW;
END $$;
-- statement_payments is PostgreSQL's transition relation, scoped to this INSERT.
-- Existing business writers serialize by order. Emit receipts first, then net changes.
CREATE FUNCTION retail_stream.capture_payments() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,retail_stream,pg_temp AS $payments$
DECLARE corr uuid:=md5(current_database()||':'||pg_current_xact_id()::text)::uuid;
BEGIN
 INSERT INTO retail_stream.outbox(kind,entity,entity_id,correlation,payload,recipient,courier)
 SELECT CASE e.kind WHEN 'payment' THEN 'payments.received' ELSE 'payments.refunded' END,
   'order',e.order_id::text,corr,jsonb_build_object('currency',i.currency,'amount',e.amount::text),
   o.user_id,s.assigned_user_id
 FROM statement_payments e
 JOIN public.operational_invoices i USING(order_id)
 JOIN public.customer_orders o USING(order_id)
 LEFT JOIN public.logistics_shipments s USING(order_id)
 ORDER BY e.order_id,e.recorded_at,e.request_id;

 WITH changes AS (
   SELECT order_id,sum(CASE kind WHEN 'payment' THEN amount ELSE -amount END) delta
   FROM statement_payments GROUP BY order_id
 ), balances AS (
   SELECT e.order_id,c.delta,sum(CASE e.kind WHEN 'payment' THEN e.amount ELSE -e.amount END) paid
   FROM changes c JOIN public.operational_payment_events e USING(order_id)
   GROUP BY e.order_id,c.delta
 )
 INSERT INTO retail_stream.outbox(kind,entity,entity_id,correlation,payload,recipient,courier)
 SELECT 'payments.status_changed','order',b.order_id::text,corr,
   jsonb_build_object('status',CASE WHEN paid>=i.total THEN 'paid' WHEN paid>0 THEN 'partial' ELSE 'refunded' END),
   o.user_id,s.assigned_user_id
 FROM balances b JOIN public.operational_invoices i USING(order_id)
 JOIN public.customer_orders o USING(order_id)
 LEFT JOIN public.logistics_shipments s USING(order_id)
 WHERE (paid>=i.total,paid>0) IS DISTINCT FROM (paid-delta>=i.total,paid-delta>0);
 RETURN NULL;
END $payments$;
REVOKE ALL ON FUNCTION retail_stream.capture_payments(),retail_stream.capture(),retail_stream.lines(jsonb) FROM PUBLIC;
DO $acl$
BEGIN
 IF EXISTS (
   SELECT FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
   WHERE p.pronamespace='retail_stream'::regnamespace AND a.grantee<>p.proowner
 ) OR EXISTS (
   SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
   WHERE n.nspname='retail_stream' AND a.privilege_type='CREATE' AND a.grantee<>n.nspowner
 ) THEN RAISE EXCEPTION 'Unexpected stream function or schema grants. Review owner default privileges.'; END IF;
END $acl$;
CREATE TRIGGER stream_order AFTER INSERT OR UPDATE OF status ON public.customer_orders FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
CREATE TRIGGER stream_product AFTER INSERT OR UPDATE ON public.products FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
CREATE TRIGGER stream_invoice AFTER INSERT ON public.operational_invoices FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
CREATE TRIGGER stream_payment AFTER INSERT ON public.operational_payment_events
 REFERENCING NEW TABLE AS statement_payments FOR EACH STATEMENT EXECUTE FUNCTION retail_stream.capture_payments();
CREATE TRIGGER stream_delivery AFTER INSERT OR UPDATE ON public.logistics_shipments FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
CREATE TRIGGER stream_notice AFTER INSERT ON public.communication_notifications FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
CREATE TRIGGER stream_return AFTER INSERT ON public.order_returns FOR EACH ROW EXECUTE FUNCTION retail_stream.capture();
COMMIT;
