"""Scoped operational orders, deliveries and immutable financial records."""
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID
from xml.sax.saxutils import escape

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from psycopg.errors import CheckViolation, UndefinedColumn, UndefinedFunction, UndefinedTable, UniqueViolation
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from psycopg.types.json import Jsonb

from . import auth, eur_checkout
from .account_database import account_connection
from .communication import notify, publish_order_event
from .logistics import ShipmentUpdate, audit_event, move_shipment
from .orders import CUSTOMER, OrderID, QuoteRequest

router=APIRouter(prefix='/api',tags=['operational retail'])
ADMIN=Depends(auth.require_roles('super_admin'))
BILLING=Depends(auth.require_roles('super_admin','supervisor','payment_admin','customer','courier'))
COURIER=Depends(auth.require_roles('courier'))
MUTATION=Depends(auth.same_origin)
ID=Annotated[int,Field(strict=True,gt=0,le=9223372036854775807)]


class Assignment(BaseModel):
    model_config=ConfigDict(extra='forbid')
    user_id: ID | None


class NativePrice(BaseModel):
    model_config=ConfigDict(extra='forbid')
    price: Decimal | None=Field(gt=0,max_digits=12,decimal_places=2)


class FinancialEvent(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id: UUID
    kind: Literal['payment','refund']
    amount: Decimal=Field(gt=0,max_digits=18,decimal_places=2)
    reference: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=120)]


@router.post('/my/eur-quote',dependencies=[CUSTOMER,MUTATION])
def eur_quote(payload: QuoteRequest):
    try:
        with account_connection() as db:
            rows,fee=eur_checkout.quote(db,payload.items)
    except UndefinedColumn as exc:
        raise HTTPException(503,'Native EUR pricing is unavailable.') from exc
    prices={row['product_id']:row for row in rows}
    lines=[{'product_id':item.product_id,'unit_price':str(prices[item.product_id]['unit_price']),
            'regular_eur':str(prices[item.product_id]['regular_eur']),'quantity':item.quantity}
           for item in payload.items]
    subtotal=sum(Decimal(row['unit_price'])*row['quantity'] for row in lines)
    return {'currency':'EUR','items':lines,'subtotal':str(subtotal),'delivery_fee':str(fee),
            'total':str(subtotal+fee)}


@router.put('/staff/products/{product_id}/eur-price',dependencies=[ADMIN,MUTATION])
def eur_price(product_id: OrderID, payload: NativePrice):
    with account_connection() as db:
        row=db.execute('UPDATE public.products SET unit_price_eur=%s WHERE product_id=%s RETURNING product_id',
                       (payload.price,product_id)).fetchone()
        if not row:
            raise HTTPException(404,'Product not found.')
    return payload


@router.get('/staff/couriers',dependencies=[ADMIN])
def couriers():
    with account_connection() as db:
        return db.execute("""SELECT user_id::text,first_name,last_name FROM public.users
                              WHERE is_active AND role='courier' ORDER BY last_name,user_id""").fetchall()


@router.put('/staff/deliveries/{order_id}/courier',dependencies=[ADMIN,MUTATION])
def assign(order_id: OrderID, payload: Assignment, actor=Depends(auth.get_current_user)):
    with account_connection() as db:
        order=db.execute('SELECT status FROM public.customer_orders WHERE order_id=%s FOR UPDATE',(order_id,)).fetchone()
        shipment=db.execute('SELECT status,assigned_user_id,jsonb_array_length(history) AS event_count FROM public.logistics_shipments WHERE order_id=%s FOR UPDATE',
                            (order_id,)).fetchone()
        if not order or not shipment:
            raise HTTPException(404,'Shipment not found.')
        if order['status']=='cancelled' or shipment['status'] in ('delivered','returned'):
            raise HTTPException(409,'A closed delivery cannot be reassigned.')
        if payload.user_id is not None and not db.execute("""
            SELECT 1 FROM public.users WHERE user_id=%s AND role='courier' AND is_active FOR SHARE
        """,(payload.user_id,)).fetchone():
            raise HTTPException(409,'Select an active courier.')
        if shipment['assigned_user_id'] != payload.user_id:
            if shipment['status'] not in ('registered','ready','accepted','failed','rescheduled'):
                raise HTTPException(409,'Only dispatchable or interrupted deliveries can be reassigned.')
            event=audit_event(actor,shipment['status'])
            event.update(event='courier_assignment',previous_user_id=shipment['assigned_user_id'],
                         assigned_user_id=payload.user_id,previous_status=shipment['status'])
            if shipment['status']=='accepted':
                event['status']='ready'
            db.execute("""UPDATE public.logistics_shipments SET assigned_user_id=%s,status=CASE WHEN status='accepted' THEN 'ready' ELSE status END,
                history=history||%s WHERE order_id=%s""",(payload.user_id,Jsonb([event]),order_id))
            if payload.user_id is not None:
                key = f"assignment:{order_id}:{shipment['event_count']}"
                notify(db,payload.user_id,key,'delivery','A delivery was assigned to you',order=order_id)
                publish_order_event(db,order_id,'assigned',sequence=shipment['event_count'])
    return {'assigned_user_id':str(payload.user_id) if payload.user_id is not None else None}


