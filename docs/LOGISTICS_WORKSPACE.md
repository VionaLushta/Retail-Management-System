# Retail Studio Logistics

The workspace is available at `/logistics-manager` to authenticated Logistics Managers and Super Admins. It uses the existing logistics API, same-origin session, and existing permissions. Live operations depend on the account writer and logistics migration 009. Migration 010 adds optional structured address and currency columns that logistics can read when populated. The existing main-branch checkout continues using its current address format.

## Connected workflows

- **Overview and reports** show live queue counts, shipment status, and cash totals by currency. Click a status to open its shipment queue. CSV exports the current aggregate snapshot. Recent activity uses the newest 25 shipment records.
- **Orders and shipments** support order confirmation, courier assignment, shipment history, and existing status transitions. Completing a cash-on-delivery shipment requires confirming cash collection.
- **Courier companies and coverage** support adding companies and assigning Kosovo municipalities. Coverage highlights reflect configured assignments. A company entry is an operational configuration record, without a verification claim.
- **Delivery map** plots saved customer address coordinates and highlights configured courier coverage. Coordinates are destination pins. Live vehicle telemetry is unavailable. The map works with local boundary geometry and does not send addresses or coordinates to external services automatically. Opening an OpenStreetMap link is an explicit action.
- **Payments, failed deliveries, returns, and activity** use the existing shipment records. A retry uses the existing Out for delivery transition. Activity is sorted chronologically within the current shipment page.
- **Account settings** displays the signed-in profile and links to the existing password-change flow.

Search and sorting within paginated operational views apply to the loaded page. The shipment status filter runs on the server. Global search navigates between workspace pages.

## Backend integrations still needed

| Feature | Required integration |
| --- | --- |
| Internal messages, unread counts, and staff notification feed | Role-scoped conversation, notification, and read-state APIs for Super Admin and Logistics Manager |
| Customer shipment notifications | A separate customer-scoped delivery event and notification service with delivery outcomes and preferences. Staff conversation content must never enter this feed. |
| Incoming recipient and full Kosovo addresses | Order and shipment response fields for authorized recipient contact and structured addresses, including municipality, city or village, neighborhood, street, house number, separate building number, apartment and postal code. The logistics shipment API currently returns the street, city, postal code, and country. |
| Courier details and performance | Contact fields, edit/deactivation actions, verification metadata and courier-level aggregates |
| Live tracking | Authorized courier telemetry with source, timestamp and data quality metadata |
| Card-on-delivery outcomes | Provider or courier reconciliation endpoint and payment aggregates |
| Failed delivery appointments and returns | Scheduled retry dates, customer return requests, reasons and approval actions |
| Reports and auditing | Date-range and courier analytics, cross-page search/sort, and a globally paginated chronological audit feed |
| Staff profile and preferences | Staff profile edit and notification preference endpoints |

## Map data

`src/pages/logistics/kosovo-boundaries.json` contains projected, rounded paths from the geoBoundaries gbOpen XKX ADM2 simplified snapshot `XKX-ADM2-46174442`. Municipality names were matched to the application's 38 canonical names. Projection uses approximate local aspect correction, with x = (longitude − 19.98) × 249 and y = (43.31 − latitude) × 340.

Boundary data © OpenStreetMap contributors and Wambacher, via [geoBoundaries metadata](https://www.geoboundaries.org/api/current/gbOpen/XKX/ADM2/). The derived boundary paths are distributed under [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/).
