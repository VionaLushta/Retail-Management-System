# Financial performance analytics

Base: `398902c`. Local feature branch: `feature/financial-performance-analytics`.

## Scope and definitions

Open **Reports & analytics → Financial performance** as Super Admin or Supervisor.
The existing Order reports view and Business Intelligence pages retain their own
queries, historical data definitions and access policies. The new report uses the
operational invoice and payment ledger introduced by migration 018, without
schema changes, additional privileges, new dependencies, or production writes.

| KPI | Source | Date basis |
| --- | --- | --- |
| Order value | customer_orders.total, including cancellations | UTC creation date |
| Invoiced amount | operational_invoices.total, gross issued including void invoices | UTC issue date |
| Collected payments | operational_payment_events, kind=payment | UTC recorded date |
| Refunds | operational_payment_events, kind=refund | UTC recorded date |
| Net collections | Collected payments minus refunds | UTC recorded date |
| Outstanding balance | Current invoice total minus all recorded payments, excluding cancelled orders | Invoice issue-date cohort |
| Cancellation rate | Currently cancelled orders divided by orders placed | UTC creation date |
| Expenses | Active expense records, GBP only | Expense date |

Outstanding follows the current operational billing rule, including its treatment
of refunds. It reports the current balance of the selected invoice cohort. Cancellation rate also uses current order status.
Different event dates explain why order, invoice and payment totals may differ
within a filtered period. Legacy imported invoices and legacy payments are not
included in operational financial performance. Reconciled operational payments
are counted through their canonical ledger entries only. A collection flag or a
payment method alone is not evidence of money received. No profit is inferred.

Currency filtering is explicit for orders, invoices and their payment ledger.
Expenses remain GBP because the existing expense schema has no currency field.
EUR and Supervisor expense totals are null.
No orders gives a null cancellation rate. A weighted cancellation rate is
calculated from total counts.

The API runs the KPI and quality queries in one read-only REPEATABLE READ
transaction on the existing restricted operational account. Both queries
see the same committed snapshot. The account already has ledger SELECT. No grants
are added. Orders, invoices and payment events are aggregated independently
before joining period buckets, avoiding fan-out and monetary double counting.
All API monetary values are decimal strings. CSV and Excel are generated from
the same query and permissions using the applied filters. A fresh export reads
the current committed state. CSV has a rectangular header and a labelled Total
row; analysis consumers should select the period rows for reaggregation. The Excel
workbook includes a Definitions sheet.

## Financial checks

The JSON report includes five counts below the KPIs. Each count covers orders
created in the selected UTC dates and currency. A single order can appear in
multiple checks. CSV and Excel contain the performance metrics.

- Missing invoice for confirmed, processing, shipped or delivered orders.
- Invoice total differs from the order total or from the sum of stored line
  prices times quantities plus delivery. Stored prices already include discounts.
- Total payments exceed the invoice total.
- Refunds exceed payments.
- Invoice and order currencies differ. Payment events inherit invoice currency.

The SQL uses a left join to keep orders with missing invoices. Two lateral
aggregations calculate one line subtotal and one payment summary per invoice.
The checks use the full payment history, including events after the selected dates.
The report only reads data and counts exceptions for review.

The isolated PostgreSQL test returned five zero counts for valid data. After
introducing synthetic discrepancies, it found one missing invoice, two total
mismatches, one overpayment, one excess refund and one currency mismatch.
The EUR order checks stayed at zero. The 50,000-order benchmark below measures
the original KPI query separately.

## Consistency and performance

In the isolated PostgreSQL rehearsal, a second connection committed a EUR 40
payment between the KPI and quality queries. Both reads retained the same
snapshot and the outstanding balance stayed at EUR 40. A fresh report showed
EUR 0 outstanding. Isolation is set before the first privilege check.

Five sequential local reads over 50,000 orders, invoices and payment events
took 739.4 ms median and 1,139.2 ms maximum for the five checks together.
The KPI query in the same run took 1,360.3 ms median and 2,000.4 ms maximum.
These are local query measurements. The Neon read-only compatibility check
validated the four tables, 18 required column privileges and both SQL queries
with zero returned business rows.

## Verification

Synthetic January 31 to February 2 fixture:

| KPI | GBP | EUR |
| --- | ---: | ---: |
| Order value | 165.00 | 60.00 |
| Invoiced amount | 140.00 | 60.00 |
| Collected payments | 105.00 | 20.00 |
| Outstanding balance | 50.00 | 40.00 |
| Refunds | 50.00 | 5.00 |
| Net collections | 55.00 | 15.00 |
| Cancellation rate | 33.33% | 0% |
| Expenses | 12.00 | unavailable |

A receipt from an earlier invoice is included by its payment date; a synthetic
legacy completed payment of 500 is excluded. Multiple payments and refunds,
negative daily net collections, midnight UTC boundaries, empty buckets,
cancelled expenses, all groupings and unauthorized roles were checked.

- Backend offline regression: 443 tests, 441 passed and two existing opt-in skips.
- Frontend: 57 passed, no failures or skips, Node 22.24.0.
- Build and npm audit: passed, zero npm vulnerabilities reported. The existing mixed-import build warning remains.
- All 26 main migration manifest entries match; no migration added.
- Microsoft Edge, FastAPI and disposable local PostgreSQL: 65 route/control
  checks on six authenticated workspaces, no browser JavaScript errors. Financial
  GBP/EUR KPIs, real CSV/XLSX downloads, Supervisor expense privacy and mobile
  layout passed. Existing authentication, delivery, billing and BI flows were also exercised.
- A 50,000-order/invoice/payment-event benchmark validated totals and completed five
  sequential reads with median 600.4 ms and maximum 649.1 ms in the final
  measurement. This measures local SQL and result transformation,
  without WAN network latency.

The benchmark fixture initially used a local timestamp and was corrected to
explicit UTC. Loading large benchmark data before the existing browser checks
also changed invoice pagination; the benchmark now runs after browser checks.
The generated OpenAPI snapshot was updated after the initial regression identified
the added route. The two ordinary backend skips retain their existing opt-in gates.

To repeat on a fresh local PostgreSQL instance (Windows installation):

```powershell
.\.venv\Scripts\python.exe -B tools/run_tests.py --offline
.\.venv\Scripts\python.exe -B -m tools.verify_bi_staging --postgres-bin 'C:/Program Files/PostgreSQL/18/bin' --profile main --financial --browser
```

The rehearsal creates and stops its own temporary PostgreSQL cluster, uses
synthetic records and blocks SMTP. It never connects to a configured Neon target.
GitHub Actions runs the offline checks on pushes to main.
