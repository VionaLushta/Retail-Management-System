BEGIN;
ALTER TABLE public.products
    ADD COLUMN catalog_metadata jsonb CHECK (
        catalog_metadata IS NULL OR jsonb_typeof(catalog_metadata)='object'),
    ADD COLUMN promotion_kind text,
    ADD COLUMN promotion_value numeric(12,2),
    ADD COLUMN promotion_starts_at timestamptz,
    ADD COLUMN promotion_ends_at timestamptz,
    ADD CONSTRAINT products_valid_promotion CHECK (
        (promotion_kind IS NULL AND promotion_value IS NULL AND promotion_starts_at IS NULL AND promotion_ends_at IS NULL)
        OR (promotion_kind IN ('percent','fixed','price') AND promotion_kind IS NOT NULL
            AND promotion_value IS NOT NULL AND promotion_value <> 'NaN'::numeric AND promotion_value > 0
            AND ((promotion_kind='percent' AND promotion_value<100 AND round(unit_price*(100-promotion_value)/100,2)>0
                     AND round(unit_price*(100-promotion_value)/100,2)<unit_price)
                 OR (promotion_kind IN ('fixed','price') AND promotion_value<unit_price))
            AND (promotion_ends_at IS NULL OR promotion_starts_at IS NULL OR promotion_starts_at<promotion_ends_at))
    );
CREATE TABLE public.product_pricing_audit (
    id uuid PRIMARY KEY,
    product_id bigint NOT NULL REFERENCES public.products(product_id),
    actor_id bigint REFERENCES public.users(user_id),
    changed_at timestamptz NOT NULL DEFAULT now(),
    reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
    previous jsonb NOT NULL,
    current jsonb NOT NULL
);
CREATE INDEX product_pricing_audit_history ON public.product_pricing_audit(product_id, changed_at DESC, id);
REVOKE ALL ON public.product_pricing_audit FROM PUBLIC;
GRANT SELECT ON public.product_pricing_audit TO retail_account_writer;
CREATE FUNCTION public.audit_product_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    old_values jsonb := '{}'::jsonb;
    new_values jsonb := to_jsonb(NEW) - 'catalog_revision';
BEGIN
    IF TG_OP = 'UPDATE' THEN
        old_values := to_jsonb(OLD) - 'catalog_revision';
    END IF;
    IF old_values IS DISTINCT FROM new_values THEN
        INSERT INTO public.product_pricing_audit (id,product_id,actor_id,reason,previous,current)
        VALUES (gen_random_uuid(), NEW.product_id,
            NULLIF(current_setting('retail.product_actor',true),'')::bigint,
            coalesce(NULLIF(current_setting('retail.product_reason',true),''), 'Database stock or catalog update'),
            old_values,new_values);
    END IF;
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.audit_product_change() FROM PUBLIC;
CREATE TRIGGER product_change_audit AFTER INSERT OR UPDATE ON public.products
FOR EACH ROW EXECUTE FUNCTION public.audit_product_change();
GRANT SELECT (catalog_metadata,promotion_kind,promotion_value,promotion_starts_at,promotion_ends_at),
      UPDATE (catalog_metadata,promotion_kind,promotion_value,promotion_starts_at,promotion_ends_at) ON public.products TO retail_account_writer;
COMMIT;