@router.get('/courier/deliveries',dependencies=[COURIER])
def deliveries(before: Annotated[int | None, Query(gt=0,le=9223372036854775807)]=None,
               order_id: Annotated[int | None, Query(gt=0,le=9223372036854775807)]=None,
               user=Depends(auth.get_current_user),
               stage: Literal['assigned','accepted','ready','picked_up','active','delivered','failed',
                              'rescheduled','returned','cash','cancelled'] | None = None):
    stages = {'assigned':['registered','ready'], 'active':['in_transit','out_for_delivery']}
    selected = stages.get(stage,[stage]) if stage not in (None,'cash','cancelled') else None
    with account_connection() as db:
        items=db.execute("""SELECT o.order_id::text, s.status,s.history,s.collection_status,s.collected_at,
            o.address,o.city,o.postal_code,o.phone,o.total,o.currency,o.payment_method,o.status AS order_status,
            s.estimated_delivery_at,coalesce((SELECT sum(e.amount) FROM public.operational_payment_events e
              WHERE e.order_id=o.order_id AND e.kind='payment' AND e.method='cash'),0) AS cash_reconciled,
            (SELECT coalesce(jsonb_agg(jsonb_build_object('amount',e.amount::text,'recorded_at',e.recorded_at)
                ORDER BY e.recorded_at,e.request_id),'[]'::jsonb) FROM public.operational_payment_events e
              WHERE e.order_id=o.order_id AND e.kind='payment' AND e.method='cash') AS cash_history,i.invoice_no
            FROM public.logistics_shipments s JOIN public.customer_orders o USING(order_id)
            LEFT JOIN public.operational_invoices i USING(order_id)
            WHERE s.assigned_user_id=%s AND (%s::bigint IS NULL OR o.order_id<%s)
              AND (%s::bigint IS NULL OR o.order_id=%s)
              AND (%s::text[] IS NULL OR (s.status=ANY(%s) AND o.status<>'cancelled'))
              AND (%s IS DISTINCT FROM 'cash' OR s.collection_status='collected')
              AND (%s IS DISTINCT FROM 'cancelled' OR o.status='cancelled')
            ORDER BY o.order_id DESC LIMIT 51""",(user['user_id'],before,before,order_id,order_id,selected,selected,stage,stage)).fetchall()
    return {'items':items[:50],'next':items[49]['order_id'] if len(items)>50 else None}


@router.patch('/courier/deliveries/{order_id}',dependencies=[COURIER,MUTATION])
def update_delivery(order_id: OrderID,payload: ShipmentUpdate, user=Depends(auth.get_current_user), tasks: BackgroundTasks = None):
    return move_shipment(order_id,payload,user,assigned=True,tasks=tasks)


def invoice_scope(user):
    owner = user['user_id'] if user['role'] == 'customer' else None
    assignee = user['user_id'] if user['role'] == 'courier' else None
    return owner, assignee


def invoice_data(db, order_id, user, *, include_private=False):
    owner, assignee = invoice_scope(user)
    try:
        billing = 'NULL::jsonb' if user['role']=='payment_admin' else 'i.billing'
        row=db.execute(f"""SELECT i.order_id,i.invoice_no,i.issued_at,i.currency,i.total,i.delivery_fee,
            i.items,{billing} AS billing,o.status AS order_status,o.payment_method,
            s.collection_status AS courier_collection,s.collected_at
            FROM public.operational_invoices i JOIN public.customer_orders o USING(order_id)
            LEFT JOIN public.logistics_shipments s USING(order_id)
            WHERE i.order_id=%s AND (%s::bigint IS NULL OR o.user_id=%s)
              AND (%s::bigint IS NULL OR s.assigned_user_id=%s)""",
            (order_id,owner,owner,assignee,assignee)).fetchone()
    except UndefinedTable as exc:
        raise HTTPException(503,'Operational invoicing is unavailable.') from exc
    if not row:
        raise HTTPException(404,'Operational invoice not found.')
    history=db.execute("""SELECT kind,amount,method,recorded_at,reference,actor_id
        FROM public.operational_payment_events WHERE order_id=%s ORDER BY recorded_at,request_id""",(order_id,)).fetchall()
    paid=sum((event['amount'] for event in history if event['kind']=='payment'),Decimal(0))
    refunds=sum((event['amount'] for event in history if event['kind']=='refund'),Decimal(0))
    outstanding=Decimal(0) if row['order_status']=='cancelled' else row['total']-paid
    status=('void' if row['order_status']=='cancelled' else 'refunded' if paid and refunds==paid
            else 'partially_refunded' if refunds else 'paid' if outstanding==0
            else 'partial' if paid else 'outstanding')
    if user['role'] == 'courier':
        history=[]
    elif not include_private:
        history=[{key:value for key,value in event.items() if key not in ('actor_id','reference')}
                 for event in history]
    return {**row,'payments':history,'paid':paid,'refunded':refunds,'net_collected':paid-refunds,
            'outstanding':outstanding,'payment_status':status}


