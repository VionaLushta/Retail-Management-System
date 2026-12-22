# Retail Studio AI & Business Intelligence

## Audit before implementation

- FastAPI already provides server-side role dependencies and repeatable-read, SELECT-only PostgreSQL transactions. The React admin shell has a separate role policy and a synthetic demo mode.
- The configured local PostgreSQL holds 25,851 invoices from 2010-12-01 through 2011-12-09. The canonical facts are invoices and invoice_items, joined by invoice ID, with product/customer IDs and original GBP line prices. Customer IDs are nullable. Invoice dates are timestamps without time zone. Date and join indexes exist in the checked-in schema.
- The local products table has no stock_quantity. Migration 007 adds it on installations with inventory. The analytics workspace must preserve unknown stock separately from zero and retain demand estimates when stock is missing.
- Existing reports and operational orders have separate semantics. This workspace analyzes imported invoice facts and explicitly identifies historical cutoffs and current stock snapshots.

## Implementation sequence

1. Add the read-only analytics repository and role-protected API. Implement and test calendar-day sales forecasting using rolling-origin evaluation and a weekly naive baseline.
2. Add and test RFM, choosing explicit mutually exclusive business rules and excluding unidentified customers from segmentation.
3. Add and test purchase-history recommendations and market baskets with observed co-purchase counts, confidence and lift. Bound pair generation per invoice and disclose the covered sample.
4. Add and test stock demand from recent historical purchase rates and evaluate against later known unit demand. Compare against stock only where available.
5. Add and test cumulative revenue ABC classification, prior-period robust transaction anomaly scoring and missing-data handling.
6. Integrate the dashboard in the existing admin shell, reuse same-origin session handling and add interactive reports and exports. Exercise module results against PostgreSQL and verify role enforcement, responsive views and exported files.

All SQL is read-only. Use parameterized timestamp bounds and existing indexes, cap query windows and pair cardinality, and validate against the existing database. No database migration, merge or deployment is part of this change.

## Verification on the configured PostgreSQL dataset

The forecast default window ran from 2010-12-09 to 2011-12-08. The dataset
also contains a partial final date, 2011-12-09, which advanced reports include.
Models project from the selected data cutoff, so the default forecasts are
historical simulations. There is no recent invoice series in this database.

| Horizon | Sales MAE per day | Sales WAPE | Weekly naive WAPE | Unit demand MAE per SKU | Unit demand WAPE |
| --- | ---: | ---: | ---: | ---: | ---: |
| 7 days | £12,012.26 | 21.80% | 26.95% | 41.60 | 63.98% |
| 30 days | £12,946.60 | 24.92% | 25.98% | 119.07 | 47.89% |
| 90 days | £18,999.13 | 43.87% | 45.24% | 360.64 | 58.80% |

WAPE divides total absolute error by total absolute observed volume. It is
undefined when all actuals are zero. Nine earlier rolling folds selected the
eight-week weekday-average sales model at each horizon. The final holdout at each
horizon was reserved for evaluation. Model projections used history through the
selected cutoff after evaluation. Inventory used daily average units over the 28
days before its cutoff, projected to the selected horizon, and was evaluated at
the same chronological boundaries as the sales models. The holdouts ended on
2011-12-08. Stock availability could not be tested on the configured schema.

Recommendations achieved 5.54% macro precision@25 and 10.95% macro recall@25 on
novel products purchased from 2011-11-09 through 2011-12-08. Thirteen of 20
customers sampled on training data had a novel purchase in the holdout. This is
a small-sample diagnostic and does not estimate prospective commercial lift.
Anomaly scores are calibrated on earlier invoices. The dataset has no verified
anomaly labels, so there is no measured detection precision or recall.

Pair calculations covered 14,738 qualifying invoices in the default window and
excluded 4,406 with more than 30 distinct qualifying products. Product pairs
are expanded inside each invoice to avoid a large line-item self-join. Measured
local query round trips were about 0.5–7.4 seconds, with market basket highest.
Every query uses the existing restricted connection and invoice date/join
indexes. No schema, index, grant or data changes were made.

Run `.venv/Scripts/python.exe -B -m tools.verify_bi --live --ranking` to check
the eight modules and reproduce the historical recommendation evaluation.
