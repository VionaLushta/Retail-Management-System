-- Optional operator action for the existing account writer. Never run on startup.
BEGIN;
GRANT UPDATE (role) ON public.users TO retail_account_writer;
COMMIT;
