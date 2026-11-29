-- Run as the database owner on the approved target after deploying the updated runtime checks.
BEGIN;
GRANT SELECT (status) ON public.customer_orders TO retail_api_readonly;
COMMIT;
