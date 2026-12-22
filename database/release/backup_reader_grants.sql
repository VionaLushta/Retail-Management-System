-- DBA review only. Run while connected to retail_management_db.
-- First provision the dedicated login through the approved secret manager.
-- This script neither changes nor grants access to retail_api_runtime.
BEGIN;
DO $check$
BEGIN
    IF current_database() <> 'retail_management_db' THEN
        RAISE EXCEPTION 'Unexpected database for backup grants';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='retail_backup_reader'
        AND rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication
                                OR rolbypassrls OR rolinherit))
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=
                   (SELECT oid FROM pg_roles WHERE rolname='retail_backup_reader')) THEN
        RAISE EXCEPTION 'Dedicated unprivileged backup login required';
    END IF;
END;
$check$;
GRANT CONNECT ON DATABASE retail_management_db TO retail_backup_reader;
GRANT USAGE ON SCHEMA public TO retail_backup_reader;
GRANT SELECT ON TABLE
    public.customers, public.invoice_items, public.invoices, public.payment_documents,
    public.payments, public.products, public.retail_import, public.users
TO retail_backup_reader;
GRANT SELECT ON SEQUENCE
    public.customers_customer_id_seq,
    public.invoice_items_invoice_item_id_seq,
    public.invoices_invoice_id_seq,
    public.payment_documents_document_id_seq,
    public.payments_payment_id_seq,
    public.products_product_id_seq,
    public.retail_import_source_row_number_seq,
    public.users_user_id_seq
TO retail_backup_reader;
ALTER ROLE retail_backup_reader IN DATABASE retail_management_db SET default_transaction_read_only=on;
COMMIT;
