# Retail Studio communication

The shared React communication center is available at /admin/messages, /logistics-manager/messages, /courier/messages, and /store/account/support. Notification history is available in each workspace and through its header bell. The interface polls every eight seconds. Staff conversations and customer support use separate scopes in the same service.

## Install and verify

Apply reviewed migration `database/migrations/012_communication.sql` to an authorized development database as its migration owner. It adds three tables with restricted column grants for the existing account writer. It does not modify any existing users or records. Apply migration 019 after the existing communication schema to enable the updated mailbox.

```powershell
psql -X -v ON_ERROR_STOP=1 -f database/migrations/012_communication.sql
psql -X -v ON_ERROR_STOP=1 -f database/migrations/019_communication_folders.sql
$env:RETAIL_COMMUNICATION_ORDER_ALERTS = 'true'
powershell -File tools/start_local.ps1
```

Set the environment variable in the backend launcher environment after applying migration 012. Message and support alerts work with the migration alone. The flag enables transactional order and shipment alerts. Restart the backend to load the new routes. The launcher opens /admin.

The isolated verification command provisions a temporary loopback-only PostgreSQL cluster:

```powershell
.\.venv\Scripts\python.exe -B -m tools.verify_communication --pg-bin 'C:/Program Files/PostgreSQL/18/bin'
```

## API and data handling

- `GET /api/communication/staff` returns active recipients allowed for the caller and supports a name `search` filter. Super Admin can look up customers, logistics managers, individual couriers, and other Super Admin accounts. Logistics and couriers can contact Super Admin. Customers contact support without directory access.
- `GET|POST /api/communication/threads` lists scoped threads or creates a conversation. Lists support search, archives, pagination, and `mailbox=inbox|sent|all`. Inbox groups received messages by conversation. Sent groups messages authored by the caller. `GET /api/communication/threads/{thread_id}` supplies conversation metadata for deep links.
- `GET|POST /api/communication/threads/{thread_id}/messages` reads or sends messages. New messages use client-generated IDs for retry safety. Replies reference a message in the same conversation.
- `POST /api/communication/threads/{thread_id}/read` marks inbound messages and associated alerts as read. `PATCH /api/communication/threads/{thread_id}` archives or reopens the calling member's conversation.
- `GET /api/communication/threads/{thread_id}/attachments/{message_id}` checks membership and returns a download. PNG, JPEG and PDF are limited to 1 MiB. The server checks encoding, length and signature and serves the file as a download with a generated filename. A malware scanner and external document preview are not installed.
- `GET /api/communication/notifications` returns a role-scoped inbox, unread notification totals, an independent unread-message total and paginated history. Reading an alert does not mark its message read; opening the conversation updates message and linked alert read states. `POST /api/communication/notifications/read` marks one or all alerts as read.

Message alerts are committed alongside the message. Order alerts come from checkout, order confirmation and updates, courier registration, delivery changes, failures, and cash collection. The unique recipient/event key prevents duplicate alerts on retries. Customer order references are checked for ownership. Staff archive state is private to each participant.

The Super Admin header and sidebar reuse this same center and API as Logistics. Synthetic demo mode offers a local compose preview with demo recipients and no live delivery, stored history or unread counts.

## Remaining integrations

Customer-initiated support goes to one active Super Admin. A Super Admin can also start a private support conversation with an active customer. Assignment to Logistics and a team-wide support queue need explicit additional membership with per-member read state. Shipment quick actions open internal conversations for delivery problems and address corrections. Direct customer contact by Logistics requires the delegated support workflow. Dedicated return requests, card settlement, email, SMS and malware scanning remain separate integrations. Migration 012 was verified on disposable PostgreSQL and was not applied to the shared development database.

## Authenticated browser audit

Set `RETAIL_COMMUNICATION_BROWSER=1` before the verification command above. Set
`RETAIL_TEST_BROWSER` to the local Chromium executable if Chrome is unavailable.
The harness adds isolated test accounts with Argon2 passwords and starts a
loopback FastAPI server and Vite proxy. The browser uses real login cookies and
HTTP requests, with no intercepted API responses. The test queries PostgreSQL
after the browser exits and writes screenshots and message evidence under
`local-artifacts/communication-audit/`.

### Audit results

- Six separate browser contexts signed in through the real authentication endpoint. Super Admin exchanged messages with Customer, Courier and Logistics Manager. A separate customer could not read or reply to the conversations or download their attachment. A read-only administrator received HTTP 403 for the messaging API.
- The browser verified recipient search, Inbox and Sent Messages, order references, an unread notification arriving without a refresh, and a PNG download byte-for-byte. It also verified that an authenticated customer could see the same conversation after page reload and after logout followed by a new sign-in.
- A direct PostgreSQL query returned the six sent messages and replies across three conversations. Four message rows belong to conversations linked to order 501. One row carries the uploaded attachment. Evidence comes from the disposable database and contains test identities only.
- The database check also exercised duplicate retries, per-person archives, read receipts, customer order ownership and notification rollback. This audit did not use the active database or validate the hosted deployment.

## Mail workspace and attachment review

The mailbox shows Inbox, Sent, Unread, Starred, and Archived conversations.
A conversation can appear in both Inbox and Sent after a two-way exchange.
Search matches conversation subjects and participant names. Opening an unread
thread marks incoming messages read. The list also provides an explicit
mark-as-read action. The composer is a modal and the mobile view switches
between mailbox and reading pane.

Migration `019_communication_folders.sql` adds independent star flags for the
two participants and grants the existing writer column-level updates for those
flags. Existing archive state, messages, and attachments stay in place. Apply
019 to an approved database before using the updated live mailbox. No migration
is needed to open the isolated demo composer.

Attachment previews show type and size for saved files, and name and size for
a file selected locally. Uploaded bytes are served only through an authenticated,
participant-scoped attachment download. No uploaded HTML, SVG, PDF or image
is rendered inline by the workspace. Existing validation accepts PNG, JPEG and
PDF up to 1 MiB decoded, checks bounded Base64 and the declared format signature,
and uses a generated filename, no MIME sniffing, and no-store caching. The
isolated test rejects malformed Base64, MIME/signature mismatches, unsupported
types and oversize encoded attachments, and compares an allowed download
byte-for-byte. File signatures identify a format and do not detect malicious
content.

Before enabling file uploads on a public deployment, provision a request-body
ceiling at the edge that accommodates the Base64 and JSON overhead, and decide
on a scanner and retention policy. A scanner integration should quarantine
new bytes, scan them in an isolated worker, record findings and signature
version, allow download only after a clean verdict, and fail closed on scanner
errors. This release has no scanner or verdict gate and does not forward any
attachments to third-party services.

The earlier 424 passing backend tests came from `--offline` (426 reported,
two skips). The full `--all` run reported 432 tests, with 429 passing and three
skip entries. The offline runner excluded six named PostgreSQL integration
cases, five of which passed in the full run. The remaining excluded case is
the synthetic invoice fixture test, which was skipped in the full run. No
backend test definitions were removed.
