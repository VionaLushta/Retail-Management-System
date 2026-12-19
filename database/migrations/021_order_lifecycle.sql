BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.logistics_shipments DROP CONSTRAINT logistics_shipments_status_check;
ALTER TABLE public.logistics_shipments ADD CONSTRAINT logistics_shipments_status_check
 CHECK (status IN ('registered','ready','accepted','picked_up','in_transit','out_for_delivery','delivered','failed','rescheduled','returned'));

ALTER TABLE public.customer_orders ADD COLUMN status_history jsonb NOT NULL DEFAULT '[]';
GRANT SELECT(status_history) ON public.customer_orders TO retail_account_writer;
CREATE OR REPLACE FUNCTION public.note_order_stage() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.status IS DISTINCT FROM OLD.status THEN
  NEW.tracking_stages := OLD.tracking_stages || jsonb_build_object(NEW.status,statement_timestamp());
  NEW.status_history := OLD.status_history || jsonb_build_array(jsonb_build_object(
    'previous_status',OLD.status,'status',NEW.status,'at',statement_timestamp(),
    'actor_id',nullif(current_setting('retail.order_actor',true),''),
    'reason',nullif(current_setting('retail.order_reason',true),'')));
 END IF;
 RETURN NEW;
END;
$$;
GRANT SELECT(order_id,product_id,quantity,received_at,actor_id,restock)
 ON public.order_returns TO retail_account_writer;
CREATE INDEX customer_orders_lifecycle_date ON public.customer_orders(created_at DESC,order_id DESC);
COMMIT;
