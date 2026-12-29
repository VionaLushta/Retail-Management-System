-- Apply after 022. The chronological feed and processing windows have different clocks.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path=pg_catalog,pg_temp;
CREATE INDEX IF NOT EXISTS stream_outbox_recent ON retail_stream.outbox (occurred DESC);
CREATE INDEX IF NOT EXISTS stream_processed_recent ON retail_stream.facts (processed DESC);
-- IF NOT EXISTS alone accepts a different index that happens to use our name.
DO $verify$
BEGIN
 IF EXISTS (
   SELECT FROM (VALUES ('stream_outbox_recent','outbox','occurred'),
                       ('stream_processed_recent','facts','processed')) AS v(idx,tbl,col)
   LEFT JOIN pg_index i ON i.indexrelid=to_regclass('retail_stream.'||idx)
   WHERE i.indrelid IS DISTINCT FROM to_regclass('retail_stream.'||tbl)
      OR NOT i.indisvalid OR NOT i.indisready
      OR pg_get_indexdef(i.indexrelid) IS DISTINCT FROM
         format('CREATE INDEX %I ON retail_stream.%I USING btree (%I DESC)',idx,tbl,col)
 ) THEN RAISE EXCEPTION 'Missing or incompatible stream read index'; END IF;
END $verify$;
COMMIT;
