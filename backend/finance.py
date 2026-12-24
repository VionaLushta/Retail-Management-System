"""Authenticated aggregates and audited GBP expense management."""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.errors import InsufficientPrivilege, UndefinedColumn, UndefinedTable
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import auth, financial_performance
from .account_database import account_connection
from .routes import DB, ID, PAGE, SIZE, validate_query
from .schemas import Page

router = APIRouter(prefix='/api/finance', tags=['finance'], dependencies=[Depends(auth.check_same_origin)])
REPORT_READ = Depends(auth.require_permission('reports:read'))
EXPENSE_READ = Depends(auth.require_permission('expenses:read'))
EXPENSE_WRITE = Depends(auth.require_permission('expenses:write'))
EXPENSE_FIELDS = 'expense_id,category,description,amount,expense_date,cancelled_at'
Group = Literal['day', 'month', 'year']


class ExpenseInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    expense_date: date = Field(ge=date(1900, 1, 1), le=date(9998, 12, 31))


class Expense(ExpenseInput):
    expense_id: int
    cancelled_at: datetime | None


class SeriesPoint(BaseModel):
    period: date
    order_count: int
    order_value: Decimal


class ExpensePoint(BaseModel):
    period: date
    amount: Decimal


class OrderedProduct(BaseModel):
    product_id: int
    stock_code: str
    description: str | None
    quantity: int


class FinanceReport(BaseModel):
    start: date
    end: date
    group: Group
    customer_count: int
    product_count: int
    order_count: int
    order_value: Decimal
    currency: Literal['GBP','EUR'] = 'GBP'
    cancelled_order_count: int | None
    cancelled_order_value: Decimal | None
    orders: list[SeriesPoint]
    top_products: list[OrderedProduct]
    expenses: list[ExpensePoint] | None
    expense_total: Decimal | None


def period(start, end, group):
    last = end or datetime.now(timezone.utc).date()
    if last > date(9998, 12, 31) or last < date(1900, 1, 1):
        raise HTTPException(422, 'Date outside the supported range.')
    first = start or last - timedelta(days=29)
    if first > last or first < date(1900, 1, 1):
        raise HTTPException(422, 'Invalid date range.')
    buckets = {'day': (last-first).days + 1,
               'month': (last.year-first.year)*12 + last.month-first.month + 1,
               'year': last.year-first.year + 1}
    if buckets[group] > 366:
        raise HTTPException(422, 'Select a shorter range or a larger grouping.')
    return first, last


@router.get('/report', response_model=FinanceReport, dependencies=[REPORT_READ, Depends(validate_query)])
def report(db: DB, start: date | None = None, end: date | None = None, group: Group = 'month', currency: Literal['GBP','EUR']='GBP'):
    return read_report(db, start, end, group, currency=currency, allow_writer=True)


def read_report(db, start, end, group, *, currency='GBP', allow_writer=False):
    first, last = period(start, end, group)
    next_day = last + timedelta(days=1)
    lower = datetime.combine(first, time.min, tzinfo=timezone.utc)
    upper = datetime.combine(next_day, time.min, tzinfo=timezone.utc)
    counts = db.execute("""SELECT
        (SELECT count(*) FROM public.users WHERE role='customer') AS customer_count,
        (SELECT count(*) FROM public.products) AS product_count,
        has_column_privilege(current_user,'public.customer_orders','status','SELECT')
            AS cancellation_reporting,
        EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('public.customer_orders')
                AND attname='currency' AND NOT attisdropped) AS native_currency,
        (SELECT bool_and(has_column_privilege(current_user,'public.customer_orders',field,'SELECT'))
         FROM unnest(ARRAY['order_id','created_at','total','items']) AS fields(field))
            AS order_reporting""").fetchone()
    if not counts.pop('order_reporting', True):
        if not allow_writer:
            raise InsufficientPrivilege('Order reporting columns are unavailable.')
        # Some local profiles grant order history only to the restricted writer.
        with account_connection() as writer:
            return read_report(writer, start, end, group, currency=currency)
    cancellation_reporting = counts.pop('cancellation_reporting')
    native = counts.pop('native_currency',False)
    currency_filter = ' AND currency=%s' if native else (' AND false' if currency=='EUR' else '')
    date_args = (lower,upper,currency) if native else (lower,upper)
    cancellation_columns = """, count(order_id) FILTER (WHERE status = 'cancelled') AS cancelled_order_count,
        coalesce(sum(total) FILTER (WHERE status = 'cancelled'), 0.00) AS cancelled_order_value""" if cancellation_reporting else ""
    order_rows = db.execute(f"""SELECT date_trunc(%s, created_at AT TIME ZONE 'UTC')::date AS period,
        count(order_id) AS order_count, sum(total) AS order_value{cancellation_columns}
        FROM public.customer_orders
        WHERE created_at >= %s AND created_at < %s{currency_filter} GROUP BY 1 ORDER BY 1""",
        (group, *date_args)).fetchall()
    products = db.execute(f"""SELECT item.product_id, max(item.stock_code) AS stock_code,
        max(item.description) AS description, sum(item.quantity) AS quantity
        FROM public.customer_orders o CROSS JOIN LATERAL
        jsonb_to_recordset(o.items) AS item(product_id bigint, stock_code text, description text, quantity int)
        WHERE o.created_at >= %s AND o.created_at < %s{currency_filter}
        GROUP BY item.product_id ORDER BY quantity DESC, item.product_id ASC LIMIT 5""",
        date_args).fetchall()
    expense_rows = None
    if db.execute("SELECT to_regclass('public.expenses') IS NOT NULL AS available").fetchone()['available']:
        expense_rows = db.execute("""SELECT date_trunc(%s, expense_date::timestamp)::date AS period,
            sum(amount) AS amount FROM public.expenses
            WHERE cancelled_at IS NULL AND expense_date >= %s AND expense_date < %s
            GROUP BY 1 ORDER BY 1""", (group, first, next_day)).fetchall()
    return dict(**counts, start=first, end=last, group=group,currency=currency,
                order_count=sum(row['order_count'] for row in order_rows),
                order_value=sum((row['order_value'] for row in order_rows), Decimal('0.00')),
                cancelled_order_count=sum(row['cancelled_order_count'] for row in order_rows) if cancellation_reporting else None,
                cancelled_order_value=sum((row['cancelled_order_value'] for row in order_rows), Decimal('0.00')) if cancellation_reporting else None,
                orders=order_rows, top_products=products, expenses=expense_rows,
                expense_total=None if expense_rows is None else
                sum((row['amount'] for row in expense_rows), Decimal('0.00')))


