-- Apply as database owner after 002_customer_orders.sql.
BEGIN;
ALTER TABLE public.customer_orders
    ADD COLUMN recipient_first_name varchar(100),
    ADD COLUMN recipient_last_name varchar(100),
    ADD COLUMN courier text CHECK (courier IN ('lumi', 'mali', 'ylli')),
    ADD CHECK (num_nonnulls(recipient_first_name, recipient_last_name, courier) IN (0, 3));
GRANT INSERT (recipient_first_name, recipient_last_name, courier)
    ON public.customer_orders TO retail_account_writer;
COMMIT;
