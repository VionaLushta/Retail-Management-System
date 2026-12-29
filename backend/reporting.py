"""Read-only historical sales reporting for authorized staff."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import require_permission
from .routes import DB

router = APIRouter(prefix='/api/reports', dependencies=[Depends(require_permission('reports:read'))])


class SalesGroup(BaseModel):
    label: str
    total: Decimal


class TopProduct(BaseModel):
    product_id: int
    stock_code: str
    description: str | None
    units: int
    total: Decimal


class RecentInvoice(BaseModel):
    invoice_id: int
    invoice_no: str
    invoice_date: datetime
    country: str | None
    total: Decimal


class SalesSummary(BaseModel):
    total_products: int
    total_customers: int
    invoice_count: int
    cancellation_count: int
    gross_sales: Decimal
    returns: Decimal
    net_sales: Decimal
    monthly: list[SalesGroup]
    countries: list[SalesGroup]
    top_products: list[TopProduct]
    recent: list[RecentInvoice]


def summarize_sales(db, start: date | None, end: date | None):
    if (start and end and start > end) or end == date.max:
        raise HTTPException(422, 'Invalid reporting date range.')
    conditions, params = [], []
    if start:
        conditions.append('i.invoice_date >= %s')
        params.append(datetime.combine(start, time.min))
    if end:
        conditions.append('i.invoice_date < %s')
        params.append(datetime.combine(end + timedelta(days=1), time.min))
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    invoices = ' FROM public.invoices i' + where
    lines = ' FROM public.invoices i JOIN public.invoice_items l ON l.invoice_id=i.invoice_id'
    amount = 'l.quantity*l.unit_price'
    cancellation = "upper(substring(i.invoice_no, 1, 1))='C'"
    positive_sale = f'NOT ({cancellation}) AND l.quantity>0 AND l.unit_price>0'
    counts = db.execute(f'''SELECT count(*) AS invoice_count,
        count(*) FILTER (WHERE {cancellation}) AS cancellation_count
        {invoices}''', params).fetchone()
    catalog = db.execute('''SELECT (SELECT count(*) FROM public.products) AS total_products,
        (SELECT count(*) FROM public.customers) AS total_customers''').fetchone()
    totals = db.execute(f'''SELECT coalesce(sum({amount}) FILTER (WHERE {positive_sale}), 0) AS gross_sales,
        coalesce(sum(abs({amount})) FILTER (WHERE {cancellation} OR l.quantity<0 OR l.unit_price<0), 0) AS returns
        {lines}{where}''', params).fetchone()
    signed = f'CASE WHEN {positive_sale} THEN {amount} ELSE -abs({amount}) END'
    monthly = db.execute(f'''SELECT to_char(i.invoice_date, 'YYYY-MM') AS label,
        sum({signed}) AS total {lines}{where} GROUP BY 1 ORDER BY 1''', params).fetchall()
    countries = db.execute(f'''SELECT coalesce(nullif(trim(i.country), ''), 'Unknown') AS label,
        sum({signed}) AS total {lines}{where} GROUP BY 1 ORDER BY 2 DESC, 1''', params).fetchall()
    products = db.execute(f'''SELECT p.product_id,p.stock_code,p.description,
        sum(l.quantity) AS units,sum({amount}) AS total
        {lines} JOIN public.products p ON p.product_id=l.product_id{where}
        {'AND' if where else 'WHERE'} {positive_sale}
        GROUP BY p.product_id,p.stock_code,p.description ORDER BY units DESC,p.product_id LIMIT 10''', params).fetchall()
    recent = db.execute(f'''SELECT i.invoice_id,i.invoice_no,i.invoice_date,i.country,
        coalesce((SELECT sum({signed}) FROM public.invoice_items l WHERE l.invoice_id=i.invoice_id), 0) AS total
        {invoices} ORDER BY i.invoice_date DESC,i.invoice_id DESC LIMIT 10''', params).fetchall()
    return dict(**counts, **catalog, **totals,
                net_sales=totals['gross_sales'] - totals['returns'],
                monthly=monthly, countries=countries, top_products=products, recent=recent)


@router.get('/sales', response_model=SalesSummary)
def sales_summary(db: DB, start: date | None = None, end: date | None = None):
    return summarize_sales(db, start, end)
