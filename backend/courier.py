"""Individual courier assignments and read-only delivery access."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.errors import ForeignKeyViolation, RestrictViolation
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .account_database import account_connection
from .invoice_documents import InvoiceDocument, invoice_document
from .orders import OrderID, kosovo_columns
from .routes import DB, ID, PAGE, SIZE, validate_query

router = APIRouter(prefix='/api', tags=['courier assignments'])
manager = Depends(auth.require_roles('super_admin', 'logistics_manager'))
admin = Depends(auth.require_roles('super_admin'))
courier_role = Depends(auth.require_permission('invoices:read_assigned'))
same_origin = Depends(auth.same_origin)


PositiveID = Annotated[int, Field(gt=0, le=9223372036854775807)]


class CompanyBinding(BaseModel):
    model_config = ConfigDict(extra='forbid')
    courier_id: PositiveID


class Assignment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    user_id: PositiveID | None


def require_courier_schema(db):
    if not db.execute("""SELECT to_regclass('public.logistics_courier_accounts') IS NOT NULL AS ready"""
                      ).fetchone()['ready']:
        raise HTTPException(503, 'Individual courier assignments are unavailable.')


def lock_active_courier(db, user_id):
    if not db.execute("""SELECT user_id FROM public.users
        WHERE user_id=%s AND role='courier' AND is_active FOR UPDATE""", (user_id,)).fetchone():
        raise HTTPException(409, 'Choose an active Courier account.')


@router.get('/logistics/courier-accounts', dependencies=[manager, same_origin])
def accounts():
    with account_connection() as db:
        require_courier_schema(db)
        rows = db.execute("""SELECT u.user_id::text, u.first_name, u.last_name,
            a.courier_id::text, c.name AS company
            FROM public.users u LEFT JOIN public.logistics_courier_accounts a USING(user_id)
            LEFT JOIN public.logistics_couriers c USING(courier_id)
            WHERE u.role='courier' AND u.is_active ORDER BY u.last_name,u.first_name,u.user_id""").fetchall()
        return {'items': rows}


@router.put('/logistics/courier-accounts/{user_id}', dependencies=[admin, same_origin])
def bind_company(user_id: ID, payload: CompanyBinding):
    try:
        with account_connection() as db:
            require_courier_schema(db)
            lock_active_courier(db, user_id)
            if not db.execute('SELECT courier_id FROM public.logistics_couriers WHERE courier_id=%s',
                              (payload.courier_id,)).fetchone():
                raise HTTPException(404, 'Courier company not found.')
            db.execute("""INSERT INTO public.logistics_courier_accounts (user_id,courier_id)
                VALUES (%s,%s) ON CONFLICT (user_id) DO UPDATE SET courier_id=excluded.courier_id
                WHERE logistics_courier_accounts.courier_id <> excluded.courier_id""",
                       (user_id, payload.courier_id))
    except (ForeignKeyViolation, RestrictViolation) as exc:
        if exc.diag.constraint_name != 'logistics_shipments_assigned_company_fk':
            raise
        raise HTTPException(409, 'Unassign this courier from shipments before changing company.') from exc
    return {'user_id': str(user_id), 'courier_id': str(payload.courier_id)}


@router.patch('/logistics/shipments/{order_id}/courier', dependencies=[manager, same_origin])
def assign_courier(order_id: OrderID, payload: Assignment):
    with account_connection() as db:
        require_courier_schema(db)
        if payload.user_id is not None:
            lock_active_courier(db, payload.user_id)
        row = db.execute("""SELECT courier_id, status FROM public.logistics_shipments
            WHERE order_id=%s FOR UPDATE""", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Shipment not found.')
        if payload.user_id is not None and (
            row['status'] in ('delivered', 'returned') or not db.execute("""
                SELECT 1 FROM public.logistics_courier_accounts WHERE user_id=%s AND courier_id=%s
            """, (payload.user_id, row['courier_id'])).fetchone()
        ):
            raise HTTPException(409, 'Choose a courier from this company for an open shipment.')
        db.execute('UPDATE public.logistics_shipments SET assigned_courier_user_id=%s WHERE order_id=%s',
                   (payload.user_id, order_id))
        return {'order_id': str(order_id), 'assigned_courier_user_id': (
            str(payload.user_id) if payload.user_id is not None else None)}


@router.get('/courier/deliveries', dependencies=[Depends(validate_query), Depends(auth.check_same_origin)])
def deliveries(response: Response, page: PAGE = 1, page_size: SIZE = 12, user=courier_role):
    response.headers['Cache-Control'] = 'no-store'
    with account_connection() as db:
        require_courier_schema(db)
        currency = 'o.currency' if kosovo_columns(db) else "'GBP'::text"
        source = """ FROM public.logistics_shipments s
            JOIN public.customer_orders o USING(order_id)
            JOIN public.users u ON u.user_id=s.assigned_courier_user_id
            WHERE u.user_id=%s AND u.role='courier' AND u.is_active"""
        total = db.execute('SELECT count(*) AS total' + source,(user['user_id'],)).fetchone()['total']
        rows = db.execute(f"""SELECT o.order_id::text,s.status,o.address,o.city,o.postal_code,o.country,
            {currency} AS currency,
            CASE WHEN o.payment_method='cash' AND o.status<>'cancelled'
                      AND s.status NOT IN ('delivered','returned','failed')
                      AND s.collection_status<>'collected'
                 THEN o.total::text ELSE NULL END AS cash_due""" + source +
            ' ORDER BY o.order_id DESC LIMIT %s OFFSET %s', (user['user_id'],page_size,(page-1)*page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('/courier/invoice/{order_id}', response_model=InvoiceDocument,
            dependencies=[same_origin, courier_role])
def assigned_invoice(order_id: ID, db: DB, response: Response, user=courier_role):
    response.headers['Cache-Control'] = 'no-store'
    require_courier_schema(db)
    row = db.execute("""SELECT i.invoice_id FROM public.invoices i
        JOIN public.logistics_shipments s ON s.order_id=i.order_id
        JOIN public.users u ON u.user_id=s.assigned_courier_user_id
        WHERE i.order_id=%s AND u.user_id=%s AND u.role='courier' AND u.is_active""",
        (order_id, user['user_id'])).fetchone()
    if row is None:
        raise HTTPException(404, 'Invoice not found.')
    return invoice_document(db, row['invoice_id'], user, assigned=True)


@router.get('/logistics/courier-assignments', dependencies=[manager, Depends(validate_query), Depends(auth.check_same_origin)])
def list_assignments(page: PAGE = 1, page_size: SIZE = 12):
    with account_connection() as db:
        require_courier_schema(db)
        total = db.execute('SELECT count(*) AS total FROM public.logistics_shipments').fetchone()['total']
        rows = db.execute("""SELECT s.order_id::text,s.courier_id::text,c.name AS company,
            s.assigned_courier_user_id::text,s.status
            FROM public.logistics_shipments s JOIN public.logistics_couriers c USING(courier_id)
            ORDER BY s.order_id DESC LIMIT %s OFFSET %s""",(page_size,(page-1)*page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)
