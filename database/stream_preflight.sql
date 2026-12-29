-- Owner inspection only. Run sections independently in order. Never export customer rows.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
SELECT current_setting('server_version'),current_user,to_regnamespace('retail_stream') existing_stream,
 has_database_privilege(current_database(),'CREATE') can_create,
 to_regclass('public.users_email_ci_unique') onboarding_index;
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
SELECT *,CASE WHEN actual IS DISTINCT FROM expected OR relkind IS DISTINCT FROM 'r'
    OR relrowsecurity OR relispartition OR NOT can_attach OR NOT can_read THEN 'STOP' ELSE 'OK' END result
 FROM inspected ORDER BY tbl,col;

-- Missing primary keys. Expect no rows.
WITH expected_keys(tbl,cols) AS (VALUES
 ('customer_orders','order_id'),('products','product_id'),('logistics_shipments','order_id'),
 ('operational_invoices','order_id'),('operational_payment_events','request_id'),
 ('order_returns','order_id,request_id'))
 SELECT tbl,cols FROM expected_keys k WHERE NOT EXISTS (
   SELECT FROM pg_constraint c WHERE c.conrelid=to_regclass('public.'||tbl)
   AND c.contype='p' AND c.convalidated AND NOT c.condeferrable
   AND (SELECT string_agg(a.attname,',' ORDER BY u.ord) FROM unnest(c.conkey) WITH ORDINALITY u(num,ord)
        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=u.num)=k.cols);
-- Compare the ten named entries from the supplied inventory. Extra rows require DBA review.
WITH supplied(tbl,name) AS (VALUES
 ('customer_orders','consume_order_inventory'),('customer_orders','issue_operational_invoice'),
 ('customer_orders','note_order_stage'),('customer_orders','reserve_order_inventory'),
 ('customer_orders','restore_order_inventory'),('customer_orders','validate_eur_delivery_address'),
 ('logistics_shipments','clear_shipment_location'),('products','bump_inventory_version'),
 ('products','notify_wishlist_promotion'),('products','product_change_audit')),
 live AS (
 SELECT c.relname::text tbl,t.tgname::text name,t.tgenabled,p.oid::regprocedure handler
 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid
 WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal
 AND c.relname IN ('customer_orders','products','logistics_shipments'))
SELECT tbl,name,handler,CASE WHEN live.name IS NULL THEN 'MISSING'
 WHEN supplied.name IS NULL THEN 'UNLISTED' WHEN tgenabled NOT IN ('O','A') THEN 'CHECK ENABLEMENT'
 ELSE 'NAME MATCH ONLY' END result
FROM supplied FULL JOIN live USING(tbl,name) ORDER BY tbl,name;

-- All source triggers, including internal ones. Compare actual counts and definitions, not just names.
WITH targets(tbl,proposed) AS (VALUES
 ('customer_orders','stream_order'),('products','stream_product'),
 ('operational_invoices','stream_invoice'),('operational_payment_events','stream_payment'),
 ('logistics_shipments','stream_delivery'),('communication_notifications','stream_notice'),
 ('order_returns','stream_return'))
SELECT tbl,proposed,t.tgname,t.tgisinternal,t.tgenabled,t.tgname=proposed AS name_collision,
 pg_get_triggerdef(t.oid,true) AS definition,p.oid::regprocedure AS handler,
 pg_get_userbyid(p.proowner) owner,p.prosecdef,p.proconfig,
 CASE WHEN NOT t.tgisinternal THEN pg_get_functiondef(p.oid) END AS handler_definition,
 count(t.oid) FILTER (WHERE NOT t.tgisinternal) OVER (PARTITION BY tbl) AS user_triggers
FROM targets LEFT JOIN pg_trigger t ON t.tgrelid=to_regclass('public.'||tbl)
LEFT JOIN pg_proc p ON p.oid=t.tgfoid ORDER BY tbl,t.tgname;
WITH targets(tbl,proposed) AS (VALUES
 ('customer_orders','stream_order'),('products','stream_product'),
 ('operational_invoices','stream_invoice'),('operational_payment_events','stream_payment'),
 ('logistics_shipments','stream_delivery'),('communication_notifications','stream_notice'),
 ('order_returns','stream_return'))
