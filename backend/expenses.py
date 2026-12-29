"""Local expense workflow. Every mutation and its audit record share one transaction."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import require_permission, same_origin
from .expense_database import expense_connection

router = APIRouter(prefix='/api/expenses', tags=['expenses'])
read = Depends(require_permission('expenses:read'))
manage = Depends(require_permission('expenses:manage'))
review = Depends(require_permission('expenses:review'))
pay = Depends(require_permission('expenses:pay'))
origin = Depends(same_origin)
Id = Annotated[int, Path(gt=0, le=9223372036854775807)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=2)]
Currency = Annotated[str, StringConstraints(pattern=r'^[A-Z]{3}$')]
Status = Literal['draft', 'submitted', 'approved', 'rejected']
EXPENSE_FIELDS = '''e.expense_id,e.title,e.description,e.category_id,c.name AS category,
    e.supplier_id,s.name AS supplier,e.amount::text AS amount,e.currency,e.expense_date,
    e.approval_status,e.created_by,e.decided_by,e.decided_at,e.payment_method,e.paid_at,
    e.archived_at,e.created_at,e.updated_at'''
EXPENSE_FROM = ''' FROM retail_expense.expenses e
    JOIN retail_expense.categories c USING (category_id)
    LEFT JOIN retail_expense.suppliers s USING (supplier_id)'''


class Payload(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Expense(Payload):
    title: Title
    description: str | None = Field(default=None, max_length=4000)
    category_id: int = Field(gt=0, le=9223372036854775807)
    supplier_id: int | None = Field(default=None, gt=0, le=9223372036854775807)
    amount: Amount
    currency: Currency
    expense_date: date


class Decision(Payload):
    status: Literal['approved', 'rejected']
    note: str | None = Field(default=None, max_length=2000)


class Payment(Payload):
    method: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Named(Payload):
    name: Title


class Budget(Payload):
    category_id: int = Field(gt=0, le=9223372036854775807)
    period_start: date
    period_kind: Literal['monthly', 'annual']
    amount: Amount
    currency: Currency


def filter_expenses(actor, status=None, start=None, end=None, search=None):
    if start and end and start > end:
        raise HTTPException(422, 'Invalid expense date range.')
    where, params = ['e.archived_at IS NULL'], []
    if actor['role'] == 'expense_manager':
        where.append('e.created_by=%s')
        params.append(actor['user_id'])
    for condition, value in [('e.approval_status=%s', status), ('e.expense_date>=%s', start),
                             ('e.expense_date<=%s', end), ('strpos(lower(e.title),lower(%s))>0', search)]:
        if value is not None:
            where.append(condition)
            params.append(value)
    return ' WHERE ' + ' AND '.join(where), params


def audit(db, actor, action, identifier, resource='expense'):
    db.execute('''INSERT INTO retail_expense.audit_logs (actor_id,action,resource,resource_id)
        VALUES (%s,%s,%s,%s)''', (actor['user_id'], action, resource, identifier))


def record_transition(db, actor, expense_id, status, note=None):
    db.execute('''INSERT INTO retail_expense.approval_history (expense_id,actor_id,status,note)
        VALUES (%s,%s,%s,%s)''', (expense_id, actor['user_id'], status, note))
    audit(db, actor, status, expense_id)


def require_change(cursor):
    row = cursor.fetchone()
    if not row:
        raise HTTPException(409, 'This expense is unavailable or its state has changed.')
    return row


def expense_values(db, payload):
    for table, key, value in [('categories', 'category_id', payload.category_id),
                              ('suppliers', 'supplier_id', payload.supplier_id)]:
        if value is not None and not db.execute(sql.SQL(
                'SELECT 1 FROM {} WHERE {}=%s AND archived_at IS NULL'
                ).format(sql.Identifier('retail_expense', table), sql.Identifier(key)), (value,)).fetchone():
            raise HTTPException(422, 'Invalid or archived expense category or supplier.')
    return (payload.title, payload.description, payload.category_id, payload.supplier_id,
            payload.amount, payload.currency, payload.expense_date)


@router.get('')
def list_expenses(actor=read, status: Status | None = None, start: date | None = None,
                  end: date | None = None, search: Annotated[str | None, Query(max_length=200)] = None,
                  page: Annotated[int, Query(ge=1, le=100000)] = 1):
    where, params = filter_expenses(actor, status, start, end, search)
    with expense_connection() as db:
        summary = db.execute('''SELECT e.currency,e.approval_status,
            (e.paid_at IS NOT NULL) AS paid,count(*) AS count,sum(e.amount)::text AS amount'''
            + EXPENSE_FROM + where + ' GROUP BY 1,2,3 ORDER BY 1,2,3', params).fetchall()
        items = db.execute('SELECT ' + EXPENSE_FIELDS + EXPENSE_FROM + where
            + ' ORDER BY e.expense_date DESC,e.expense_id DESC LIMIT 12 OFFSET %s',
            [*params, (page-1)*12]).fetchall()
        return {'items': items, 'summary': summary, 'page': page, 'page_size': 12,
                'total': sum(row['count'] for row in summary)}


@router.get('/lookups')
def lookups(actor=read):
    with expense_connection() as db:
        categories = db.execute('''SELECT category_id,name FROM retail_expense.categories
            WHERE archived_at IS NULL ORDER BY name''').fetchall()
        suppliers = db.execute('''SELECT supplier_id,name FROM retail_expense.suppliers
            WHERE archived_at IS NULL ORDER BY name''').fetchall()
        return {'categories': categories, 'suppliers': suppliers}


@router.post('/lookups/{kind}', dependencies=[origin], status_code=201)
def create_lookup(kind: Literal['categories', 'suppliers'], payload: Named, actor=manage):
    if kind == 'categories' and len(payload.name) > 120:
        raise HTTPException(422, 'Category name must be at most 120 characters.')
    identifier = {'categories': 'category_id', 'suppliers': 'supplier_id'}[kind]
    with expense_connection(write=True) as db:
        row = db.execute(sql.SQL('INSERT INTO {} (name) VALUES (%s) ON CONFLICT DO NOTHING RETURNING {},name')
                         .format(sql.Identifier('retail_expense', kind), sql.Identifier(identifier)),
                         (payload.name,)).fetchone()
        if not row:
            raise HTTPException(409, 'This name already exists.')
        audit(db, actor, 'created', row[identifier], kind)
        return row


@router.get('/budgets')
def budgets(actor=read):
    with expense_connection() as db:
        return db.execute('''SELECT b.budget_id,b.category_id,c.name AS category,b.period_start,b.period_kind,
            b.currency,b.amount::text AS amount,coalesce(actual.amount,0)::text AS actual,
            (b.amount-coalesce(actual.amount,0))::text AS remaining,
            round(coalesce(actual.amount,0)*100/b.amount,2)::text AS utilization
            FROM retail_expense.budgets b JOIN retail_expense.categories c USING (category_id)
            LEFT JOIN LATERAL (
                SELECT sum(e.amount) AS amount FROM retail_expense.expenses e
                WHERE e.category_id=b.category_id AND e.currency=b.currency AND e.approval_status='approved'
                AND e.archived_at IS NULL AND e.expense_date>=b.period_start
                AND e.expense_date < b.period_start + CASE b.period_kind
                    WHEN 'monthly' THEN interval '1 month' ELSE interval '1 year' END
            ) actual ON TRUE ORDER BY b.period_start DESC,b.budget_id DESC LIMIT 500''').fetchall()


@router.post('/budgets', dependencies=[origin], status_code=201)
def create_budget(payload: Budget, actor=manage):
    period = payload.period_start
    if period.day != 1 or (payload.period_kind == 'annual' and period.month != 1):
        raise HTTPException(422, 'Use the first day of the month, or January 1 for an annual budget.')
    with expense_connection(write=True) as db:
        if not db.execute('''SELECT 1 FROM retail_expense.categories
                WHERE category_id=%s AND archived_at IS NULL''', (payload.category_id,)).fetchone():
            raise HTTPException(422, 'Invalid or archived expense category.')
        row = db.execute('''INSERT INTO retail_expense.budgets
            (category_id,period_start,period_kind,amount,currency,created_by)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING budget_id''',
            (payload.category_id, period, payload.period_kind, payload.amount,
             payload.currency, actor['user_id'])).fetchone()
        if not row:
            raise HTTPException(409, 'A budget already exists for that category, period and currency.')
        audit(db, actor, 'created', row['budget_id'], 'budget')
        return row


@router.get('/audit')
def audit_log(actor=review):
    with expense_connection() as db:
        return db.execute('''SELECT audit_id,actor_id,action,resource,resource_id,occurred_at
            FROM retail_expense.audit_logs ORDER BY audit_id DESC LIMIT 100''').fetchall()


@router.get('/export.csv')
def export_expenses(actor=read, status: Status | None = None, start: date | None = None,
                    end: date | None = None, search: Annotated[str | None, Query(max_length=200)] = None):
    where, params = filter_expenses(actor, status, start, end, search)
    with expense_connection() as db:
        rows = db.execute('''SELECT e.expense_id,e.title,c.name AS category,e.expense_date,
            e.amount::text AS amount,e.currency,e.approval_status,e.paid_at'''
            + EXPENSE_FROM + where + ' ORDER BY e.expense_date DESC,e.expense_id DESC LIMIT 10001',
            params).fetchall()
    if len(rows) > 10000:
        raise HTTPException(422, 'Narrow the date range to export at most 10,000 expenses.')
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['Expense ID', 'Title', 'Category', 'Date', 'Amount', 'Currency', 'Approval', 'Paid at'])
    for row in rows:
        values = [('\'' + field if isinstance(field, str) and field.lstrip().startswith(('=', '+', '-', '@'))
                   else field) for field in row.values()]
        writer.writerow(values)
    return Response(stream.getvalue(), media_type='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="expenses.csv"'})


@router.get('/{expense_id}')
def details(expense_id: Id, actor=read):
    where, params = filter_expenses(actor)
    with expense_connection() as db:
        row = db.execute('SELECT ' + EXPENSE_FIELDS + EXPENSE_FROM + where + ' AND e.expense_id=%s',
                         [*params, expense_id]).fetchone()
        if not row:
            raise HTTPException(404, 'Expense not found.')
        row['history'] = db.execute('''SELECT actor_id,status,note,occurred_at FROM retail_expense.approval_history
            WHERE expense_id=%s ORDER BY approval_event_id''', (expense_id,)).fetchall()
        return row


@router.post('', dependencies=[origin], status_code=201)
def create_expense(payload: Expense, actor=manage):
    with expense_connection(write=True) as db:
        row = db.execute('''INSERT INTO retail_expense.expenses
            (title,description,category_id,supplier_id,amount,currency,expense_date,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING expense_id,approval_status''',
            (*expense_values(db, payload), actor['user_id'])).fetchone()
        audit(db, actor, 'created', row['expense_id'])
        return row


@router.put('/{expense_id}', dependencies=[origin])
def edit_expense(expense_id: Id, payload: Expense, actor=manage):
    with expense_connection(write=True) as db:
        row = require_change(db.execute('''UPDATE retail_expense.expenses
            SET title=%s,description=%s,category_id=%s,supplier_id=%s,amount=%s,currency=%s,
                expense_date=%s,updated_at=now()
            WHERE expense_id=%s AND created_by=%s AND approval_status='draft' AND archived_at IS NULL
            RETURNING expense_id,approval_status''', (*expense_values(db, payload), expense_id, actor['user_id'])))
        audit(db, actor, 'edited', expense_id)
        return row


@router.post('/{expense_id}/archive', dependencies=[origin])
def archive_expense(expense_id: Id, actor=manage):
    with expense_connection(write=True) as db:
        row = require_change(db.execute('''UPDATE retail_expense.expenses SET archived_at=now(),updated_at=now()
            WHERE expense_id=%s AND created_by=%s AND approval_status IN ('draft','rejected')
            AND archived_at IS NULL RETURNING expense_id''', (expense_id, actor['user_id'])))
        audit(db, actor, 'archived', expense_id)
        return row


@router.post('/{expense_id}/submit', dependencies=[origin])
def submit_expense(expense_id: Id, actor=manage):
    with expense_connection(write=True) as db:
        row = require_change(db.execute('''UPDATE retail_expense.expenses SET approval_status='submitted',updated_at=now()
            WHERE expense_id=%s AND created_by=%s AND approval_status='draft' AND archived_at IS NULL
            RETURNING expense_id,approval_status''', (expense_id, actor['user_id'])))
        record_transition(db, actor, expense_id, 'submitted')
        return row


@router.post('/{expense_id}/decision', dependencies=[origin])
def decide_expense(expense_id: Id, payload: Decision, actor=review):
    if payload.status == 'rejected' and not (payload.note or '').strip():
        raise HTTPException(422, 'Enter a reason for rejection.')
    with expense_connection(write=True) as db:
        row = require_change(db.execute('''UPDATE retail_expense.expenses
            SET approval_status=%s,decided_by=%s,decided_at=now(),updated_at=now()
            WHERE expense_id=%s AND created_by<>%s AND approval_status='submitted' AND archived_at IS NULL
            RETURNING expense_id,approval_status''',
            (payload.status, actor['user_id'], expense_id, actor['user_id'])))
        record_transition(db, actor, expense_id, payload.status, payload.note)
        return row


@router.post('/{expense_id}/payment', dependencies=[origin])
def record_payment(expense_id: Id, payload: Payment, actor=pay):
    with expense_connection(write=True) as db:
        row = require_change(db.execute('''UPDATE retail_expense.expenses
            SET payment_method=%s,paid_at=now(),paid_by=%s,updated_at=now()
            WHERE expense_id=%s AND (%s OR created_by=%s) AND approval_status='approved'
            AND paid_at IS NULL AND archived_at IS NULL RETURNING expense_id,paid_at''',
            (payload.method, actor['user_id'], expense_id, actor['role']=='super_admin', actor['user_id'])))
        audit(db, actor, 'payment_recorded', expense_id)
        return row
