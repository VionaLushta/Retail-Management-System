"""Role-scoped invoice documents using the historical invoice records."""
from datetime import date, datetime
from decimal import Decimal
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg import Error, sql
from pydantic import BaseModel

from .account_database import account_connection
from .database import DatabaseAccessError
from .auth import require_permission
from .routes import DB, ID, PAGE, SEARCH, SIZE, pattern, validate_query
from .schemas import Page

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/api', tags=['invoice documents'], dependencies=[Depends(validate_query)])
OrderStatus = Literal['pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled']
Sort = Literal['invoice_no', 'invoice_date', 'order_id', 'customer_name', 'total', 'currency', 'order_status']
OWN = """(o.user_id=%s OR (o.order_id IS NULL AND i.order_ref IS NULL AND EXISTS (
    SELECT 1 FROM public.customers c WHERE c.customer_id=i.customer_id AND c.user_id=%s)))"""


class Billing(BaseModel):
    name: str | None = None
    address: str | None = None
    city: str | None = None
    postal_code: str | None = None
    country: str | None = None


class DocumentSummary(BaseModel):
    invoice_id: int
    invoice_no: str
    invoice_date: datetime
    order_id: str | None
    order_status: OrderStatus | None
    customer_name: str | None
    currency: Literal['GBP', 'EUR']
    total: Decimal
    payment_status: Literal['unconfirmed', 'collected', 'failed']


class DocumentLine(BaseModel):
    invoice_item_id: int
    stock_code: str
    description: str | None
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class InvoiceDocument(DocumentSummary):
    billing: Billing | None
    items: list[DocumentLine]


def invoice_source(db, *, restricted):
    status_granted = db.execute("""SELECT coalesce(has_column_privilege(
        current_user, to_regclass('public.customer_orders'), 'status', 'SELECT'), false) AS allowed""").fetchone()['allowed']
    status = sql.SQL('o.status') if status_granted else sql.SQL('NULL::text')
    customer_name = sql.SQL('NULL::text') if restricted else sql.SQL("""CASE
        WHEN i.order_ref IS NOT NULL THEN i.snapshot->>'name'
        ELSE (SELECT nullif(concat_ws(' ', c.first_name, c.last_name), '')
              FROM public.customers c WHERE c.customer_id=i.customer_id) END""")
    snapshot = sql.SQL('NULL::jsonb') if restricted else sql.SQL("to_jsonb(invoices)->'billing_snapshot'")
    prefix = sql.SQL("""WITH records AS (
        SELECT invoice_id, invoice_no, invoice_date, country, customer_id,
            (to_jsonb(invoices)->>'order_id')::bigint AS order_ref,
            coalesce(to_jsonb(invoices)->>'currency','GBP') AS currency, {} AS snapshot
        FROM public.invoices
    ) """).format(snapshot)
    projection = sql.SQL("""SELECT i.invoice_id,i.invoice_no,i.invoice_date,i.order_ref::text AS order_id,
        {} AS order_status, {} AS customer_name,i.currency,o.payment_method,
        coalesce((SELECT sum(quantity*unit_price) FROM public.invoice_items l
                  WHERE l.invoice_id=i.invoice_id),0) AS total""").format(status, customer_name)
    source = sql.SQL(' FROM records i LEFT JOIN public.customer_orders o ON o.order_id=i.order_ref')
    return prefix, projection, source


def mark_payment_status(rows):
    order_ids = [int(row['order_id']) for row in rows if row['order_id'] and row['payment_method'] == 'cash']
    evidence = {}
    if order_ids:
        try:
            with account_connection() as db:
                if db.execute("SELECT to_regclass('public.logistics_shipments') IS NOT NULL AS available").fetchone()['available']:
                    evidence = {row['order_id']: row['collection_status'] for row in db.execute("""
                        SELECT order_id::text, collection_status FROM public.logistics_shipments
                        WHERE order_id=ANY(%s)""", (order_ids,)).fetchall()}
        except (DatabaseAccessError, Error):
            logger.warning('Invoice collection evidence unavailable.')
    for row in rows:
        status = evidence.get(row['order_id'])
        row['payment_status'] = status if status in ('collected', 'failed') else 'unconfirmed'


