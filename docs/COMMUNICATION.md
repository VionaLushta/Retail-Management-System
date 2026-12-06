# Retail Studio communication

The shared React communication center is available at /admin/messages, /logistics-manager/messages and /store/account/support. Notification history is available in each workspace and through its header bell. The interface polls every eight seconds. Staff conversations and customer support use separate scopes in the same service.

## Install and verify

Apply reviewed migration `database/migrations/012_communication.sql` to an authorized development database as its migration owner. It adds three tables with restricted column grants for the existing account writer. It does not modify any existing users or records.

```powershell
psql -X -v ON_ERROR_STOP=1 -f database/migrations/012_communication.sql
$env:RETAIL_COMMUNICATION_ORDER_ALERTS = 'true'
powershell -File tools/start_local.ps1
```

Set the environment variable in the backend launcher environment after applying migration 012. Message and support alerts work with the migration alone. The flag enables transactional order and shipment alerts. Restart the backend to load the new routes. The launcher opens /admin.

The isolated verification command provisions a temporary loopback-only PostgreSQL cluster:

```powershell
.\.venv\Scripts\python.exe -B -m tools.verify_communication --pg-bin 'C:/Program Files/PostgreSQL/18/bin'
```

## API and data handling

- `GET /api/communication/staff` returns an allowed staff directory. Customers cannot access it.
- `GET|POST /api/communication/threads` lists scoped threads or creates a conversation. Lists support search, archives and pagination.
- `GET|POST /api/communication/threads/{thread_id}/messages` reads or sends messages. New messages use client-generated IDs for retry safety. Replies reference a message in the same conversation.
- `POST /api/communication/threads/{thread_id}/read` marks inbound messages and associated alerts as read. `PATCH /api/communication/threads/{thread_id}` archives or reopens the calling member's conversation.
- `GET /api/communication/threads/{thread_id}/attachments/{message_id}` checks membership and returns a download. PNG, JPEG and PDF are limited to 1 MiB. The server checks encoding, length and signature and serves the file as a download with a generated filename. A malware scanner and external document preview are not installed.
- `GET /api/communication/notifications` returns a role-scoped inbox, unread notification totals, an independent unread-message total and paginated history. Reading an alert does not mark its message read; opening the conversation updates message and linked alert read states. `POST /api/communication/notifications/read` marks one or all alerts as read.

Message alerts are committed alongside the message. Order alerts come from checkout, order confirmation and updates, courier registration, delivery changes, failures, and cash collection. The unique recipient/event key prevents duplicate alerts on retries. Customer order references are checked for ownership. Staff archive state is private to each participant.

The Super Admin header and sidebar reuse this same center and API as Logistics. Synthetic demo mode shows the navigation but clearly states that it has no live messages or alerts; it never fabricates unread counts.

## Remaining integrations

Support threads go to one active Super Admin. Assignment to Logistics and a team-wide support queue need explicit additional membership with per-member read state. Shipment quick actions open internal conversations for delivery problems and address corrections. Direct customer contact by Logistics requires the delegated support workflow. Dedicated return requests, card settlement, email, SMS and malware scanning remain separate integrations. Migration 012 was verified on disposable PostgreSQL and was not applied to the shared development database.
