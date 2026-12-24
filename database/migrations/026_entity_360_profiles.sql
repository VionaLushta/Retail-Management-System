-- Retail 360 support: protected internal notes and durable customer profile
-- changes. Product price/catalog history already exists in product_pricing_audit
-- and is deliberately retained. Never backfill invented history; this records
-- customer changes made after installation.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.entity_activity_events (
    activity_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_type text NOT NULL CHECK (entity_type IN
        ('customer', 'customer_account', 'product', 'order')),
    entity_id bigint NOT NULL CHECK (entity_id > 0),
    event_type text NOT NULL CHECK (length(event_type) BETWEEN 1 AND 80),
    actor_id bigint REFERENCES public.users(user_id) ON DELETE SET NULL,
    actor_role text CHECK (actor_role IS NULL OR actor_role IN
        ('super_admin', 'supervisor', 'payment_admin', 'logistics_manager', 'customer', 'courier')),
    description text NOT NULL CHECK (length(description) BETWEEN 1 AND 500),
    previous_values jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(previous_values) = 'object'),
    new_values jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(new_values) = 'object'),
    reason text CHECK (reason IS NULL OR length(reason) <= 500),
    source_key text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (source_key IS NULL OR length(source_key) BETWEEN 1 AND 200)
);
CREATE UNIQUE INDEX entity_activity_source_dedupe
    ON public.entity_activity_events(entity_type, entity_id, event_type, source_key)
    WHERE source_key IS NOT NULL;
CREATE INDEX entity_activity_timeline
    ON public.entity_activity_events(entity_type, entity_id, created_at DESC, activity_id DESC);
CREATE INDEX entity_activity_actor
    ON public.entity_activity_events(actor_id, created_at DESC) WHERE actor_id IS NOT NULL;

CREATE TABLE public.internal_admin_notes (
    note_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id uuid NOT NULL UNIQUE,
    entity_type text NOT NULL CHECK (entity_type IN
        ('customer', 'customer_account', 'product', 'order')),
    entity_id bigint NOT NULL CHECK (entity_id > 0),
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
    created_by bigint NOT NULL REFERENCES public.users(user_id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_by bigint NOT NULL REFERENCES public.users(user_id),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0)
);
CREATE INDEX internal_admin_notes_entity
    ON public.internal_admin_notes(entity_type, entity_id, updated_at DESC, note_id DESC);

