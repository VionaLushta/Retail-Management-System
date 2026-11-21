-- Separate, optional operator action, NOT part of automatic migration/startup.
-- Requires an ALREADY provisioned LOGIN NOINHERIT NOSUPERUSER NOCREATEDB
-- NOCREATEROLE NOREPLICATION NOBYPASSRLS role retail_account_writer, no memberships.
-- This file does not create roles, assign passwords or revoke shared PUBLIC grants.
-- Review the existing branch's database/schema/PUBLIC grants separately.
BEGIN;
GRANT CONNECT ON DATABASE neondb TO retail_account_writer;
GRANT USAGE ON SCHEMA public TO retail_account_writer;
GRANT SELECT ON public.users, public.password_reset_tokens TO retail_account_writer;
GRANT INSERT (first_name,last_name,email,password_hash,role,is_active)
    ON public.users TO retail_account_writer;
GRANT UPDATE (password_hash,credential_version) ON public.users TO retail_account_writer;
GRANT USAGE ON SEQUENCE public.users_user_id_seq TO retail_account_writer;
GRANT INSERT (token_hash,user_id,credential_version,created_at,expires_at,consumed_at)
    ON public.password_reset_tokens TO retail_account_writer;
GRANT UPDATE (consumed_at) ON public.password_reset_tokens TO retail_account_writer;
COMMIT;
