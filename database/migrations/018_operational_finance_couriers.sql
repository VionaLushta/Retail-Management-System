-- Operational documents are separate from the imported GBP invoice tables.
BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE public.users DROP CONSTRAINT users_logistics_role_check;
ALTER TABLE public.users ADD CONSTRAINT users_release_role_check CHECK
 (role IN ('super_admin','supervisor','payment_admin','logistics_manager','customer','courier'));
ALTER TABLE public.logistics_shipments ADD COLUMN assigned_user_id bigint REFERENCES public.users(user_id);
CREATE INDEX logistics_shipments_assigned_idx ON public.logistics_shipments(assigned_user_id,order_id DESC);
GRANT UPDATE (assigned_user_id) ON public.logistics_shipments TO retail_account_writer;

ALTER TABLE public.products ADD COLUMN unit_price_eur numeric(12,2)
 CHECK (unit_price_eur>0 AND unit_price_eur<>'NaN'::numeric);
GRANT SELECT (unit_price_eur), UPDATE (unit_price_eur) ON public.products TO retail_account_writer;
ALTER TABLE public.customer_orders ADD COLUMN delivery_fee numeric(12,2) NOT NULL DEFAULT 0
 CHECK (delivery_fee>=0 AND delivery_fee<>'NaN'::numeric);
GRANT SELECT (delivery_fee), INSERT (delivery_fee) ON public.customer_orders TO retail_account_writer;

CREATE TABLE public.operational_invoices (
 order_id bigint PRIMARY KEY REFERENCES public.customer_orders(order_id),
 invoice_no text NOT NULL UNIQUE,
 issued_at timestamptz NOT NULL DEFAULT now(),
 currency text NOT NULL CHECK (currency IN ('GBP','EUR')),
 total numeric(18,2) NOT NULL CHECK (total>0 AND total<>'NaN'::numeric),
 delivery_fee numeric(12,2) NOT NULL,
 items jsonb NOT NULL,
 billing jsonb NOT NULL
);
CREATE TABLE public.operational_payment_events (
 request_id uuid PRIMARY KEY,
 order_id bigint NOT NULL REFERENCES public.operational_invoices(order_id),
 kind text NOT NULL CHECK (kind IN ('payment','refund')),
 amount numeric(18,2) NOT NULL CHECK (amount>0 AND amount<>'NaN'::numeric),
 method text NOT NULL CHECK (method IN ('cash','card')),
 reference text NOT NULL CHECK (length(reference) BETWEEN 1 AND 120),
 actor_id bigint NOT NULL REFERENCES public.users(user_id),
 recorded_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (kind,method,reference)
);
CREATE INDEX operational_payment_events_order_idx ON public.operational_payment_events(order_id,recorded_at);
REVOKE ALL ON public.operational_invoices,public.operational_payment_events FROM PUBLIC;
GRANT SELECT ON public.operational_invoices,public.operational_payment_events TO retail_account_writer;

CREATE FUNCTION public.issue_operational_invoice() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $body$
BEGIN
 IF NEW.status='confirmed' AND OLD.status='pending' THEN
  INSERT INTO public.operational_invoices(order_id,invoice_no,currency,total,delivery_fee,items,billing)
  VALUES (NEW.order_id,'RS-'||NEW.order_id,NEW.currency,NEW.total,NEW.delivery_fee,NEW.items,
          jsonb_build_object('name',concat_ws(' ',NEW.recipient_first_name,NEW.recipient_last_name),
           'address',NEW.address,'city',NEW.city,'postal_code',NEW.postal_code,'country',NEW.country))
  ON CONFLICT (order_id) DO NOTHING;
 END IF;
 RETURN NULL;
END;
$body$;
REVOKE ALL ON FUNCTION public.issue_operational_invoice() FROM PUBLIC;
CREATE TRIGGER issue_operational_invoice AFTER UPDATE OF status ON public.customer_orders
 FOR EACH ROW EXECUTE FUNCTION public.issue_operational_invoice();

-- Preserve legacy operational numbers when a PR #2 invoice already exists.
-- Stop issuing a second document through the alternate PR #2 trigger.
DO $cutover$
BEGIN
 IF EXISTS (SELECT 1 FROM public.invoices i
            WHERE i.invoice_no LIKE 'WEB-%' AND to_jsonb(i)->>'payment_status'='completed') THEN
  RAISE EXCEPTION 'Reconcile existing PR #2 collected payments before operational cutover';
 END IF;
END;
$cutover$;
DROP TRIGGER IF EXISTS sync_store_invoice ON public.customer_orders;
INSERT INTO public.operational_invoices(order_id,invoice_no,issued_at,currency,total,delivery_fee,items,billing)
SELECT o.order_id,coalesce(i.invoice_no,'RS-'||o.order_id),o.created_at,o.currency,o.total,o.delivery_fee,o.items,
 jsonb_build_object('name',concat_ws(' ',o.recipient_first_name,o.recipient_last_name),
   'address',o.address,'city',o.city,'postal_code',o.postal_code,'country',o.country)
FROM public.customer_orders o LEFT JOIN public.invoices i ON i.invoice_no='WEB-'||o.order_id
WHERE o.status IN ('confirmed','processing','shipped','delivered') OR i.invoice_no IS NOT NULL;

CREATE FUNCTION public.post_operational_payment(target bigint,key uuid,event_kind text,value numeric,
 external_reference text,actor bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $body$
DECLARE
 o public.customer_orders%ROWTYPE;
 prior public.operational_payment_events%ROWTYPE;
 paid numeric;
 refunded numeric;
BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.users
                WHERE user_id=actor AND is_active AND role='super_admin') THEN
  RAISE insufficient_privilege;
 END IF;
 SELECT * INTO o FROM public.customer_orders WHERE order_id=target FOR UPDATE;
 IF NOT FOUND OR o.status<>'delivered'
    OR NOT EXISTS(SELECT 1 FROM public.operational_invoices WHERE order_id=target)
    OR value IS NULL OR value<=0 OR value='NaN'::numeric OR value<>round(value,2)
    OR event_kind NOT IN ('payment','refund') THEN
  RAISE check_violation;
 END IF;
 SELECT * INTO prior FROM public.operational_payment_events WHERE request_id=key;
 IF FOUND THEN
  IF ROW(prior.order_id,prior.kind,prior.amount,prior.reference,prior.actor_id)
    IS DISTINCT FROM ROW(target,event_kind,value,external_reference,actor) THEN
   RAISE check_violation;
  END IF;
  RETURN;
 END IF;
 SELECT coalesce(sum(amount) FILTER (WHERE kind='payment'),0),
        coalesce(sum(amount) FILTER (WHERE kind='refund'),0)
 INTO paid,refunded FROM public.operational_payment_events WHERE order_id=target;
 IF (event_kind='refund' AND value>paid-refunded)
    OR (event_kind='payment' AND (value>o.total-paid OR
        (o.payment_method='cash' AND (value<>o.total OR NOT EXISTS (
           SELECT 1 FROM public.logistics_shipments WHERE order_id=target AND collected_at IS NOT NULL
        ))))) THEN
  RAISE check_violation;
 END IF;
 INSERT INTO public.operational_payment_events(request_id,order_id,kind,amount,method,reference,actor_id)
 VALUES(key,target,event_kind,value,o.payment_method,external_reference,actor);
END;
$body$;
REVOKE ALL ON FUNCTION public.post_operational_payment(bigint,uuid,text,numeric,text,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.post_operational_payment(bigint,uuid,text,numeric,text,bigint)
 TO retail_account_writer;
COMMIT;
