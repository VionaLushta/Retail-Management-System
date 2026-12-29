-- Staging schema for the expense workspace. Apply only through a migration operator.
-- Runtime permissions are installed with the reviewed expense API.
BEGIN;

CREATE SCHEMA retail_expense;
REVOKE ALL ON SCHEMA retail_expense FROM PUBLIC;

CREATE TABLE retail_expense.categories (
    category_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    archived_at timestamptz
);
CREATE UNIQUE INDEX expense_category_name_key ON retail_expense.categories (lower(btrim(name)));

CREATE TABLE retail_expense.suppliers (
    supplier_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    archived_at timestamptz
);
CREATE UNIQUE INDEX expense_supplier_name_key ON retail_expense.suppliers (lower(btrim(name)));

CREATE TABLE retail_expense.expenses (
    expense_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    description text CHECK (length(description) <= 4000),
    category_id bigint NOT NULL REFERENCES retail_expense.categories,
    supplier_id bigint REFERENCES retail_expense.suppliers,
    amount numeric(16,2) NOT NULL CHECK (amount > 0 AND amount <> 'NaN'::numeric),
    currency varchar(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    expense_date date NOT NULL,
    approval_status text NOT NULL DEFAULT 'draft' CHECK (
        approval_status IN ('draft', 'submitted', 'approved', 'rejected')
    ),
    created_by bigint NOT NULL REFERENCES public.users,
    decided_by bigint REFERENCES public.users,
    decided_at timestamptz,
    payment_method text CHECK (length(btrim(payment_method)) BETWEEN 1 AND 100),
    paid_at timestamptz,
    paid_by bigint REFERENCES public.users,
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (decided_by IS NULL OR decided_by <> created_by),
    CHECK ((decided_by IS NULL) = (decided_at IS NULL)),
    CHECK ((approval_status IN ('approved', 'rejected')) = (decided_by IS NOT NULL)),
    CHECK ((paid_at IS NULL) = (paid_by IS NULL)),
    CHECK ((paid_at IS NULL) = (payment_method IS NULL)),
    CHECK (paid_at IS NULL OR approval_status = 'approved'),
    CHECK (archived_at IS NULL OR approval_status IN ('draft', 'rejected'))
);
CREATE INDEX expenses_date_idx ON retail_expense.expenses (expense_date DESC, expense_id DESC);
CREATE INDEX expenses_category_date_idx ON retail_expense.expenses (category_id, expense_date);
CREATE INDEX expense_review_idx ON retail_expense.expenses (expense_id) WHERE approval_status = 'submitted';
CREATE INDEX expense_creator_idx ON retail_expense.expenses (created_by, expense_id);

CREATE TABLE retail_expense.budgets (
    budget_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_id bigint NOT NULL REFERENCES retail_expense.categories,
    period_start date NOT NULL,
    period_kind text NOT NULL CHECK (period_kind IN ('monthly', 'annual')),
    currency varchar(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount numeric(16,2) NOT NULL CHECK (amount > 0 AND amount <> 'NaN'::numeric),
    created_by bigint NOT NULL REFERENCES public.users,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (category_id, period_start, period_kind, currency),
    CHECK (extract(day FROM period_start) = 1),
    CHECK (period_kind <> 'annual' OR extract(month FROM period_start) = 1)
);

CREATE TABLE retail_expense.documents (
    document_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_id bigint NOT NULL REFERENCES retail_expense.expenses,
    object_key text NOT NULL UNIQUE CHECK (length(object_key) BETWEEN 1 AND 512),
    original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
    content_type text NOT NULL CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    byte_length integer NOT NULL CHECK (byte_length BETWEEN 1 AND 10485760),
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    uploaded_by bigint NOT NULL REFERENCES public.users,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX expense_documents_idx ON retail_expense.documents (expense_id);

CREATE TABLE retail_expense.audit_logs (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id bigint REFERENCES public.users,
    action text NOT NULL CHECK (length(action) BETWEEN 1 AND 100),
    resource text NOT NULL CHECK (length(resource) BETWEEN 1 AND 100),
    resource_id bigint,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX expense_audit_history_idx ON retail_expense.audit_logs (resource, resource_id, audit_id DESC);

CREATE TABLE retail_expense.approval_history (
    approval_event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    expense_id bigint NOT NULL REFERENCES retail_expense.expenses,
    actor_id bigint NOT NULL REFERENCES public.users,
    status text NOT NULL CHECK (status IN ('submitted', 'approved', 'rejected')),
    note text CHECK (length(note) <= 2000),
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX expense_approval_history_idx ON retail_expense.approval_history (expense_id, approval_event_id DESC);

COMMIT;
