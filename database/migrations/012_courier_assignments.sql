-- Review after 009_logistics_workspace.sql and 011_issue_order_invoices.sql.
-- Apply as the database owner only after coordinating the rollout with the runtime policy.
BEGIN;

ALTER TABLE public.users ADD CONSTRAINT users_courier_role_check
    CHECK (role IN ('super_admin', 'supervisor', 'payment_admin', 'customer',
                    'logistics_manager', 'courier'));
ALTER TABLE public.users DROP CONSTRAINT users_logistics_role_check;

CREATE TABLE public.logistics_courier_accounts (
    user_id bigint PRIMARY KEY REFERENCES public.users(user_id) ON DELETE RESTRICT,
    courier_id bigint NOT NULL REFERENCES public.logistics_couriers(courier_id) ON DELETE RESTRICT,
    UNIQUE (user_id, courier_id)
);

ALTER TABLE public.logistics_shipments
    ADD COLUMN assigned_courier_user_id bigint,
    ADD CONSTRAINT logistics_shipments_assigned_company_fk
        FOREIGN KEY (assigned_courier_user_id, courier_id)
        REFERENCES public.logistics_courier_accounts(user_id, courier_id)
        ON UPDATE RESTRICT ON DELETE RESTRICT;

CREATE INDEX logistics_shipments_assigned_user_idx
    ON public.logistics_shipments (assigned_courier_user_id, order_id)
    WHERE assigned_courier_user_id IS NOT NULL;

REVOKE ALL ON public.logistics_courier_accounts FROM PUBLIC;

GRANT SELECT (user_id, courier_id),
      INSERT (user_id, courier_id),
      UPDATE (courier_id)
    ON public.logistics_courier_accounts TO retail_account_writer;

GRANT UPDATE (assigned_courier_user_id)
    ON public.logistics_shipments TO retail_account_writer;

GRANT SELECT (order_id, assigned_courier_user_id, collection_status)
    ON public.logistics_shipments TO retail_api_readonly;

CREATE FUNCTION public.validate_active_courier_assignment() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $courier$
BEGIN
    IF NEW.assigned_courier_user_id IS NOT NULL THEN
        PERFORM 1 FROM public.users
        WHERE user_id = NEW.assigned_courier_user_id AND role = 'courier' AND is_active
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Shipment requires an active Courier account'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$courier$;

REVOKE ALL ON FUNCTION public.validate_active_courier_assignment() FROM PUBLIC;

CREATE TRIGGER validate_active_courier_assignment
BEFORE INSERT OR UPDATE OF assigned_courier_user_id, courier_id ON public.logistics_shipments
FOR EACH ROW EXECUTE FUNCTION public.validate_active_courier_assignment();


CREATE FUNCTION public.clear_inactive_courier_deliveries() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $courier$
BEGIN
    UPDATE public.logistics_shipments
    SET assigned_courier_user_id = NULL
    WHERE assigned_courier_user_id = NEW.user_id;
    RETURN NEW;
END;
$courier$;

REVOKE ALL ON FUNCTION public.clear_inactive_courier_deliveries() FROM PUBLIC;

CREATE TRIGGER clear_inactive_courier_deliveries
AFTER UPDATE OF role, is_active ON public.users
FOR EACH ROW
WHEN (OLD.role = 'courier' AND (NEW.role <> 'courier' OR NOT NEW.is_active))
EXECUTE FUNCTION public.clear_inactive_courier_deliveries();

COMMIT;
