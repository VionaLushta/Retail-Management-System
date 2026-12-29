# Kafka on a fresh checkout

Use Python 3.12, the Node version specified in frontend/package.json, Chrome and Docker Desktop with Linux containers and Compose. Start in the repository root in a fresh PowerShell session without an application environment file or production variables. The disposable test generates its own database credentials. Keep ports 55432, 19092 and 58122 free.

~~~powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt httpx2==2.16.0
$env:PYTHONUTF8='1'
.venv/Scripts/python.exe -B tools/run_tests.py --offline
Set-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
Set-Location ..
.venv/Scripts/python.exe -B tools/test_stream.py --browser --outage
~~~

The last command starts PostgreSQL 18.7 and a private broker, exercises checkout, stock, delivery, payments, analytics and WebSocket updates, then pauses and resumes that broker. It stops its containers on exit. To explore the synthetic dashboard, replace --browser with --present and keep --outage. Close the dashboard to finish. This fixture provides quantity adjustments only. The normal store retains the inventory ledger.

For normal local operation follow the main README for the store. With no stream configuration the store runs independently. For an already provisioned local stream set RETAIL_STREAM_ENV=development and RETAIL_KAFKA_BROKERS=127.0.0.1:9092. Supply RETAIL_STREAM_READER_DSN only to the API using a direct PostgreSQL session. Supply RETAIL_STREAM_PUBLISHER_DSN and RETAIL_STREAM_CONSUMER_DSN separately to the corresponding workers. Keep credentials outside version control. Start the local broker with docker compose -f compose.kafka.yml up -d broker. Run python -m backend.stream_worker topics once, then python -m backend.stream_worker publisher and python -m backend.stream_worker consumer in separate activated terminals. Sign in as Super Admin and open /app/intelligence/live.

## Independent database histories

The main migration sequence retains 021 order lifecycle and 022 through 028 for access, profiles and checkout. Local historical IDs 021 onboarding, 022 stream and 023 stream indexes belong to a different history. Never mark a main migration complete by matching its number. Onboarding and cancellation fixes remain outside this Kafka package.

For an existing installation inspect database/stream_checks.sql and database/stream_preflight.sql in read-only sessions. Compare actual columns, keys, shipment constraint, triggers, owners, grants and index definitions. A stream trigger collision is expected on an installed database. Preserve existing data, baseline, outbox, offsets, cancellation and inventory triggers. Do not replay installation, baseline or role creation. Stop on partial state. Confirm status_history and the lifecycle handler separately from account_status. Check the main grants individually. A missing lifecycle change requires separate review of existing shipment statuses and note_order_stage before rollout.

For a new disposable store only, validate source compatibility after the main schema is ready. Use database/stream_roles.sql once, database/stream/022_stream.sql, database/stream/023_stream_read_indexes.sql and database/stream_permissions.sql in order with psql ON_ERROR_STOP enabled. For populated sources keep writes paused throughout setup and run database/stream_baseline.sql once before resuming. Verify privileges and indexes before enabling workers. The two stream SQL files stay outside automatic migrations. No application startup executes them.
