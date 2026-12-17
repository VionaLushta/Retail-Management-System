-- Apply after 002 checkout, 004 order status and the selected 007 inventory.
-- 005 history, 010 status and native currency grants may already be present.
BEGIN;
SET LOCAL lock_timeout = '5s';

DO $bi$
BEGIN
    IF to_regclass('public.customer_orders') IS NULL OR
       NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('public.products')
                   AND attname='stock_quantity' AND NOT attisdropped) THEN
        RAISE EXCEPTION 'Apply checkout, order status and the selected inventory migrations before 014';
    END IF;
END;
$bi$;

GRANT SELECT (order_id, created_at, status, items, total) ON public.customer_orders TO retail_api_readonly;
DO $bi$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='public.customer_orders'::regclass
               AND attname='currency' AND NOT attisdropped) THEN
        GRANT SELECT (currency) ON public.customer_orders TO retail_api_readonly;
    END IF;
END;
$bi$;
CREATE INDEX IF NOT EXISTS customer_orders_bi_created_at_idx ON public.customer_orders (created_at);

DO $bi$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_index i
        JOIN pg_class c ON c.oid=i.indexrelid
        JOIN pg_am am ON am.oid=c.relam
        JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=i.indkey[0]
        WHERE i.indexrelid=to_regclass('public.customer_orders_bi_created_at_idx')
          AND i.indrelid='public.customer_orders'::regclass AND i.indisvalid
          AND am.amname='btree' AND i.indnkeyatts=1 AND i.indnatts=1 AND i.indpred IS NULL
          AND a.attname='created_at'
    ) THEN
        RAISE EXCEPTION 'Unexpected BI date index definition';
    END IF;
END;
$bi$;
COMMIT;
