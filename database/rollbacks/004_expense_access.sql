-- The original CHECK rejects this rollback if any expense-manager accounts exist.
BEGIN;
ALTER TABLE public.users DROP CONSTRAINT users_role_check;
ALTER TABLE public.users ADD CONSTRAINT users_role_check
    CHECK (role IN ('super_admin', 'supervisor', 'payment_admin', 'customer'));
REVOKE ALL ON ALL TABLES IN SCHEMA retail_expense FROM retail_expense_reader, retail_expense_writer;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA retail_expense FROM retail_expense_writer;
REVOKE USAGE ON SCHEMA retail_expense FROM retail_expense_reader, retail_expense_writer;
DROP ROLE retail_expense_reader, retail_expense_writer;
COMMIT;
