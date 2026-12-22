-- Proposed after 020, manual owner review required.
-- Existing municipality-only EUR addresses remain accessible. Validate new and changed addresses.
BEGIN;
SET LOCAL lock_timeout='5s';

CREATE FUNCTION public.validate_eur_delivery_address() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp
AS $eur$
BEGIN
    IF TG_OP='UPDATE' THEN
        IF ROW(NEW.currency,NEW.country,NEW.address,NEW.city,NEW.phone,NEW.postal_code,NEW.delivery_address_details)
            IS NOT DISTINCT FROM
            ROW(OLD.currency,OLD.country,OLD.address,OLD.city,OLD.phone,OLD.postal_code,OLD.delivery_address_details) THEN
            RETURN NEW;
        END IF;
    END IF;

    IF NEW.currency='EUR' AND (
        NEW.country='Kosovo'
        AND NEW.phone ~ '^\+383[0-9]{8}$'
        AND NEW.postal_code ~ '^[1-7][0-9]{4}$'
        AND jsonb_typeof(NEW.delivery_address_details)='object'
        AND jsonb_typeof(NEW.delivery_address_details->'municipality')='string'
        AND NEW.delivery_address_details->>'municipality'=NEW.city
        AND length(btrim(NEW.address)) BETWEEN 1 AND 200
        AND NEW.city IN (
            'Deçan', 'Dragash', 'Ferizaj', 'Fushë Kosovë', 'Gjakovë', 'Gjilan',
            'Gllogoc', 'Graçanicë', 'Hani i Elezit', 'Istog', 'Junik', 'Kamenicë',
            'Kaçanik', 'Klinë', 'Kllokot', 'Leposaviq', 'Lipjan', 'Malishevë',
            'Mamushë', 'Mitrovicë', 'Mitrovicë Veriore', 'Novobërdë', 'Obiliq', 'Partesh',
            'Pejë', 'Podujevë', 'Prishtinë', 'Prizren', 'Rahovec', 'Ranillugu',
            'Shtime', 'Shtërpcë', 'Skënderaj', 'Suharekë', 'Viti', 'Vushtrri',
            'Zubin Potok', 'Zveçan'
        )
        AND jsonb_typeof(NEW.delivery_address_details->'house_number')='string'
        AND length(btrim(NEW.delivery_address_details->>'house_number')) BETWEEN 1 AND 40
    ) IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'Invalid EUR delivery address'
            USING ERRCODE='23514', CONSTRAINT='eur_delivery_address_required';
    END IF;
    RETURN NEW;
END;
$eur$;

REVOKE ALL ON FUNCTION public.validate_eur_delivery_address() FROM PUBLIC;
CREATE TRIGGER validate_eur_delivery_address
BEFORE INSERT OR UPDATE OF currency,country,address,city,phone,postal_code,delivery_address_details
ON public.customer_orders
FOR EACH ROW EXECUTE FUNCTION public.validate_eur_delivery_address();

COMMIT;
