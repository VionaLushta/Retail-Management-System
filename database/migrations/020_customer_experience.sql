BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.users ADD COLUMN notification_preferences jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(notification_preferences)='object');
GRANT UPDATE(notification_preferences) ON public.users TO retail_account_writer;
CREATE TABLE public.customer_wishlist (
 user_id bigint REFERENCES public.users ON DELETE CASCADE,
 product_id bigint REFERENCES public.products ON DELETE CASCADE,
 saved_price numeric(18,6),
 PRIMARY KEY(user_id,product_id)
);
REVOKE ALL ON public.customer_wishlist FROM PUBLIC;
GRANT SELECT, DELETE ON public.customer_wishlist TO retail_account_writer;
GRANT INSERT(user_id,product_id,saved_price) ON public.customer_wishlist TO retail_account_writer;

ALTER TABLE public.customer_orders ADD COLUMN tracking_stages jsonb NOT NULL DEFAULT '{}';
GRANT SELECT(tracking_stages) ON public.customer_orders TO retail_account_writer;
CREATE FUNCTION public.note_order_stage() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.status IS DISTINCT FROM OLD.status THEN
  NEW.tracking_stages = OLD.tracking_stages || jsonb_build_object(NEW.status,statement_timestamp());
 END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.note_order_stage() FROM PUBLIC;
CREATE TRIGGER note_order_stage BEFORE UPDATE OF status ON public.customer_orders
FOR EACH ROW EXECUTE FUNCTION public.note_order_stage();

ALTER TABLE public.logistics_shipments
 ADD COLUMN estimated_delivery_at timestamptz,
 ADD COLUMN shared_location jsonb CHECK (shared_location IS NULL OR jsonb_typeof(shared_location)='object'),
 ADD COLUMN shared_at timestamptz;
GRANT SELECT(estimated_delivery_at,shared_location,shared_at),
 UPDATE(estimated_delivery_at,shared_location,shared_at)
ON public.logistics_shipments TO retail_account_writer;
CREATE FUNCTION public.clear_shipment_location() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.assigned_user_id IS DISTINCT FROM OLD.assigned_user_id OR
    NEW.status NOT IN ('in_transit','out_for_delivery') THEN
  NEW.shared_location=NULL;
  NEW.shared_at=NULL;
 END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.clear_shipment_location() FROM PUBLIC;
CREATE TRIGGER clear_shipment_location BEFORE UPDATE OF status,assigned_user_id ON public.logistics_shipments
FOR EACH ROW EXECUTE FUNCTION public.clear_shipment_location();
ALTER TABLE public.communication_notifications DROP CONSTRAINT communication_notifications_category_check;
ALTER TABLE public.communication_notifications ADD CONSTRAINT communication_notifications_category_check
 CHECK (category IN ('message','support','order','delivery','payment','promotion'));
CREATE INDEX customer_wishlist_product_idx ON public.customer_wishlist(product_id,user_id);

CREATE FUNCTION public.notify_wishlist_promotion() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 at_time timestamptz := statement_timestamp();
 regular_price numeric;
 sale_price numeric;
BEGIN
 IF NEW.promotion_kind IS NULL OR NOT NEW.is_active OR
    NOT coalesce((NEW.catalog_metadata->>'promotion_enabled')::boolean,true) OR
    NEW.promotion_starts_at > at_time OR NEW.promotion_ends_at <= at_time THEN
  RETURN NEW;
 END IF;
 regular_price := CASE WHEN (NEW.catalog_metadata->>'price_starts_at')::timestamptz <= at_time
   THEN (NEW.catalog_metadata->>'scheduled_price')::numeric ELSE NEW.unit_price END;
 sale_price := greatest(0.01, CASE NEW.promotion_kind
   WHEN 'percent' THEN round(regular_price*(100-NEW.promotion_value)/100,2)
   WHEN 'fixed' THEN regular_price-NEW.promotion_value
   ELSE NEW.promotion_value END);
 IF sale_price < regular_price THEN
  INSERT INTO public.communication_notifications(recipient_id,event_key,recipient_role,category,title)
  SELECT u.user_id, 'promotion:' || NEW.product_id || ':' || extract(epoch FROM at_time),
         u.role, 'promotion', 'A saved product is now on promotion'
  FROM public.customer_wishlist AS w JOIN public.users AS u USING(user_id)
  WHERE w.product_id=NEW.product_id AND u.role='customer' AND u.is_active
    AND u.notification_preferences->>'promotion'='true'
    AND coalesce(u.notification_preferences->>'in_app','true')='true'
  ON CONFLICT (recipient_id,event_key) DO NOTHING;
 END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.notify_wishlist_promotion() FROM PUBLIC;
CREATE TRIGGER notify_wishlist_promotion
AFTER UPDATE OF promotion_kind,promotion_value,promotion_starts_at,promotion_ends_at,catalog_metadata ON public.products
FOR EACH ROW WHEN (
 (NEW.promotion_kind,NEW.promotion_value,NEW.promotion_starts_at,NEW.promotion_ends_at,
  NEW.catalog_metadata->>'promotion_enabled')
 IS DISTINCT FROM
 (OLD.promotion_kind,OLD.promotion_value,OLD.promotion_starts_at,OLD.promotion_ends_at,
  OLD.catalog_metadata->>'promotion_enabled')
) EXECUTE FUNCTION public.notify_wishlist_promotion();
COMMIT;
