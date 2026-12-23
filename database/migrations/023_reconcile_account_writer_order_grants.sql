-- Reconcile legacy PR2 order-column grants with the current order lifecycle.
-- Run as the approved database owner on the development branch after backup.
-- The application writes customer_orders.status; it does not write these legacy fields.
BEGIN;
DO $$
DECLARE
    legacy_columns text;
BEGIN
    SELECT string_agg(format('%I', column_name), ', ' ORDER BY ordinal_position)
      INTO legacy_columns
      FROM information_schema.columns
     WHERE table_schema = 'public'
       AND table_name = 'customer_orders'
       AND column_name IN ('tracking_id', 'dispatch_state');
    IF legacy_columns IS NOT NULL THEN
        EXECUTE format('REVOKE UPDATE (%s) ON public.customer_orders FROM retail_account_writer', legacy_columns);
    END IF;
END
$$;
COMMIT;
