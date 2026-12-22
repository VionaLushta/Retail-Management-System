BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE public.communication_threads
    ADD COLUMN creator_starred boolean NOT NULL DEFAULT false,
    ADD COLUMN recipient_starred boolean NOT NULL DEFAULT false;
GRANT UPDATE (creator_starred, recipient_starred)
    ON public.communication_threads TO retail_account_writer;
COMMIT;
