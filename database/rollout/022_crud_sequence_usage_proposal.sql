-- Proposed owner-only correction after 008 and 009. Apply only with an approved branch guard.
BEGIN;
DO $guard$
BEGIN
 IF current_database() IS DISTINCT FROM 'neondb'
 OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'REPLACE_WITH_APPROVED_BRANCH_ID'
 THEN RAISE EXCEPTION 'Wrong or unconfigured target branch'; END IF;
 IF pg_get_serial_sequence('public.products','product_id') IS DISTINCT FROM 'public.products_product_id_seq'
 OR pg_get_serial_sequence('public.customers','customer_id') IS DISTINCT FROM 'public.customers_customer_id_seq'
 OR NOT has_column_privilege('retail_account_writer','public.products','stock_code','INSERT')
 OR NOT has_column_privilege('retail_account_writer','public.customers','source_customer_id','INSERT')
 THEN RAISE EXCEPTION 'Unexpected CRUD schema/grants'; END IF;
END;
$guard$;
GRANT USAGE ON SEQUENCE public.products_product_id_seq, public.customers_customer_id_seq TO retail_account_writer;
DO $verify$
BEGIN
 IF NOT has_sequence_privilege('retail_account_writer','public.products_product_id_seq','USAGE')
 OR NOT has_sequence_privilege('retail_account_writer','public.customers_customer_id_seq','USAGE')
 OR has_sequence_privilege('retail_api_readonly','public.products_product_id_seq','SELECT,USAGE,UPDATE')
 OR has_sequence_privilege('retail_api_readonly','public.customers_customer_id_seq','SELECT,USAGE,UPDATE')
 THEN RAISE EXCEPTION 'Unexpected sequence privileges'; END IF;
END;
$verify$;
COMMIT;
SELECT has_sequence_privilege('retail_account_writer','public.products_product_id_seq','USAGE') AS product_sequence_ready,
 has_sequence_privilege('retail_account_writer','public.customers_customer_id_seq','USAGE') AS customer_sequence_ready;
