"""Role-scoped order lifecycle projections over operational records."""
import csv
from datetime import date
from io import BytesIO, StringIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from . import auth
from .account_database import account_connection
from .orders import OrderID

router = APIRouter(prefix='/api', tags=['order lifecycle'], dependencies=[Depends(auth.check_same_origin)])
admin = Depends(auth.require_roles('super_admin'))
customer = Depends(auth.require_roles('customer'))
Stage = Literal['pending','confirmed','processing','ready','assigned','out_for_delivery','delivered',
                'failed','rescheduled','cancelled','returned','refunded']
SORTS = {'newest':'o.created_at DESC,o.order_id DESC','oldest':'o.created_at,o.order_id',
         'status':'o.status,o.order_id DESC'}
SHIPMENT_STAGES = {'ready','out_for_delivery','failed','rescheduled'}
JOINS = """FROM public.customer_orders o JOIN public.users buyer USING(user_id)
 LEFT JOIN public.logistics_shipments s USING(order_id)
 LEFT JOIN public.logistics_couriers company USING(courier_id)
 LEFT JOIN public.users courier ON courier.user_id=s.assigned_user_id
 LEFT JOIN public.operational_invoices i USING(order_id)
 LEFT JOIN LATERAL (SELECT
   coalesce(sum(amount) FILTER (WHERE kind='payment'),0) AS paid,
   coalesce(sum(amount) FILTER (WHERE kind='refund'),0) AS refunded
   FROM public.operational_payment_events e WHERE e.order_id=o.order_id) pay ON true
"""
PAYMENT = """CASE WHEN o.status='cancelled' THEN 'void'
 WHEN pay.paid>0 AND pay.refunded=pay.paid THEN 'refunded'
 WHEN pay.refunded>0 THEN 'partially_refunded' WHEN i.order_id IS NULL THEN 'not_invoiced'
 WHEN pay.paid>=i.total THEN 'paid' WHEN pay.paid>0 THEN 'partial' ELSE 'outstanding' END"""
FIELDS = """o.order_id::text,concat('ORD-',extract(year from o.created_at)::int,'-',lpad(o.order_id::text,6,'0')) AS order_reference,
 o.created_at,o.status,o.total::text,o.currency,o.payment_method,o.items,
 s.status AS shipment_status,s.estimated_delivery_at,company.name AS courier_company,
 i.invoice_no,pay.refunded::text,EXISTS (SELECT 1 FROM public.order_returns r WHERE r.order_id=o.order_id) AS has_returns,
 """ + PAYMENT + ' AS payment_status'
STAFF_FIELDS = """,o.user_id::text,concat_ws(' ',buyer.first_name,buyer.last_name) AS customer_name,
 buyer.email,o.address,o.city,o.postal_code,o.country,o.courier AS selected_courier,
 concat_ws(' ',courier.first_name,courier.last_name) AS assigned_courier,s.assigned_user_id::text"""


def filters(stage, search, start, end, courier_id, customer_id):
    if start and end and start > end:
        raise HTTPException(422,'End date must be on or after start date.')
    clauses, params = [], []
    if stage in SHIPMENT_STAGES:
        clauses.append("s.status=%s AND o.status<>'cancelled'")
        params.append(stage)
    elif stage == 'assigned':
        clauses.append("s.assigned_user_id IS NOT NULL AND s.status NOT IN ('delivered','returned') AND o.status<>'cancelled'")
    elif stage == 'returned':
        clauses.append("(s.status='returned' OR EXISTS (SELECT 1 FROM public.order_returns r WHERE r.order_id=o.order_id))")
    elif stage == 'refunded':
        clauses.append('pay.refunded>0')
    elif stage:
        clauses.append('o.status=%s')
        params.append(stage)
    for condition, value in (
        ("o.created_at >= (%s::date::timestamp AT TIME ZONE 'UTC')",start),
        ("o.created_at < ((%s::date + 1)::timestamp AT TIME ZONE 'UTC')",end),
        ('s.assigned_user_id=%s',courier_id),('o.user_id=%s',customer_id),
    ):
        if value is not None:
            clauses.append(condition)
            params.append(value)
    if search:
        pattern = '%' + search.replace('!','!!').replace('%','!%').replace('_','!_') + '%'
        clauses.append("""(o.order_id::text ILIKE %s ESCAPE '!' OR buyer.email ILIKE %s ESCAPE '!'
            OR concat_ws(' ',buyer.first_name,buyer.last_name) ILIKE %s ESCAPE '!'
            OR i.invoice_no ILIKE %s ESCAPE '!')""")
        params.extend([pattern]*4)
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''),params


