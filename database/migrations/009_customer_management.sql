-- Owner only. Adds customer editing without changing account links.
BEGIN;

ALTER TABLE public.customers
    ADD COLUMN customer_revision bigint NOT NULL DEFAULT 0 CHECK (customer_revision >= 0);

GRANT SELECT (customer_id, source_customer_id, first_name, last_name, email, phone,
    country, city, address, user_id, customer_revision) ON public.customers TO retail_account_writer;
GRANT INSERT (source_customer_id, first_name, last_name, email, phone, country, city, address)
    ON public.customers TO retail_account_writer;
GRANT UPDATE (first_name, last_name, email, phone, country, city, address, customer_revision)
    ON public.customers TO retail_account_writer;

COMMIT;
