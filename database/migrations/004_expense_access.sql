-- Install on an isolated local database first. Login credentials are provisioned separately.
BEGIN;
ALTER TABLE public.users DROP CONSTRAINT users_role_check;
ALTER TABLE public.users ADD CONSTRAINT users_role_check
    CHECK (role IN ('super_admin', 'supervisor', 'payment_admin', 'customer', 'expense_manager'));

CREATE ROLE retail_expense_reader NOLOGIN NOINHERIT;
CREATE ROLE retail_expense_writer NOLOGIN NOINHERIT;
GRANT USAGE ON SCHEMA retail_expense TO retail_expense_reader, retail_expense_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA retail_expense TO retail_expense_reader, retail_expense_writer;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA retail_expense TO retail_expense_writer;
GRANT INSERT ON retail_expense.categories, retail_expense.suppliers, retail_expense.budgets,
    retail_expense.approval_history, retail_expense.audit_logs TO retail_expense_writer;
GRANT INSERT (title, description, category_id, supplier_id, amount, currency, expense_date, created_by),
    UPDATE (title, description, category_id, supplier_id, amount, currency, expense_date,
        approval_status, decided_by, decided_at, payment_method, paid_at, paid_by, archived_at, updated_at)
    ON retail_expense.expenses TO retail_expense_writer;
COMMIT;
