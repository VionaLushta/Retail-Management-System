"""Operational financial report, using only the canonical invoice and settlement ledger."""
from datetime import date
from decimal import Decimal
from typing import Literal
import csv
from io import BytesIO, StringIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from pydantic import BaseModel


# Each source is aggregated independently before joining time buckets. This prevents
# one invoice or order from being multiplied by its payment/refund events.
REPORT_SQL = """
WITH bounds AS (
    SELECT %(start)s::date AS first, %(end)s::date AS last,
           %(group)s::text AS grouping, %(currency)s::text AS currency,
           %(expenses)s::boolean AS show_expenses
), buckets AS (
    SELECT generate_series(date_trunc(b.grouping,b.first::timestamp),
        date_trunc(b.grouping,b.last::timestamp),
        CASE b.grouping WHEN 'day' THEN interval '1 day'
             WHEN 'month' THEN interval '1 month' ELSE interval '1 year' END)::date AS period
    FROM bounds b
), orders AS (
    SELECT date_trunc(b.grouping,o.created_at AT TIME ZONE 'UTC')::date AS period,
           count(*) AS order_count, sum(o.total) AS order_value,
           count(*) FILTER (WHERE o.status='cancelled') AS cancelled_order_count
    FROM public.customer_orders o CROSS JOIN bounds b
    WHERE o.currency=b.currency
      AND o.created_at >= b.first::timestamp AT TIME ZONE 'UTC'
      AND o.created_at < (b.last+1)::timestamp AT TIME ZONE 'UTC'
    GROUP BY 1
), issued AS (
    SELECT date_trunc(b.grouping,i.issued_at AT TIME ZONE 'UTC')::date AS period,
           i.order_id, i.total, o.status
    FROM public.operational_invoices i JOIN public.customer_orders o USING(order_id)
    CROSS JOIN bounds b
    WHERE i.currency=b.currency
      AND i.issued_at >= b.first::timestamp AT TIME ZONE 'UTC'
      AND i.issued_at < (b.last+1)::timestamp AT TIME ZONE 'UTC'
), invoice_totals AS (
    SELECT i.period, sum(i.total) AS invoiced_amount,
           sum(CASE WHEN i.status='cancelled' THEN 0 ELSE i.total-coalesce(p.paid,0) END)
               AS outstanding_balance
    FROM issued i
    LEFT JOIN LATERAL (
        SELECT sum(e.amount) AS paid FROM public.operational_payment_events e
        WHERE e.order_id=i.order_id AND e.kind='payment'
    ) p ON true
    GROUP BY 1
), settlements AS (
    SELECT date_trunc(b.grouping,e.recorded_at AT TIME ZONE 'UTC')::date AS period,
           sum(e.amount) FILTER (WHERE e.kind='payment') AS collected_payments,
           sum(e.amount) FILTER (WHERE e.kind='refund') AS refunds
    FROM public.operational_payment_events e
    JOIN public.operational_invoices i USING(order_id) CROSS JOIN bounds b
    WHERE i.currency=b.currency
      AND e.recorded_at >= b.first::timestamp AT TIME ZONE 'UTC'
      AND e.recorded_at < (b.last+1)::timestamp AT TIME ZONE 'UTC'
    GROUP BY 1
), expenses AS (
    SELECT date_trunc(b.grouping,e.expense_date::timestamp)::date AS period, sum(e.amount) AS expenses
    FROM public.expenses e CROSS JOIN bounds b
    WHERE b.show_expenses AND e.cancelled_at IS NULL
      AND e.expense_date BETWEEN b.first AND b.last
    GROUP BY 1
)
SELECT t.period, coalesce(o.order_count,0) AS order_count,
       coalesce(o.order_value,0) AS order_value,
       coalesce(o.cancelled_order_count,0) AS cancelled_order_count,
       coalesce(i.invoiced_amount,0) AS invoiced_amount,
       coalesce(i.outstanding_balance,0) AS outstanding_balance,
       coalesce(s.collected_payments,0) AS collected_payments,
       coalesce(s.refunds,0) AS refunds,
       CASE WHEN b.show_expenses THEN coalesce(e.expenses,0) END AS expenses
FROM buckets t CROSS JOIN bounds b LEFT JOIN orders o USING(period)
LEFT JOIN invoice_totals i USING(period) LEFT JOIN settlements s USING(period)
LEFT JOIN expenses e USING(period)
ORDER BY t.period
"""

MONEY_FIELDS = ('order_value', 'invoiced_amount', 'collected_payments',
                'outstanding_balance', 'refunds', 'net_collections', 'expenses')
COUNT_FIELDS = ('order_count', 'cancelled_order_count')
FIELDS = ('order_value', 'invoiced_amount', 'collected_payments', 'outstanding_balance',
          'refunds', 'net_collections', 'order_count', 'cancelled_order_count',
          'cancellation_rate', 'expenses')
LABELS = ('Order value', 'Invoiced amount', 'Collected payments', 'Outstanding balance',
          'Refunds', 'Net collections', 'Orders', 'Cancelled orders', 'Cancellation rate (%)',
          'Expenses (GBP)')