@router.get('/performance', response_model=financial_performance.FinancialReport,
            dependencies=[Depends(validate_query)],
            responses={200: {'content': {'text/csv': {'schema': {'type': 'string'}},
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':
                    {'schema': {'type': 'string', 'format': 'binary'}}}}})
def performance(start: date | None = None, end: date | None = None,
                group: Group = 'month', currency: Literal['GBP','EUR'] = 'GBP',
                format: Literal['json','csv','xlsx'] = 'json', user=REPORT_READ):
    first, last = period(start, end, group)
    try:
        # The existing restricted operational account is the only role with ledger SELECT.
        with account_connection() as db:
            db.execute('SET TRANSACTION READ ONLY')
            report = financial_performance.read_performance(db, first, last, group, currency,
                expense_access=auth.has_permission(user['role'], 'expenses:read'))
            if format == 'json':
                report['quality'] = db.execute(
                    financial_performance.QUALITY_SQL, (currency, first, last)
                ).fetchone()
    except (UndefinedTable, UndefinedColumn, InsufficientPrivilege) as exc:
        raise HTTPException(503, 'Financial performance reporting is unavailable.') from exc
    if format == 'json':
        return report
    data, media_type = financial_performance.export_performance(report, format)
    return Response(data, media_type=media_type, headers={
        'Content-Disposition': f'attachment; filename="retail-financial-{currency}.{format}"',
        'Cache-Control': 'no-store'})

@router.get('/expenses', response_model=Page[Expense], dependencies=[EXPENSE_READ, Depends(validate_query)])
def expenses(db: DB, page: PAGE = 1, page_size: SIZE = 12,
             status: Literal['active', 'cancelled', 'all'] = 'active'):
    where = {'active': ' WHERE cancelled_at IS NULL', 'cancelled': ' WHERE cancelled_at IS NOT NULL',
             'all': ''}[status]
    total = db.execute('SELECT count(expense_id) AS total FROM public.expenses' + where).fetchone()['total']
    items = db.execute('SELECT ' + EXPENSE_FIELDS + ' FROM public.expenses' + where +
                       ' ORDER BY expense_date DESC,expense_id DESC LIMIT %s OFFSET %s',
                       (page_size, (page-1)*page_size)).fetchall()
    return dict(items=items, total=total, page=page, page_size=page_size)


def require_active_admin(db, actor):
    row = db.execute('SELECT role,is_active FROM public.users WHERE user_id=%s FOR UPDATE',
                     (actor['user_id'],)).fetchone()
    if not row or not row['is_active'] or row['role'] != 'super_admin':
        raise HTTPException(403, 'Expense management requires a current administrator.')


@router.post('/expenses', response_model=Expense, status_code=201, dependencies=[Depends(auth.same_origin)])
def create_expense(payload: ExpenseInput, actor=EXPENSE_WRITE):
    with account_connection() as db:
        require_active_admin(db, actor)
        return db.execute('''INSERT INTO public.expenses (category,description,amount,expense_date,updated_by)
            VALUES (%s,%s,%s,%s,%s) RETURNING ''' + EXPENSE_FIELDS,
            (payload.category, payload.description, payload.amount, payload.expense_date, actor['user_id'])).fetchone()


def change_expense(expense_id, actor, query, params):
    with account_connection() as db:
        require_active_admin(db, actor)
        row = db.execute(query + ' WHERE expense_id=%s AND cancelled_at IS NULL RETURNING ' + EXPENSE_FIELDS,
                         (*params, actor['user_id'], expense_id)).fetchone()
        if row:
            return row
        if db.execute('SELECT expense_id FROM public.expenses WHERE expense_id=%s', (expense_id,)).fetchone():
            raise HTTPException(409, 'Cancelled expenses cannot be modified.')
        raise HTTPException(404, 'Expense not found.')


@router.patch('/expenses/{expense_id}', response_model=Expense, dependencies=[Depends(auth.same_origin)])
def edit_expense(expense_id: ID, payload: ExpenseInput, actor=EXPENSE_WRITE):
    return change_expense(expense_id, actor, '''UPDATE public.expenses
        SET category=%s,description=%s,amount=%s,expense_date=%s,updated_by=%s''',
        (payload.category, payload.description, payload.amount, payload.expense_date))


@router.delete('/expenses/{expense_id}', response_model=Expense, dependencies=[Depends(auth.same_origin)])
def cancel_expense(expense_id: ID, actor=EXPENSE_WRITE):
    return change_expense(expense_id, actor, 'UPDATE public.expenses SET cancelled_at=clock_timestamp(),updated_by=%s', ())
