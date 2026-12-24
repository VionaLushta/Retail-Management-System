# Retail Development Catalog Restoration

Status: completed on 2026-12-24 for the isolated Neon development branch.

## Target and backup

- Project: `little-grass-18289362` (`Retail-Management-Dev`)
- Branch: `retail-development` (`br-wild-bread-ba82ry1g`)
- Database: `neondb`
- Import session identity: `retail_account_writer`; TLS enabled; read-write session
- A Neon development snapshot was created before the catalog migration/import.
- Production and `codex-write-test` were not modified.

The importer checks the Neon project and branch identity in the database session,
uses the protected development endpoint and restricted account-writer credential,
checks that the target is empty or refuses the operation, and commits the full
dataset in one transaction. It does not use the application read-only role to
write.

## Source and results

The source is the repository's original Online Retail workbook. Its SHA-256 is
`43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d`.
The importer verified all 541,909 rows against the existing product preview and
the reviewed whole-invoice exclusion policy before connecting to PostgreSQL.

| Table | Before | After | Added |
| --- | ---: | ---: | ---: |
| `products` | 0 | 4,070 | 4,070 |
| `customers` | 1 | 4,373 | 4,372 |
| `invoices` | 0 | 25,851 | 25,851 |
| `invoice_items` | 0 | 538,438 | 538,438 |

The existing customer record was preserved. Historical customer identifiers
were replaced with deterministic synthetic IDs. Only country was retained from
the source customer records; names, email addresses, phone numbers and street
addresses were not imported. Historical invoice numbers, transaction dates,
countries, quantities, source row numbers, descriptions and line prices were
retained for academic analytics.

Product `unit_price` values are labeled as historical GBP source prices, not
current offers. Development stock values are deterministic quantities from 10
through 50, totaling 121,654 units, labeled in product metadata as simulated
development inventory. No source sales quantities were treated as current
stock. Service codes `D` and `POST` were not activated for customer purchases.

## Verification

- Importer preflight reported 4,070 source products, 25,851 eligible invoices,
  538,438 eligible lines and 49 excluded invoices (3,471 rows).
- The write transaction verified exact post-import table counts, source-row
  uniqueness and invoice/product references before commit.
- A live catalog API request through the Vite proxy returned product records
  and total 3,935 visible products on page 1. The lower visible count is the
  existing API policy excluding inactive, nonpositive-price, out-of-stock, and
  service-code rows; the database contains all 4,070 source product identities.
- The storefront browser was still showing an API error in the open tab at the
  time of the last observation. The proxied catalog API itself returned the
  imported records successfully. A refreshed browser verification remains
  outstanding.
- Temporary import grants have not yet been confirmed revoked. Complete that
  owner-side permission cleanup and rerun the protected runtime/account-writer
  preflight before treating this environment as fully handed over.

## Re-running the importer

`database/restore_online_retail_dev.py` defaults to a read-only source audit.
Do not use `--apply` except against the pinned development branch with the
approved restricted writer profile and reviewed temporary column-level grants.
The importer refuses a partial or unrelated target and uses a transaction so a
failed import rolls back. Do not copy this procedure to production.

## Limitations

The workbook has no verified product photos, current commercial prices,
categories or current physical inventory. Existing illustrations remain
illustrative. The EUR operational checkout price is not inferred from GBP
historical prices, so a completed live EUR checkout requires an explicit
development pricing policy or a dedicated fixture with an approved EUR price.
