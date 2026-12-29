-- Migration owner provisions these login identities separately, without membership or CREATE.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
DO $$ BEGIN
 IF (SELECT nspowner FROM pg_catalog.pg_namespace WHERE nspname='retail_stream') <> current_user::regrole THEN
   RAISE EXCEPTION 'Use the stream schema owner';
 END IF;
END $$;
GRANT USAGE ON SCHEMA retail_stream TO retail_publisher,retail_consumer,retail_stream_reader;
SET LOCAL search_path=pg_catalog,pg_temp;
GRANT SELECT,UPDATE(state,attempts,due,published) ON retail_stream.outbox TO retail_publisher;
GRANT INSERT,SELECT,UPDATE ON retail_stream.health TO retail_publisher,retail_consumer;
GRANT SELECT ON retail_stream.outbox TO retail_consumer;
GRANT INSERT,SELECT ON retail_stream.facts,retail_stream.failures TO retail_consumer;
GRANT INSERT,SELECT,UPDATE(events,net,units) ON retail_stream.minute_totals TO retail_consumer;
GRANT SELECT ON retail_stream.minute_totals TO retail_stream_reader;
GRANT SELECT ON retail_stream.history,retail_stream.facts,retail_stream.failures,retail_stream.health,retail_stream.outbox TO retail_stream_reader;
CREATE FUNCTION retail_stream.current_driver(k text) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog,pg_temp AS $$
 SELECT assigned_user_id FROM public.logistics_shipments WHERE order_id=k::bigint
$$;
REVOKE ALL ON FUNCTION retail_stream.current_driver(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION retail_stream.current_driver(text) TO retail_stream_reader;
COMMIT;