CREATE TABLE public.internal_admin_note_revisions (
    revision_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    note_id bigint NOT NULL REFERENCES public.internal_admin_notes(note_id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
    edited_by bigint NOT NULL REFERENCES public.users(user_id),
    edited_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (note_id, version)
);
CREATE INDEX internal_admin_note_revision_history
    ON public.internal_admin_note_revisions(note_id, version DESC);

CREATE FUNCTION public.record_customer_profile_activity() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    actor bigint;
    actor_role_value text;
    old_data jsonb;
    new_data jsonb;
    kind text;
    label text;
BEGIN
    actor := NULLIF(current_setting('retail.activity_actor_id', true), '')::bigint;
    actor_role_value := NULLIF(current_setting('retail.activity_actor_role', true), '');
    IF TG_TABLE_NAME = 'users' THEN
        IF TG_OP = 'INSERT' THEN
            IF NEW.role = 'customer' THEN
                INSERT INTO public.entity_activity_events
                    (entity_type, entity_id, event_type, actor_id, actor_role,
                     description, new_values, source_key)
                VALUES ('customer_account', NEW.user_id, 'customer_account_registered',
                    coalesce(actor, NEW.user_id), coalesce(actor_role_value, 'customer'),
                    'Customer account registered',
                    jsonb_build_object('first_name', NEW.first_name, 'last_name', NEW.last_name,
                                       'email', NEW.email),
                    'user:' || NEW.user_id::text || ':registered')
                ON CONFLICT DO NOTHING;
            END IF;
            RETURN NEW;
        END IF;
        IF OLD.role <> 'customer' AND NEW.role <> 'customer' THEN RETURN NEW; END IF;
        old_data := jsonb_build_object('first_name', OLD.first_name, 'last_name', OLD.last_name,
            'email', OLD.email, 'role', OLD.role, 'is_active', OLD.is_active);
        new_data := jsonb_build_object('first_name', NEW.first_name, 'last_name', NEW.last_name,
            'email', NEW.email, 'role', NEW.role, 'is_active', NEW.is_active);
        IF old_data = new_data THEN RETURN NEW; END IF;
        IF OLD.is_active AND NOT NEW.is_active THEN
            kind := 'customer_account_suspended'; label := 'Customer account suspended';
        ELSIF NOT OLD.is_active AND NEW.is_active THEN
            kind := 'customer_account_reactivated'; label := 'Customer account reactivated';
        ELSIF OLD.role IS DISTINCT FROM NEW.role THEN
            kind := 'customer_account_role_changed'; label := 'Customer account role changed';
        ELSE
            kind := 'customer_account_profile_updated'; label := 'Customer account profile updated';
        END IF;
        INSERT INTO public.entity_activity_events
            (entity_type, entity_id, event_type, actor_id, actor_role, description,
             previous_values, new_values, source_key)
        VALUES ('customer_account', NEW.user_id, kind, actor, actor_role_value,
            label, old_data, new_data, 'tx:' || txid_current()::text)
        ON CONFLICT DO NOTHING;
        RETURN NEW;
    END IF;

    IF TG_OP = 'INSERT' THEN
        new_data := jsonb_build_object('first_name', NEW.first_name, 'last_name', NEW.last_name,
            'email', NEW.email, 'phone', NEW.phone, 'country', NEW.country,
            'city', NEW.city, 'address', NEW.address);
        kind := 'customer_record_created'; label := 'Customer record created';
        actor := coalesce(actor, NULLIF(current_setting('retail.customer_actor', true), '')::bigint);
    ELSE
        old_data := jsonb_build_object('first_name', OLD.first_name, 'last_name', OLD.last_name,
            'email', OLD.email, 'phone', OLD.phone, 'country', OLD.country,
            'city', OLD.city, 'address', OLD.address);
        new_data := jsonb_build_object('first_name', NEW.first_name, 'last_name', NEW.last_name,
            'email', NEW.email, 'phone', NEW.phone, 'country', NEW.country,
            'city', NEW.city, 'address', NEW.address);
        IF old_data = new_data THEN RETURN NEW; END IF;
        kind := 'customer_profile_updated'; label := 'Customer profile updated';
        actor := coalesce(actor, NULLIF(current_setting('retail.customer_actor', true), '')::bigint);
    END IF;
    INSERT INTO public.entity_activity_events
        (entity_type, entity_id, event_type, actor_id, actor_role, description,
         previous_values, new_values, source_key)
    VALUES ('customer', NEW.customer_id, kind, actor, actor_role_value, label,
        coalesce(old_data, '{}'::jsonb), new_data, 'tx:' || txid_current()::text)
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.record_customer_profile_activity() FROM PUBLIC;
CREATE TRIGGER customer_record_activity AFTER INSERT OR UPDATE OF
    first_name, last_name, email, phone, country, city, address ON public.customers
    FOR EACH ROW EXECUTE FUNCTION public.record_customer_profile_activity();
CREATE TRIGGER customer_account_activity AFTER INSERT OR UPDATE OF
    first_name, last_name, email, role, is_active ON public.users
    FOR EACH ROW EXECUTE FUNCTION public.record_customer_profile_activity();

REVOKE ALL ON public.entity_activity_events, public.internal_admin_notes,
    public.internal_admin_note_revisions FROM PUBLIC;
GRANT SELECT ON public.entity_activity_events, public.internal_admin_notes,
    public.internal_admin_note_revisions TO retail_account_writer;
GRANT INSERT (entity_type, entity_id, event_type, actor_id, actor_role, description,
    previous_values, new_values, reason, source_key, metadata)
    ON public.entity_activity_events TO retail_account_writer;
GRANT INSERT (request_id, entity_type, entity_id, body, created_by, updated_by)
    ON public.internal_admin_notes TO retail_account_writer;
GRANT UPDATE (body, updated_by, updated_at, version)
    ON public.internal_admin_notes TO retail_account_writer;
GRANT INSERT (note_id, version, body, edited_by)
    ON public.internal_admin_note_revisions TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.entity_activity_events_activity_id_seq,
    public.internal_admin_notes_note_id_seq,
    public.internal_admin_note_revisions_revision_id_seq TO retail_account_writer;

COMMIT;