def staff_rows(where, params, sort, limit, offset):
    with account_connection() as db:
        count = db.execute('SELECT count(*) AS total '+JOINS+where,params).fetchone()['total']
        rows = db.execute('SELECT '+FIELDS+STAFF_FIELDS+' '+JOINS+where+
                          ' ORDER BY '+SORTS[sort]+' LIMIT %s OFFSET %s',(*params,limit,offset)).fetchall()
    return count,rows


@router.get('/staff/order-lifecycle', dependencies=[admin])
def staff_lifecycle(stage: Stage | None = None, search: Annotated[str,Query(max_length=120)] = '',
                    start: date | None = None, end: date | None = None,
                    courier_id: Annotated[int | None,Query(gt=0,le=9223372036854775807)] = None,
                    customer_id: Annotated[int | None,Query(gt=0,le=9223372036854775807)] = None,
                    sort: Literal['newest','oldest','status'] = 'newest',
                    page: Annotated[int,Query(ge=1,le=100000)] = 1,
                    export: Literal['csv','xlsx'] | None = None):
    where,params=filters(stage,search.strip(),start,end,courier_id,customer_id)
    limit=5000 if export else 12
    count,rows=staff_rows(where,params,sort,limit,0 if export else (page-1)*limit)
    if not export:
        return {'items':rows,'total':count,'page':page,'page_size':limit}
    if count>limit:
        raise HTTPException(422,'Narrow the filters before exporting more than 5,000 orders.')
    return export_rows(rows,export)


def export_rows(rows, format):
    columns=('order_id','customer_name','email','status','shipment_status','total','currency','payment_method',
             'payment_status','assigned_courier','address','city','postal_code','country','created_at','invoice_no','items')
    def item_cell(row, field):
        if field == 'items':
            return ', '.join(f"{item['quantity']} × {item.get('description') or item.get('stock_code','')}" for item in row['items'])
        return row[field]

    return export_table(rows,format,columns,'orders','Operational orders',item_cell)


def export_table(rows, format, columns, filename, sheet_name, cell=lambda row, field: row[field]):
    def safe(value):
        value='' if value is None else str(value)
        return "'" + value if value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')) else value
    def cells(row):
        return [safe(cell(row,field)) for field in columns]
    if format=='csv':
        out=StringIO()
        writer=csv.writer(out)
        writer.writerow(columns)
        writer.writerows(cells(row) for row in rows)
        content,media=out.getvalue(),'text/csv'
    else:
        from openpyxl import Workbook
        book=Workbook(write_only=True)
        sheet=book.create_sheet(sheet_name)
        sheet.append(columns)
        for row in rows:
            sheet.append(cells(row))
        out=BytesIO()
        book.save(out)
        content,media=out.getvalue(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return Response(content,media_type=media,headers={'Content-Disposition':f'attachment; filename="{filename}.{format}"'})


@router.get('/my/order-lifecycle')
def customer_lifecycle(page: Annotated[int,Query(ge=1,le=100000)]=1,user=customer):
    with account_connection() as db:
        total=db.execute('SELECT count(*) AS n FROM public.customer_orders WHERE user_id=%s',(user['user_id'],)).fetchone()['n']
        rows=db.execute('SELECT '+FIELDS+' '+JOINS+' WHERE o.user_id=%s ORDER BY o.order_id DESC LIMIT 12 OFFSET %s',
                        (user['user_id'],(page-1)*12)).fetchall()
    return {'items':rows,'total':total,'page':page,'page_size':12}


@router.get('/orders/{order_id}/lifecycle')
def order_lifecycle(order_id: OrderID,user=Depends(auth.require_roles('super_admin','customer'))):
    staff=user['role']=='super_admin'
    owner=None if staff else user['user_id']
    with account_connection() as db:
        row=db.execute('SELECT '+FIELDS+(STAFF_FIELDS if staff else '')+
                       ',o.tracking_stages,o.status_history,s.history AS shipment_history '+JOINS+
                       ' WHERE o.order_id=%s AND (%s::bigint IS NULL OR o.user_id=%s)',(order_id,owner,owner)).fetchone()
        if not row:
            raise HTTPException(404,'Order not found.')
        return_audit=',actor_id::text,restock' if staff else ''
        row['returns']=db.execute('SELECT product_id::text,quantity,received_at'+return_audit+
                                 ' FROM public.order_returns WHERE order_id=%s ORDER BY received_at',
                                 (order_id,)).fetchall()
        if staff:
            row['threads']=db.execute("""SELECT id,subject,created_at FROM public.communication_threads
                WHERE order_id=%s AND (creator_id=%s OR recipient_id=%s) ORDER BY created_at DESC LIMIT 50""",
                (order_id,user['user_id'],user['user_id'])).fetchall()
        else:
            row.pop('status_history')
            row['shipment_history']=[{k:e[k] for k in ('status','at','scheduled_for') if k in e}
                                     for e in (row['shipment_history'] or []) if 'status' in e]
    return row
