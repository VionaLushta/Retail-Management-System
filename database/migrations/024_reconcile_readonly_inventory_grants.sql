-- Correct legacy inventory read grants without rewriting migration 017 history.
-- Run as the approved database owner on a verified development branch.
BEGIN;
SET LOCAL lock_timeout = '5s';
REVOKE SELECT ON public.inventory_adjustments FROM retail_api_readonly;
REVOKE SELECT (administrator,administrator_id,reason,request_hash,request_id)
    ON public.inventory_adjustments FROM retail_api_readonly;
GRANT SELECT (adjustment_id,product_id,stock_code,description,previous_quantity,
    new_quantity,changed_at,operation,previous_operational_status,new_operational_status)
    ON public.inventory_adjustments TO retail_api_readonly;
GRANT USAGE ON SEQUENCE public.inventory_adjustments_adjustment_id_seq TO retail_account_writer;
COMMIT;
