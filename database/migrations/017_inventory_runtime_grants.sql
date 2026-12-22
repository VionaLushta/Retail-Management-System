-- Both inventory profiles, after the PR ledger or the main 016 bridge.
BEGIN;
SET LOCAL lock_timeout='5s';
REVOKE SELECT ON public.inventory_adjustments FROM retail_api_readonly;
GRANT SELECT (adjustment_id,product_id,stock_code,description,previous_quantity,
    new_quantity,changed_at,operation,previous_operational_status,new_operational_status)
    ON public.inventory_adjustments TO retail_api_readonly;
-- Manual operations insert audit entries and need the identity generator.
GRANT USAGE ON SEQUENCE public.inventory_adjustments_adjustment_id_seq TO retail_account_writer;
COMMIT;
