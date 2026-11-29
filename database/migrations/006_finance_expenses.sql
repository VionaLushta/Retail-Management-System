-- Apply as the owner on the approved branch only.
BEGIN;

CREATE TABLE public.expenses (
    expense_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category varchar(60) NOT NULL CHECK (btrim(category) <> ''),
    description varchar(300) NOT NULL CHECK (btrim(description) <> ''),
    amount numeric(12,2) NOT NULL CHECK (amount > 0 AND amount <> 'NaN'::numeric),
    expense_date date NOT NULL,
    cancelled_at timestamptz,
    updated_by bigint NOT NULL REFERENCES public.users(user_id)
);
CREATE INDEX expenses_date_idx ON public.expenses (expense_date DESC, expense_id DESC);

CREATE TABLE public.expense_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_id bigint NOT NULL REFERENCES public.expenses(expense_id),
    actor_id bigint NOT NULL REFERENCES public.users(user_id),
    action text NOT NULL CHECK (action IN ('created', 'updated', 'cancelled')),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    previous_record jsonb,
    new_record jsonb NOT NULL
);

CREATE FUNCTION public.record_expense_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.cancelled_at IS NOT NULL THEN
        RAISE EXCEPTION 'Cancelled expenses cannot be changed' USING ERRCODE = '23514';
    END IF;
    INSERT INTO public.expense_audit (expense_id, actor_id, action, previous_record, new_record)
    VALUES (NEW.expense_id, NEW.updated_by,
        CASE WHEN TG_OP = 'INSERT' THEN 'created'
             WHEN NEW.cancelled_at IS NOT NULL THEN 'cancelled'
             ELSE 'updated' END,
        CASE WHEN TG_OP = 'UPDATE' THEN to_jsonb(OLD) ELSE NULL END, to_jsonb(NEW));
    RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.record_expense_audit() FROM PUBLIC;
CREATE TRIGGER expenses_audit AFTER INSERT OR UPDATE ON public.expenses
FOR EACH ROW EXECUTE FUNCTION public.record_expense_audit();

REVOKE ALL ON public.expenses, public.expense_audit FROM PUBLIC;
GRANT SELECT (expense_id, category, description, amount, expense_date, cancelled_at)
    ON public.expenses TO retail_api_readonly, retail_account_writer;
GRANT INSERT (category, description, amount, expense_date, updated_by)
    ON public.expenses TO retail_account_writer;
GRANT UPDATE (category, description, amount, expense_date, cancelled_at, updated_by)
    ON public.expenses TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.expenses_expense_id_seq TO retail_account_writer;
COMMIT;
