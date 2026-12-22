-- Apply with the database owner on the approved target only.
-- Account removal is deactivation. No DELETE grant is needed.
BEGIN;
GRANT UPDATE (first_name, last_name, email, role, is_active)
    ON public.users TO retail_account_writer;
COMMIT;