def invoice_page(db, *, user, own, page, page_size, search, start, end, order_status, order_id, sort, direction):
    restricted = user['role'] == 'payment_admin'
    prefix, projection, source = invoice_source(db, restricted=restricted)
    query = prefix + sql.SQL('SELECT * FROM (') + projection + source
    params = []
    if own:
        query += sql.SQL(' WHERE ' + OWN)
        params.extend([user['user_id'], user['user_id']])
    query += sql.SQL(') results WHERE true')
    if search and search.strip():
        fields = ['invoice_no', 'order_id']
        if not restricted:
            fields.append('customer_name')
        query += sql.SQL(' AND (') + sql.SQL(' OR ').join(
            sql.Identifier(field) + sql.SQL(" ILIKE %s ESCAPE '!'") for field in fields) + sql.SQL(')')
        params.extend([pattern(search)] * len(fields))
    for value, clause in (
        (start, ' AND invoice_date >= %s::date'),
        (end, " AND invoice_date < %s::date + interval '1 day'"),
        (order_status, ' AND order_status=%s'),
        (order_id, ' AND order_id=%s'),
    ):
        if value is not None:
            query += sql.SQL(clause)
            params.append(value)
    total = db.execute(sql.SQL('SELECT count(*) AS total FROM (') + query + sql.SQL(') page_count'), params).fetchone()['total']
    ordering = sql.SQL('order_id::bigint') if sort == 'order_id' else sql.Identifier(sort)
    rows = db.execute(query + sql.SQL(' ORDER BY {} {} NULLS LAST, invoice_id DESC LIMIT %s OFFSET %s').format(
        ordering, sql.SQL(direction)), (*params, page_size, (page-1)*page_size)).fetchall()
    mark_payment_status(rows)
    return dict(items=rows, total=total, page=page, page_size=page_size)


def invoice_document(db, invoice_id, user, *, own=False, assigned=False):
    restricted = user['role'] == 'payment_admin'
    prefix, projection, source = invoice_source(db, restricted=restricted)
    projection += sql.SQL(', i.snapshot, i.country')
    if assigned:
        projection += sql.SQL(""" , (SELECT s.collection_status FROM public.logistics_shipments s
            WHERE s.order_id=i.order_ref) AS assigned_collection""")
    query = prefix + projection + source + sql.SQL(' WHERE i.invoice_id=%s')
    params = [invoice_id]
    if own:
        query += sql.SQL(' AND ' + OWN)
        params.extend([user['user_id'], user['user_id']])
    if assigned:
        query += sql.SQL(""" AND EXISTS (
            SELECT 1 FROM public.logistics_shipments s JOIN public.users u
              ON u.user_id=s.assigned_courier_user_id
            WHERE s.order_id=i.order_ref AND u.user_id=%s AND u.role='courier' AND u.is_active
        )""")
        params.append(user['user_id'])
    row = db.execute(query, params).fetchone()
    if row is None:
        raise HTTPException(404, 'Invoice not found.')
    row['billing'] = None if restricted else row['snapshot'] or dict(name=row['customer_name'], country=row['country'])
    row['items'] = db.execute("""SELECT l.invoice_item_id,
        coalesce(to_jsonb(l)->>'stock_code_snapshot', p.stock_code) AS stock_code,
        CASE WHEN to_jsonb(l)->>'stock_code_snapshot' IS NULL THEN p.description
             ELSE to_jsonb(l)->>'description_snapshot' END AS description,
        l.quantity,l.unit_price,l.quantity*l.unit_price AS line_total
        FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
        WHERE l.invoice_id=%s ORDER BY l.invoice_item_id""",(invoice_id,)).fetchall()
    if assigned:
        evidence = row['assigned_collection']
        row['payment_status'] = evidence if row['payment_method'] == 'cash' and evidence in (
            'collected', 'failed') else 'unconfirmed'
    else:
        mark_payment_status([row])
    return row


OrderFilter = Annotated[str | None, Query(pattern=r'^[1-9][0-9]{0,18}$')]


@router.get('/invoice-documents', response_model=Page[DocumentSummary])
def staff_documents(db: DB, response: Response, page: PAGE = 1, page_size: SIZE = 12, search: SEARCH = None,
                    start: date | None = None, end: date | None = None, order_status: OrderStatus | None = None,
                    order_id: OrderFilter = None, sort: Sort = 'invoice_date', direction: Literal['asc', 'desc'] = 'desc',
                    user=Depends(require_permission('invoices:read'))):
    if start and end and start > end:
        raise HTTPException(422, 'Invalid date range.')
    response.headers['Cache-Control'] = 'no-store'
    return invoice_page(db, user=user, own=False, page=page, page_size=page_size, search=search,
                        start=start, end=end, order_status=order_status, order_id=order_id, sort=sort, direction=direction)


@router.get('/my/invoice-documents', response_model=Page[DocumentSummary])
def own_documents(db: DB, response: Response, page: PAGE = 1, page_size: SIZE = 12, order_id: OrderFilter = None,
                  user=Depends(require_permission('invoices:read_own'))):
    response.headers['Cache-Control'] = 'no-store'
    return invoice_page(db, user=user, own=True, page=page, page_size=page_size, search=None,
                        start=None, end=None, order_status=None, order_id=order_id, sort='invoice_date', direction='desc')


@router.get('/invoice-documents/{invoice_id}', response_model=InvoiceDocument)
def staff_document(db: DB, response: Response, invoice_id: ID, user=Depends(require_permission('invoices:read'))):
    response.headers['Cache-Control'] = 'no-store'
    return invoice_document(db, invoice_id, user, own=False)


@router.get('/my/invoice-documents/{invoice_id}', response_model=InvoiceDocument)
def own_document(db: DB, response: Response, invoice_id: ID, user=Depends(require_permission('invoices:read_own'))):
    response.headers['Cache-Control'] = 'no-store'
    return invoice_document(db, invoice_id, user, own=True)
