-- Run once as the owner after 009. No existing catalog item is activated.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.invoices
  ADD COLUMN order_id bigint UNIQUE REFERENCES public.customer_orders(order_id),
  ADD COLUMN payment_status text CHECK (payment_status IN ('pending','completed','cancelled')),
  ADD COLUMN collected_by bigint REFERENCES public.users(user_id);
ALTER TABLE public.invoice_items ADD COLUMN sale_description text;
ALTER TABLE public.payments ALTER COLUMN amount TYPE numeric(18,2);

-- Account links use immutable IDs. Never match historical customers by email or name.
CREATE FUNCTION public.sync_store_customer() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF NEW.role='customer' THEN
    INSERT INTO public.customers(user_id,first_name,last_name,email)
    VALUES (NEW.user_id,NEW.first_name,NEW.last_name,NEW.email)
    ON CONFLICT (user_id) DO UPDATE SET first_name=excluded.first_name,last_name=excluded.last_name,email=excluded.email
    WHERE customers.source_customer_id IS NULL;
  END IF;
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_store_customer() FROM PUBLIC;
CREATE TRIGGER sync_store_customer AFTER INSERT OR UPDATE OF first_name,last_name,email,role ON public.users
FOR EACH ROW EXECUTE FUNCTION public.sync_store_customer();
INSERT INTO public.customers(user_id,first_name,last_name,email)
SELECT user_id,first_name,last_name,email FROM public.users u
WHERE role='customer' OR EXISTS(SELECT 1 FROM public.customer_orders o WHERE o.user_id=u.user_id)
ON CONFLICT (user_id) DO NOTHING;

CREATE FUNCTION public.issue_store_invoice(o public.customer_orders) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  invoice_key bigint;
  buyer bigint;
  line_total numeric;
BEGIN
  SELECT customer_id INTO STRICT buyer FROM public.customers WHERE user_id=o.user_id;
  SELECT sum(quantity*unit_price) INTO line_total FROM jsonb_to_recordset(o.items)
    AS item(quantity integer,unit_price numeric(12,2));
  IF line_total IS DISTINCT FROM o.total THEN RAISE EXCEPTION 'Order total mismatch'; END IF;
  INSERT INTO public.invoices(invoice_no,customer_id,invoice_date,country,order_id,payment_status)
    VALUES ('WEB-'||o.order_id,buyer,o.created_at AT TIME ZONE 'UTC',left(o.country,100),o.order_id,
      CASE WHEN o.status='cancelled' THEN 'cancelled' ELSE 'pending' END)
    RETURNING invoice_id INTO invoice_key;
  INSERT INTO public.invoice_items(invoice_id,product_id,quantity,unit_price,sale_description)
    SELECT invoice_key,product_id,quantity,unit_price,coalesce(description,stock_code)
    FROM jsonb_to_recordset(o.items) AS item(product_id bigint,quantity integer,unit_price numeric(12,2),description text,stock_code text);
END;
$$;
REVOKE ALL ON FUNCTION public.issue_store_invoice(public.customer_orders) FROM PUBLIC;
CREATE FUNCTION public.sync_store_invoice() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF TG_OP='INSERT' THEN
    PERFORM public.issue_store_invoice(NEW);
  ELSIF NEW.status='cancelled' THEN
    UPDATE public.invoices SET payment_status='cancelled' WHERE order_id=NEW.order_id AND payment_status='pending';
  END IF;
  RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION public.sync_store_invoice() FROM PUBLIC;
CREATE TRIGGER sync_store_invoice AFTER INSERT OR UPDATE OF status ON public.customer_orders
FOR EACH ROW EXECUTE FUNCTION public.sync_store_invoice();
SELECT public.issue_store_invoice(o) FROM public.customer_orders o;

-- Delivery alone is not proof of payment. Require an explicit staff acknowledgement.
CREATE FUNCTION public.collect_store_payment(target bigint, actor bigint) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE sale public.customer_orders%ROWTYPE; invoice_key bigint;
BEGIN
  IF NOT EXISTS(SELECT 1 FROM public.users WHERE user_id=actor AND role='super_admin' AND is_active)
    THEN RAISE insufficient_privilege; END IF;
  SELECT * INTO sale FROM public.customer_orders WHERE order_id=target AND status='delivered' FOR UPDATE;
  IF NOT FOUND THEN RETURN false; END IF;
  UPDATE public.invoices SET payment_status='completed',collected_by=actor
    WHERE order_id=target AND payment_status='pending' RETURNING invoice_id INTO invoice_key;
  IF NOT FOUND THEN RETURN false; END IF;
  INSERT INTO public.payments(invoice_id,amount,payment_method,payment_status,paid_at)
    VALUES(invoice_key,sale.total,sale.payment_method,'completed',now());
  RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION public.collect_store_payment(bigint,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.collect_store_payment(bigint,bigint) TO retail_account_writer;

CREATE FUNCTION public.save_store_product(target bigint,sku text,title text,price numeric,active boolean,
    old_title text,old_price numeric,old_active boolean,actor bigint) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE saved bigint;
BEGIN
  IF NOT EXISTS(SELECT 1 FROM public.users WHERE user_id=actor AND role='super_admin' AND is_active)
    THEN RAISE insufficient_privilege; END IF;
  IF price<=0 OR price<>round(price,2) OR btrim(title)='' OR btrim(sku)='' OR upper(sku) IN ('D','POST')
    THEN RAISE check_violation; END IF;
  IF target IS NULL THEN
    INSERT INTO public.products(stock_code,description,unit_price,is_active)
      VALUES(sku,title,price,active) RETURNING product_id INTO saved;
  ELSE
    UPDATE public.products SET description=title,unit_price=price,is_active=active
      WHERE product_id=target AND stock_code=sku AND description IS NOT DISTINCT FROM old_title
      AND unit_price=old_price AND is_active=old_active AND (NOT active OR NOT inventory_discontinued)
      RETURNING product_id INTO saved;
  END IF;
  RETURN saved;
END;
$$;
REVOKE ALL ON FUNCTION public.save_store_product(bigint,text,text,numeric,boolean,text,numeric,boolean,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.save_store_product(bigint,text,text,numeric,boolean,text,numeric,boolean,bigint) TO retail_account_writer;
COMMIT;