NOTES = ('Operational orders by creation date, invoices by issue date, payments and refunds by ledger event date, UTC. '
         'Order value includes cancellations; invoiced amount is gross issued including void invoices. '
         'Outstanding is the current unpaid balance of invoices issued in the selected period, excluding cancelled orders; '
         'refunds do not reopen a balance. Cancellation rate uses current order status. '
         'Expenses are active GBP records by expense date; unavailable for EUR or users without expense access. '
         'Imported historical invoices, legacy payments and unconfirmed delivery collections are excluded.')


class FinancialMetrics(BaseModel):
    order_count: int
    cancelled_order_count: int
    order_value: Decimal
    invoiced_amount: Decimal
    collected_payments: Decimal
    outstanding_balance: Decimal
    refunds: Decimal
    net_collections: Decimal
    cancellation_rate: Decimal | None
    expenses: Decimal | None


class FinancialPeriod(FinancialMetrics):
    period: date


# Check each order once, using the entire payment history for its invoice.
QUALITY_SQL = """
SELECT count(*) FILTER (WHERE i.order_id IS NULL AND
           o.status IN ('confirmed','processing','shipped','delivered')) AS missing_invoices,
       count(*) FILTER (WHERE i.total <> o.total OR
           i.total <> lines.subtotal + i.delivery_fee) AS total_mismatches,
       count(*) FILTER (WHERE payments.paid > i.total) AS overpayments,
       count(*) FILTER (WHERE payments.refunded > coalesce(payments.paid, 0)) AS excess_refunds,
       count(*) FILTER (WHERE i.currency <> o.currency) AS currency_mismatches
FROM public.customer_orders o
LEFT JOIN public.operational_invoices i USING(order_id)
LEFT JOIN LATERAL (
    SELECT coalesce(sum(item.quantity * item.unit_price), 0) AS subtotal
    FROM jsonb_to_recordset(i.items) AS item(quantity integer, unit_price numeric)
) lines ON true
LEFT JOIN LATERAL (
    SELECT sum(amount) FILTER (WHERE kind='payment') AS paid,
           sum(amount) FILTER (WHERE kind='refund') AS refunded
    FROM public.operational_payment_events WHERE order_id=i.order_id
) payments ON true
WHERE o.currency=%s AND o.created_at >= %s::date::timestamp AT TIME ZONE 'UTC'
  AND o.created_at < (%s::date+1)::timestamp AT TIME ZONE 'UTC'
"""


class QualityChecks(BaseModel):
    missing_invoices: int
    total_mismatches: int
    overpayments: int
    excess_refunds: int
    currency_mismatches: int


class FinancialReport(BaseModel):
    quality: QualityChecks
    start: date
    end: date
    group: Literal['day','month','year']
    currency: Literal['GBP','EUR']
    expense_currency: Literal['GBP']
    summary: FinancialMetrics
    rows: list[FinancialPeriod]
    notes: str


def cancellation_rate(count, cancelled):
    return (Decimal(cancelled) * 100 / count).quantize(Decimal('0.01')) if count else None


def read_performance(db, first, last, group, currency, *, expense_access):
    rows = db.execute(REPORT_SQL, dict(start=first, end=last, group=group, currency=currency,
                                      expenses=expense_access and currency == 'GBP')).fetchall()
    for row in rows:
        row['net_collections'] = row['collected_payments'] - row['refunds']
        row['cancellation_rate'] = cancellation_rate(row['order_count'], row['cancelled_order_count'])
    summary = {key: sum(row[key] for row in rows) for key in COUNT_FIELDS}
    for key in MONEY_FIELDS:
        summary[key] = (None if key == 'expenses' and (not expense_access or currency != 'GBP')
                        else sum((row[key] for row in rows), Decimal(0)))
    summary['cancellation_rate'] = cancellation_rate(summary['order_count'], summary['cancelled_order_count'])
    for row in [summary, *rows]:
        for key in (*MONEY_FIELDS, 'cancellation_rate'):
            if row[key] is not None:
                row[key] = format(row[key], '.2f')
    return dict(start=first, end=last, group=group, currency=currency,
                expense_currency='GBP', summary=summary, rows=rows, notes=NOTES)


def export_performance(report, file_format):
    headers = ('Period (UTC)', 'Currency', *LABELS)
    records = [('Total', report['currency'], *(report['summary'][key] for key in FIELDS))]
    records.extend((row['period'].isoformat(), report['currency'], *(row[key] for key in FIELDS))
                   for row in report['rows'])
    metadata = [('From (inclusive)', report['start'].isoformat()),
                ('Through (inclusive)', report['end'].isoformat()), ('Group', report['group']),
                ('Definitions', report['notes'])]
    if file_format == 'csv':
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow((*headers, *(label for label, _ in metadata)))
        writer.writerows((*record, *(value for _, value in metadata)) for record in records)
        return output.getvalue().encode('utf-8-sig'), 'text/csv'
    book = Workbook()
    sheet = book.active
    sheet.title = 'Financial performance'
    sheet.append(headers)
    for record in records:
        # Preserve numeric Excel cells, while keeping the API's exact decimal strings.
        sheet.append([*record[:2], *(Decimal(value) if value is not None else None for value in record[2:])])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for index in range(1, len(headers)+1):
        sheet.column_dimensions[get_column_letter(index)].width = max(18, len(headers[index-1])+2)
    sheet.freeze_panes = 'C2'
    about = book.create_sheet('Definitions')
    for row in metadata:
        about.append(row)
    return _save_book(book), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _save_book(book):
    output = BytesIO()
    book.save(output)
    return output.getvalue()
