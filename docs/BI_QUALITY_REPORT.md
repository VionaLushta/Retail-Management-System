# BI quality and integration plan

- Compare sales models on the same rolling origins and untouched final holdouts.
  Compare SKU demand models against the existing 28-day baseline. Retain the
  original purchase-series and recommendation evaluation definitions for comparison.
- Use migration 007 stock and its reservation semantics. Read live order facts
  separately from imported GBP invoices, with UTC order dates and native currency.
  Keep access SELECT-only. Verify unmigrated and migrated behavior independently.
- Generate PDFs server-side from the same filtered reports. Add method explanations
  and a performance view backed by measured evaluation, with bounded historical caching.
- Review PR #2 metadata if available and verify against checked-in inventory and
  ordering contracts. Do not apply migrations to the configured database or merge.

## Implementation and evaluation

### Data integration

PR #2 was verified at head 5dfe7f4a3b98d6d955029522c55bf18bebc7c4a8.
That branch adds an operational inventory ledger and creates WEB invoices from
orders. Available stock is already reduced when orders reserve it. BI reads
that value directly and excludes both WEB references and linked order invoices
from the historical source. BI does not deduct reservations again, include
expected deliveries in available stock, or treat order value as collected payment.

Live reports use UTC order dates and group by native currency. Older GBP-only
schemas are supported when the currency column is absent. An existing currency
column must be readable to use the live source. Cancelled order value and units
are excluded, and cancellation counts remain visible. Live inventory projects
non-cancelled order units over the selected complete-day window. Prospective
live model accuracy, lead-time information and pricing currency conversion are
outside the available evidence.

Migration 014 adds only a read grant for the fields used by BI and a date index.
On a database with a native currency column, it grants read access to that
column as well. There are no stock updates, record rewrites, or schema changes
to existing columns. The migration was verified on disposable local PostgreSQL,
including the exact PR #2 migrations 007, 008 and 009 and the main-branch
reservation implementation. The existing configured database was queried
read-only and lacks both the order table and the stock column.

### Forecast comparison

All final holdouts ended 2011-12-08. Sales model selection used nine prior rolling
origins per horizon. Inventory used two prior horizon-sized test windows to
choose among 14-, 28- and 56-day unit averages. Final inventory scoring uses
the same SKU cohort as the previous model for a fair comparison.

| Horizon | Sales WAPE before | Sales WAPE after | Daily sales MAE before | Daily sales MAE after | Inventory WAPE before | Inventory WAPE after | Unit MAE per SKU before / after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 days | 21.80% | 18.49% | £12,012.26 | £10,185.31 | 63.98% | 63.98% | 41.60 / 41.60 |
| 30 days | 24.92% | 24.77% | £12,946.60 | £12,869.09 | 47.89% | 49.95% | 119.07 / 124.17 |
| 90 days | 43.87% | 43.87% | £18,999.13 | £18,999.13 | 58.80% | 58.80% | 360.64 / 360.64 |

Recency-weighted weekday averages won sales validation at 7 and 30 days.
The 90-day model stayed with an eight-week weekday average. The 56-day inventory
average won the earlier 30-day validation but underperformed the 28-day average
on the final holdout. The holdout was preserved as a measurement rather than
used to reselect the model. Sales and unit demand remain historical simulations.

### Recommendation comparison

Twenty repeat buyers were sampled deterministically using the 120 days before
each holdout. Metrics average precision and recall for customers who bought
at least one new item in the next 30 days. The earlier 2011-10-10 to 2011-11-08
validation had 11 eligible customers. User neighbors led that sample with 12.00%
precision@25 and 7.18% recall@25 and were selected before the final interval.
The final 2011-11-09 to 2011-12-08 holdout had 13 eligible customers.

| Model | Final precision@25 | Final recall@25 |
| --- | ---: | ---: |
| Previous co-purchase ranker | 5.54% | 10.95% |
| Customer neighbors, selected | 5.54% | 12.82% |
| Item cosine similarity | 6.77% | 11.12% |
| Popularity | 3.38% | 8.23% |
| Weighted hybrid | 4.92% | 6.58% |

Customer neighborhoods and item similarities use binary purchase interactions
from identified customers. Popularity provides a deterministic fallback when
a selected model has no affinity signal. Product explanations show the
evidence behind the selected strategy. The benchmark is a small historical
sample and does not measure sales uplift.

### Delivery and verification

The Super Admin tab reports evaluation dates, holdout dates, data coverage,
model comparisons and limitations. The report endpoint generates paginated
PDF downloads with the same filtered values as the CSV and Excel exports.
It uses ReportLab 4.5.1, the same pin as PR #2.

Historical analytics results use an in-process LRU cache capped at 48 results
and a three-minute TTL, keyed by database identity and query parameters.
Live reports and stock comparisons are always read fresh. A local two-request
check measured basket 7.368 to 0.129 seconds, forecast 1.781 to 0.140 seconds,
and performance 4.729 to 0.134 seconds from cold to warm. These are individual
local samples, and cold basket calculations remain the slowest query.

The complete read-only backend suite ran 426 tests with 423 passing and three
skips. All 56 frontend tests passed and the production build succeeded.
Browser verification used isolated Super Admin session data and actual
PostgreSQL-derived responses. It covered the performance view, responsive
layout, inventory source selection and PDF download. Both pages of the
generated sample PDF were rendered and reviewed. The disposable migration
test used test-only records and no data was seeded into the configured database.

Reproduce historical results with the following command.

    .venv/Scripts/python.exe -B -m tools.verify_bi --live --ranking

No merge, deployment or migration was performed against an application database.

## Phase 2 continuation

The existing Forecast tab now supports Retail Studio orders. It forecasts order
counts per UTC day rather than combining order amounts across currencies.
The order model uses complete days starting with the first qualifying order,
includes zero-order days inside that observed range, and requires at least
56 days plus the selected holdout horizon. Cancelled orders are excluded.

The live Inventory tab now projects the first day that expected demand exceeds
available stock, the peak unit shortfall during the horizon, and a suggested
review action. A product's order history starts with its first qualifying day
in the selected window. The model uses weekday averages over 28 completed days
when available, otherwise it uses mean observed daily demand. The displayed
observation count indicates how much evidence supports the projection.
Scheduled incoming inventory is evaluated as a separate conditional scenario
where the PR #2 receipt fields exist. Existing reservations are already deducted
from available stock. No purchase order, stock update, or notification is sent.

Sales comparisons use the same nine earlier rolling origins and final historical
holdouts as the preceding version. The added damped weekday model uses the
relative level of the last two weeks versus the preceding six weeks, clamps the
level adjustment and decays it over the forecast horizon. The regression check
also records the preceding model family's result on the same holdout.

| Horizon | Prior phase sales WAPE | Current sales WAPE | Prior daily MAE | Current daily MAE |
| --- | ---: | ---: | ---: | ---: |
| 7 days | 18.49% | 18.49% | £10,185.31 | £10,185.31 |
| 30 days | 24.77% | 20.79% | £12,869.09 | £10,800.24 |
| 90 days | 43.87% | 43.87% | £18,999.13 | £18,999.13 |

The live forecast and shortage projection were tested with isolated PostgreSQL
fixtures only. The configured analytics database still does not expose live
order and stock records. Forecasting and shortage figures from those fixtures
are correctness checks and are not business accuracy measurements. The prior
historical recommendations benchmark remains the current evidence for the
ranking strategies. No additional recommendation accuracy gain was measured
in this continuation.

Live requests reuse the relation capability probe within each request. The
historical cache still excludes all live demand and stock results. Existing
PDF downloads continue to use the same report rows as CSV and Excel.