SELECT tbl,conname,convalidated,pg_get_constraintdef(oid) FROM targets
 JOIN pg_constraint ON conrelid=to_regclass('public.'||tbl) ORDER BY tbl,conname;
-- Reconcile a potentially expanded trigger report using one catalog row per object.
WITH sources AS (
 SELECT c.relname,t.oid,t.tgisinternal,t.tgtype,t.tgfoid
 FROM pg_class c LEFT JOIN pg_trigger t ON t.tgrelid=c.oid
 WHERE c.relnamespace='public'::regnamespace AND c.relname IN
 ('customer_orders','products','logistics_shipments','operational_invoices',
  'operational_payment_events','communication_notifications','order_returns')
)
SELECT relname,count(oid) objects,count(oid) FILTER (WHERE tgisinternal) internal_objects,
 count(oid) FILTER (WHERE NOT tgisinternal) user_objects,
 count(DISTINCT tgfoid) FILTER (WHERE NOT tgisinternal) distinct_handlers,
 sum(((tgtype & 4)<>0)::int+((tgtype & 8)<>0)::int+((tgtype & 16)<>0)::int+
     ((tgtype & 32)<>0)::int) FILTER (WHERE NOT tgisinternal) user_event_rows
FROM sources GROUP BY relname ORDER BY relname;

-- Keep complete definitions private. OIDs are meaningful only within one database.
WITH handlers AS (
 SELECT DISTINCT t.tgfoid FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
 WHERE NOT t.tgisinternal AND c.relnamespace='public'::regnamespace AND c.relname IN
 ('customer_orders','products','logistics_shipments','operational_invoices',
  'operational_payment_events','communication_notifications','order_returns')
 UNION SELECT oid FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname='inventory_flags'
)
SELECT p.oid::regprocedure handler,r.rolname owner,r.rolsuper,r.rolcanlogin,r.rolcreaterole,r.rolbypassrls,
 p.prosecdef,p.proconfig,p.proacl,
 EXISTS (SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
         WHERE a.grantee=0 AND privilege_type='EXECUTE') public_execute,
 ARRAY(SELECT u.rolname FROM pg_roles u WHERE u.oid<>p.proowner AND NOT u.rolsuper
       AND has_function_privilege(u.oid,p.oid,'EXECUTE') ORDER BY 1) other_effective_execute,
 ARRAY(SELECT u.rolname FROM pg_roles u WHERE u.oid<>p.proowner AND NOT u.rolsuper
       AND pg_has_role(u.oid,p.proowner,'MEMBER') ORDER BY 1) owner_members,
 pg_get_functiondef(p.oid) definition
FROM handlers h JOIN pg_proc p ON p.oid=h.tgfoid JOIN pg_roles r ON r.oid=p.proowner
ORDER BY handler;
-- Roles able to introduce objects in public, or attach a trigger on a source.
SELECT u.rolname,has_schema_privilege(u.oid,'public','CREATE') public_create,
 has_database_privilege(u.oid,current_database(),'TEMP') temp_allowed,
 ARRAY(SELECT c.relname FROM pg_class c WHERE c.relnamespace='public'::regnamespace
   AND c.relname IN ('customer_orders','products','logistics_shipments','operational_invoices',
    'operational_payment_events','communication_notifications','order_returns')
   AND has_table_privilege(u.oid,c.oid,'TRIGGER') ORDER BY 1) trigger_targets
FROM pg_roles u WHERE NOT u.rolsuper AND u.rolname !~ '^pg_' ORDER BY 1;
COMMIT;

-- Only after the catalog above passes. Nonzero counts require investigation.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='60s';
SELECT 'customer_orders.items' issue,count(*) invalid FROM public.customer_orders o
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
 WHERE status IS NULL OR status NOT IN ('registered','ready','accepted','rescheduled','picked_up','in_transit','out_for_delivery','delivered','failed','returned');
COMMIT;
