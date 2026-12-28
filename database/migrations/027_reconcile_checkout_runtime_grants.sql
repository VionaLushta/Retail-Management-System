-- Restore only the column-level SELECT grants missing from checkout runtime.
-- Apply as a database owner in the isolated retail-development branch.
BEGIN;

DO $$
BEGIN
    IF current_database() <> 'neondb'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-wild-bread-ba82ry1g' THEN
        RAISE EXCEPTION 'Checkout grants may only be applied to the isolated retail-development branch.';
    END IF;
END
$$;

GRANT SELECT (product_id) ON public.products TO retail_account_writer;
GRANT SELECT (user_id, request_id, payment_method)
    ON public.customer_orders TO retail_api_readonly;

DO $$
BEGIN
    IF NOT has_column_privilege('retail_account_writer', 'public.products', 'product_id', 'SELECT') THEN
        RAISE EXCEPTION 'Checkout writer product_id read privilege is missing.';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM unnest(ARRAY['user_id', 'request_id', 'payment_method']) AS required(column_name)
        WHERE NOT has_column_privilege('retail_api_readonly', 'public.customer_orders',
                                       required.column_name, 'SELECT')
    ) THEN
        RAISE EXCEPTION 'Customer order history read privileges are missing.';
    END IF;
END
$$;

COMMIT;
