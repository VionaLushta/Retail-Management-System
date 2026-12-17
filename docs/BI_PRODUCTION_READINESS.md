# Retail Studio Phase 3 production readiness

## Decision

Staging integration passed on the main inventory profile and on a profile using
the exact PR #2 inventory and storefront SQL at
`5dfe7f4a3b98d6d955029522c55bf18bebc7c4a8`. Keep production changes on hold.
The configured PostgreSQL 18.6 database has 25,851 historical invoices and 538,438
invoice items. It has no operational order table, stock column or return ledger.
The audit used a verified read-only connection. A complete active logical
backup was not taken because its restricted role can read zero of eight
public sequences. The owner or approved backup operator must provide that
backup, separately from the tested disposable backups.

## Migration audit and release sequence

Migrations are identified by complete filenames. Identical numeric prefixes are
not interchangeable. Use an applied-file ledger with checksums and compare the
target's actual schema and grants before choosing pending files.

| Main migration(s) | Function and ordering |
| --- | --- |
| 001 account security and writer grants | Add credential versions and reset tokens. Apply security before granting the writer access. The grant file assumes the reviewed roles and neondb already exist. |
| 002 account role grant and customer orders | Writer role assignment and checkout tables. The order schema requires the base users/products schema. |
| 003 delivery details, 004 order status/profile and team | Recipient and courier precede order status and profile grants. Team grants depend on users. |
| 005 delivery location and history | Add optional coordinates after 004. Read history depends on checkout and status grants. |
| 006 catalog activation and finance | Catalog activation is dataset-pinned and opt-in. Finance depends on users and the writer role. |
| 007 product inventory | Adds available stock and the reservation/cancellation triggers. Select exactly one 007 variant. |
| 008 catalog management | Adds optimistic revision and product grants after inventory. |
| 009 customer management and logistics | Adds customer metadata/revisions and shipping tables/roles. Depends on base customers, users and orders. |
| 010 Kosovo storefront and report status | Adds native currency and addresses, and the order status read grant. |
| 011 security, 012 communication, 013 product pricing | Add sessions/audit, messaging and pricing. Communication depends on operational orders. Pricing depends on products. |
| 014 BI live orders | Requires operational orders, status and stock. Grants only reviewed order columns and verifies the date index definition. Existing native currency is included when present. |
| 015 order returns | Requires users, products and delivered orders. Adds an append-only physical return ledger and a narrowly executable writer function. |

PR #2 substitutes its 007 for main 007 and adds its distinct 008 inventory
history, 009 inventory operations and 010 storefront invoice migrations. Do
not apply both 007 files or run the PR #2 upgrade over an existing main-007
deployment without a separately reviewed trigger migration. The staging PR
profile starts with PR #2's 007 and adds the remaining main extensions with
their full filenames. The PR source's different API modules were not merged.
Staging used this workspace's API with the exact PR migration SQL.

The 006 activation script is tied to reviewed product IDs and prices. It was
audited and deliberately excluded from fixture staging. Production application
checkout now projects only the pricing columns available to the restricted
writer. The former whole-row projection returned permission denied in staging.

## Staging evidence

Both profiles restored a custom-format pre-migration backup into a second
isolated database and reconciled a fixture historical invoice. Their upgrade
paths applied 014 and 015 without touching the active database. Checkout and
order actions used FastAPI with PostgreSQL writer/read roles, test identities,
and outbound email disabled. Authentication transport, SMTP, carrier systems,
and a production Neon cutover were outside this test.

- Two concurrent checkouts competed for the same five available units. One
  succeeded and the other received a conflict before overselling.
- Customer order details, confirmation, processing, shipment, delivery and
  cancellation were tested through existing endpoints. Repeated cancellation
  did not release units twice.
- A physically received return was recorded once for a repeated request ID.
  An over-return was rejected. Restock changed the available stock atomically
  with recording the return. The operation does not issue a payment refund.
- A fresh BI request displayed committed orders, cancelled counts, return
  units and restocked units. Operational dates and currency are separate from
  imported historical GBP invoices. PR #2 generated invoices are excluded
  from historical BI.
- Stock snapshots show separate PR reservation and replenishment fields where
  present. Availability is already net of reservations. BI does not add
  prospective receipts to base stock or deduct reservations a second time.

## Monitoring and model readiness

The Super Admin Model Performance view checks live relation and grant
availability, stock and returns capabilities, and order data quality. The
read-only command below is suitable for a scheduled process with the approved
read profile. Alert on failing quality counters, missing expected capabilities,
execution errors, or absence of a run. No production schedule has been created.

    .venv/Scripts/python.exe -B -m tools.check_bi_readiness

Live order-count models are evaluated on demand using chronological holdouts.
Candidate readiness requires both a prior selection fold and a nonzero
evaluation denominator. Candidate evaluation does not automatically promote a
model. Production accuracy, coverage and model promotion await sufficient
actual orders. Basic quality checks cover item-array shape, totals and statuses
in the last 365 complete UTC days plus today. They do not reconcile external payment
refunds or carrier events.

## Production and rollback checklist

1. Approve the target and select its migration profile. Capture applied-file
   checksums, role/column grants, constraints, trigger definitions, counts,
   sequence positions and index definitions.
2. Use the approved owner/backup service to produce an encrypted, access
   controlled consistent backup including sequence state and required role
   metadata. Restore to a separate target and reconcile data before proceeding.
3. Rehearse on a sanitized clone with production-like volume. Confirm index
   locking, SQL timeouts, and role/TLS preflight. Coordinate 014 index creation
   during an approved window or prebuild the same index concurrently under
   the database owner and then use 014 to validate it.
4. Coordinate binaries and grants so the strict runtime allowlist can accept
   the new schema. Keep writers disabled during the release verification
   window. Test admin and customer sessions, an order, available stock,
   cancellation or physical return, current BI visibility and read-only roles.
5. To roll back, disable writes and return intake first. Switch application
   code back after reverting only the new grant delta captured in step 1.
   In particular, an older strict read profile cannot see a new
   order_returns relation grant. Revoke the return function's execute grant
   before re-enabling writers if return intake must stay disabled. Leave
   committed return data and stock movements intact.
6. Do not reverse physical movements by dropping the return ledger or restore
   over the active target. In a disaster, restore to a new database, reconcile
   subsequent operational events and get approval before changing traffic.
   Index cleanup and any retained ledger archival are separate owner actions.

Rehearse both profiles with the installed PostgreSQL binary directory.

    .venv/Scripts/python.exe -B -m tools.verify_bi_staging --postgres-bin "C:/Program Files/PostgreSQL/18/bin" --profile main
    .venv/Scripts/python.exe -B -m tools.verify_bi_staging --postgres-bin "C:/Program Files/PostgreSQL/18/bin" --profile pr2

No migrations were applied to an application database, and nothing was merged
or deployed.


## Regression results

The complete backend run reported 425 passed and three skipped. The frontend
run reported 56 passed and a successful build. Additional return access
checks denied anonymous, customer, supervisor, finance and logistics callers
before writer access. Screenshots and readiness captures in
`local-artifacts/bi-phase3` are explicitly marked as isolated test data.