@router.get('/operational-invoices',dependencies=[BILLING])
def invoice_list(before: Annotated[int | None, Query(gt=0,le=9223372036854775807)]=None,user=Depends(auth.get_current_user)):
    owner, assignee = invoice_scope(user)
    with account_connection() as db:
        try:
            rows=db.execute("""
                SELECT i.order_id::text,i.invoice_no,i.currency,i.total,i.issued_at,o.status
                FROM public.operational_invoices i JOIN public.customer_orders o USING(order_id)
                LEFT JOIN public.logistics_shipments s USING(order_id)
                WHERE (%s::bigint IS NULL OR o.user_id=%s)
                  AND (%s::bigint IS NULL OR s.assigned_user_id=%s)
                  AND (%s::bigint IS NULL OR o.order_id<%s)
                ORDER BY o.order_id DESC LIMIT 51
            """,(owner,owner,assignee,assignee,before,before)).fetchall()
        except UndefinedTable as exc:
            raise HTTPException(503,'Operational invoicing is unavailable.') from exc
    return {'items':rows[:50],'next':rows[49]['order_id'] if len(rows)>50 else None}


@router.get('/operational-invoices/{order_id}',dependencies=[BILLING])
def invoice(order_id: OrderID,user=Depends(auth.get_current_user)):
    with account_connection() as db:
        return invoice_data(db,order_id,user,include_private=user['role']=='super_admin')


@router.post('/operational-invoices/{order_id}/payments',dependencies=[ADMIN,MUTATION])
def post_payment(order_id: OrderID,payload: FinancialEvent,actor=Depends(auth.get_current_user)):
    try:
        with account_connection() as db:
            db.execute('SELECT public.post_operational_payment(%s,%s,%s,%s,%s,%s)',
                       (order_id,payload.request_id,payload.kind,payload.amount,payload.reference,actor['user_id']))
            if payload.kind=='refund':
                publish_order_event(db,order_id,'refund_recorded',sequence=payload.request_id)
            return invoice_data(db,order_id,actor,include_private=True)
    except (CheckViolation,UniqueViolation) as exc:
        raise HTTPException(409,'Duplicate reference, missing collection evidence, or amount exceeds the eligible balance.') from exc
    except UndefinedFunction as exc:
        raise HTTPException(503,'Payment recording is unavailable.') from exc


def render_invoice(data):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer

    output=BytesIO()
    document=SimpleDocTemplate(output,pagesize=A4,leftMargin=15*mm,rightMargin=15*mm,
        topMargin=15*mm,bottomMargin=15*mm,title=f"Retail Studio invoice {data['invoice_no']}")
    styles=getSampleStyleSheet()
    currency=data['currency']
    render_money=lambda value: f'{currency} {Decimal(value):,.2f}'
    contents=[Paragraph('Retail Studio',styles['Title']),
              Paragraph(f"Invoice {escape(data['invoice_no'])}",styles['Heading1']),
              Paragraph(f"Order #{data['order_id']}",styles['Normal']),
              Paragraph(f"Issued {data['issued_at']:%Y-%m-%d} UTC",styles['Normal'])]
    if data['billing']:
        contents.extend(Paragraph(escape(str(value)),styles['Normal'])
                        for value in data['billing'].values() if value)
    contents.append(Spacer(1,16))
    rows=[['Item','Quantity','Unit price','Line total']]
    for item in data['items']:
        rows.append([Paragraph(escape(item.get('description') or item['stock_code']),styles['Normal']),
                     item['quantity'],render_money(item['unit_price']),
                     render_money(Decimal(item['unit_price'])*item['quantity'])])
    rows.extend([['Delivery','','',render_money(data['delivery_fee'])],['Total','','',render_money(data['total'])]])
    contents.append(LongTable(rows,repeatRows=1,colWidths=[235,55,75,85],style=[
        ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#12243b')),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.whitesmoke,colors.white]),('ALIGN',(1,1),(-1,-1),'RIGHT'),
        ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    contents.append(Spacer(1,12))
    contents.append(Paragraph('Order status: '+escape(data['order_status'].replace('_',' ')),styles['Normal']))
    contents.append(Paragraph('Payment status: '+escape(data['payment_status'].replace('_',' ')),styles['Normal']))
    for label,key in [('Paid','paid'),('Refunded','refunded'),('Outstanding','outstanding')]:
        contents.append(Paragraph(f'{label} {render_money(data[key])}',styles['Normal']))
    if data['payment_status']=='void':
        contents.append(Paragraph('Void — order cancelled',styles['Heading2']))
    contents.append(Spacer(1,12))
    contents.append(Paragraph('Non-fiscal billing document.',styles['Normal']))
    document.build(contents)
    return output.getvalue()


@router.get('/operational-invoices/{order_id}/pdf',dependencies=[BILLING])
def invoice_pdf(order_id: OrderID,user=Depends(auth.get_current_user)):
    with account_connection() as db:
        data=invoice_data(db,order_id,user)
    return Response(render_invoice(data),media_type='application/pdf',
                    headers={'Content-Disposition':f'attachment; filename="{data["invoice_no"]}.pdf"', 'Cache-Control':'no-store'})
