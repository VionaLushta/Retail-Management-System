-- DBA only, once, before stream_permissions.sql. No passwords in this file.
-- Intentionally fail on existing roles. Inspect privileges before reuse.
BEGIN;
CREATE ROLE retail_publisher NOLOGIN NOINHERIT NOCREATEDB NOCREATEROLE;
CREATE ROLE retail_consumer NOLOGIN NOINHERIT NOCREATEDB NOCREATEROLE;
CREATE ROLE retail_stream_reader NOLOGIN NOINHERIT NOCREATEDB NOCREATEROLE;
ALTER ROLE retail_stream_reader SET default_transaction_read_only = on;
DO $$
BEGIN
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO retail_publisher, retail_consumer, retail_stream_reader', current_database());
END $$;
COMMIT;
