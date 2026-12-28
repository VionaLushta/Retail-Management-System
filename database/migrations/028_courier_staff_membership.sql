-- Link courier staff to exactly one courier organization.
-- The runtime writer may read membership and seed links for already-created
-- courier users, but cannot create organizations or alter membership later.
BEGIN;
SET LOCAL lock_timeout='5s';

DO $$
BEGIN
    IF current_database() <> 'neondb'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-wild-bread-ba82ry1g' THEN
        RAISE EXCEPTION 'Courier membership migration may only be applied to the isolated retail-development branch.';
    END IF;
END
$$;

CREATE TABLE public.logistics_courier_staff (
    courier_id bigint NOT NULL REFERENCES public.logistics_couriers(courier_id),
    user_id bigint NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (courier_id,user_id),
    UNIQUE (user_id),
    UNIQUE (user_id,courier_id)
);

CREATE FUNCTION public.validate_logistics_courier_staff() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $body$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.users
        WHERE user_id=NEW.user_id AND role='courier' AND is_active
    ) THEN
        RAISE EXCEPTION 'Courier staff membership requires an active courier user'
            USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END;
$body$;
REVOKE ALL ON FUNCTION public.validate_logistics_courier_staff() FROM PUBLIC;
CREATE TRIGGER validate_logistics_courier_staff
    BEFORE INSERT OR UPDATE OF user_id,courier_id ON public.logistics_courier_staff
    FOR EACH ROW EXECUTE FUNCTION public.validate_logistics_courier_staff();

-- Preserve the organization implied by any pre-existing authorized assignment.
INSERT INTO public.logistics_courier_staff(courier_id,user_id)
SELECT DISTINCT s.courier_id,s.assigned_user_id
FROM public.logistics_shipments s JOIN public.users u ON u.user_id=s.assigned_user_id
WHERE s.assigned_user_id IS NOT NULL AND u.role='courier' AND u.is_active
ON CONFLICT (courier_id,user_id) DO NOTHING;
ALTER TABLE public.logistics_shipments
    ADD CONSTRAINT logistics_shipment_courier_staff_fk
    FOREIGN KEY (assigned_user_id,courier_id)
    REFERENCES public.logistics_courier_staff(user_id,courier_id);

REVOKE ALL ON public.logistics_courier_staff FROM PUBLIC;
GRANT SELECT ON public.logistics_courier_staff TO retail_account_writer;
GRANT INSERT (user_id,courier_id) ON public.logistics_courier_staff TO retail_account_writer;
COMMIT;
