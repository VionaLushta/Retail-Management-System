-- Pre-use rollback. Refuses to remove any workspace that already contains data.
BEGIN;
LOCK TABLE retail_expense.approval_history, retail_expense.audit_logs,
    retail_expense.documents, retail_expense.budgets, retail_expense.expenses,
    retail_expense.suppliers, retail_expense.categories IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM retail_expense.approval_history UNION ALL
        SELECT 1 FROM retail_expense.audit_logs UNION ALL
        SELECT 1 FROM retail_expense.documents UNION ALL
        SELECT 1 FROM retail_expense.budgets UNION ALL
        SELECT 1 FROM retail_expense.expenses UNION ALL
        SELECT 1 FROM retail_expense.suppliers UNION ALL
        SELECT 1 FROM retail_expense.categories
    ) THEN
        RAISE EXCEPTION 'Expense workspace contains records';
    END IF;
END $$;
DROP TABLE retail_expense.approval_history, retail_expense.audit_logs,
    retail_expense.documents, retail_expense.budgets, retail_expense.expenses,
    retail_expense.suppliers, retail_expense.categories;
DROP SCHEMA retail_expense;
COMMIT;
