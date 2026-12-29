-- Read-only inspection for the database owner. No business data or credentials.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL statement_timeout = '8s';
SELECT current_setting('server_version') AS version, current_setting('transaction_read_only') AS readonly;
SELECT n.nspname, c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname IN ('public','retail_stream') AND c.relkind IN ('r','p','m','v') ORDER BY 1,2;
SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='public'
 AND table_name IN ('users','products','customer_orders','logistics_shipments','operational_invoices','operational_payment_events')
 ORDER BY 1,2;
SELECT rolname,rolcanlogin,rolinherit,rolcreatedb,rolcreaterole,rolsuper,rolreplication,rolbypassrls,
 has_database_privilege(oid,current_database(),'CREATE,TEMP') AS create_or_temp,
 EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid) AS memberships
 FROM pg_roles r WHERE rolname IN ('retail_publisher','retail_consumer','retail_stream_reader');
SELECT c.relname,t.tgname,t.tgenabled FROM pg_trigger t JOIN pg_class c ON t.tgrelid=c.oid
 WHERE t.tgname LIKE 'stream_%' ORDER BY 1;
SELECT c.relname,i.indisvalid,i.indisready,pg_get_indexdef(c.oid)
 FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid WHERE c.relnamespace=to_regnamespace('retail_stream');
SELECT grantee,table_name,privilege_type FROM information_schema.table_privileges
 WHERE table_schema='retail_stream' ORDER BY 1,2,3;
SELECT grantee,table_name,column_name FROM information_schema.column_privileges
 WHERE table_schema='retail_stream' AND privilege_type='UPDATE' ORDER BY 1,2,3;
SELECT r.rolname,n.nspname,c.relname FROM pg_roles r CROSS JOIN pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE r.rolname IN ('retail_publisher','retail_consumer','retail_stream_reader')
 AND n.nspname='public' AND c.relkind IN ('r','v','m','p')
 AND (has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES') OR
      has_table_privilege(r.oid,c.oid,'DELETE,TRUNCATE,TRIGGER'));
SELECT p.proname,pg_get_userbyid(p.proowner) owner,p.prosecdef,p.proconfig,p.proacl FROM pg_proc p WHERE pronamespace=to_regnamespace('retail_stream');
-- Distinguish the two independent histories even where migration IDs overlap.
SELECT EXISTS (SELECT FROM pg_attribute WHERE attrelid=to_regclass('public.users')
               AND attname='account_status' AND NOT attisdropped) AS onboarding_021,
       EXISTS (SELECT FROM pg_attribute WHERE attrelid=to_regclass('public.customer_orders')
               AND attname='status_history' AND NOT attisdropped) AS lifecycle_021,
       to_regclass('retail_stream.baseline_run') AS stream_022,
       to_regclass('retail_stream.stream_outbox_recent') AS outbox_023,
       to_regclass('retail_stream.stream_processed_recent') AS facts_023,
       EXISTS (SELECT FROM pg_constraint WHERE conrelid=to_regclass('public.customer_orders')
               AND conname='customer_orders_cancelled_stock_released' AND convalidated) AS cancellation_guard;
SELECT convalidated, pg_get_constraintdef(oid) FROM pg_constraint
 WHERE conrelid=to_regclass('public.logistics_shipments') AND conname='logistics_shipments_status_check';
COMMIT;
