-- The restricted API and account-writer roles do not need temporary tables.
-- Remove Neon/PostgreSQL's default PUBLIC TEMP grant on this database.
-- Apply only on the isolated retail-development branch.
BEGIN;
REVOKE TEMPORARY ON DATABASE neondb FROM PUBLIC;
COMMIT;
