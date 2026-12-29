"""Storefront logistics, isolated from historical sales."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from . import auth
from .account_database import account_connection
from .communication import email_allowed, publish_order_event
from .order_email import send_order_status, send_shipping_confirmation
from .orders import OrderID, kosovo_columns, order_actor
from .routes import pattern
from .kosovo import Municipality

router = APIRouter(prefix='/api/logistics', tags=['logistics'],
                   dependencies=[Depends(auth.require_roles('super_admin', 'logistics_manager'))])
mutation = [Depends(auth.same_origin)]
read = [Depends(auth.check_same_origin)]
Status = Literal['registered','ready','picked_up','in_transit','out_for_delivery','delivered','failed','returned','accepted','rescheduled']
TRANSITIONS = {
    'registered': {'ready'}, 'ready': {'accepted','picked_up'}, 'accepted': {'picked_up'}, 'picked_up': {'in_transit'},
    'in_transit': {'out_for_delivery', 'failed'}, 'out_for_delivery': {'delivered', 'failed'},
    'failed': {'out_for_delivery', 'returned','rescheduled'}, 'rescheduled': {'out_for_delivery','returned','rescheduled'},
    'delivered': {'returned'}, 'returned': set(),
}
Place = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CourierInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ZoneInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    courier_id: int = Field(gt=0, le=9223372036854775807)
    country: Literal['Kosovo'] = 'Kosovo'
    city: Municipality


class ShipmentInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    courier_id: int = Field(gt=0, le=9223372036854775807)


class ShipmentUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Status
    collection: Literal['collected', 'failed'] | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''
    scheduled_for: AwareDatetime | None = None


def check_installed(db):
    if not db.execute("SELECT to_regclass('public.logistics_shipments') IS NOT NULL AS ready").fetchone()['ready']:
        raise HTTPException(503, 'Logistics database migration is required.')


@router.get('/overview', dependencies=read)
def overview():
    with account_connection() as db:
        check_installed(db)
        incoming = db.execute("""
            SELECT count(*) FILTER (WHERE o.status='pending') AS new_orders,
                   count(*) FILTER (WHERE o.status IN ('confirmed','processing')) AS awaiting_assignment
            FROM public.customer_orders o LEFT JOIN public.logistics_shipments s USING (order_id)
            WHERE s.order_id IS NULL
            """).fetchone()
        counts = db.execute('SELECT status,count(*) AS total FROM public.logistics_shipments GROUP BY status').fetchall()
        currency = 'o.currency' if kosovo_columns(db) else "'GBP'::text"
        payments_by_currency = db.execute(f"""
            SELECT coalesce(sum(o.total) FILTER (WHERE s.collection_status='collected'),0) AS collected,
                   coalesce(sum(o.total) FILTER (WHERE s.collection_status='pending' AND s.status<>'returned'),0) AS awaiting,
                   {currency} AS currency
            FROM public.logistics_shipments s JOIN public.customer_orders o USING (order_id)
            WHERE o.payment_method='cash' GROUP BY 3 ORDER BY 3
            """).fetchall()
        return dict(incoming=incoming, counts={row['status']: row['total'] for row in counts},
                    payments_by_currency=payments_by_currency)


LogisticsSort = Literal['default','oldest','newest','destination']
Search = Annotated[str, Query(max_length=120)]
SORTS = {
    'default': 'o.order_id DESC', 'newest':'o.created_at DESC,o.order_id DESC',
    'oldest':'o.created_at,o.order_id', 'destination':"lower(coalesce(o.city,'')),o.order_id DESC",
}


@router.get('/orders', dependencies=read)
def incoming_orders(page: int = Query(1, ge=1, le=100000), search: Search = '',
                    status: Literal['pending','confirmed','processing'] | None = None, sort: LogisticsSort = 'default'):
    with account_connection() as db:
        check_installed(db)
        upgraded = kosovo_columns(db)
        municipality = "coalesce(o.delivery_address_details->>'municipality',o.city)" if upgraded else 'o.city'
        currency = 'o.currency' if upgraded else "'GBP'::text"
        return db.execute(f"""
            SELECT o.order_id::text,
                   concat('ORD-',extract(year from o.created_at)::int,'-',lpad(o.order_id::text,6,'0')) AS order_reference,
                   o.status, o.created_at, o.city, o.country, o.total, o.payment_method,o.courier AS selected_courier,
                   {currency} AS currency, {municipality} AS municipality,
                   coalesce(match.eligible,'[]'::jsonb) AS eligible_couriers, match.recommended_courier
            FROM public.customer_orders o LEFT JOIN public.logistics_shipments s USING (order_id)
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object('courier_id',c.courier_id::text,'name',c.name)
                                  ORDER BY CASE WHEN lower(c.name)=lower('Posta '||o.courier) THEN 0 ELSE 1 END,
                                           c.name,c.courier_id) AS eligible,
                       (array_agg(c.courier_id::text ORDER BY
                           CASE WHEN lower(c.name)=lower('Posta '||o.courier) THEN 0 ELSE 1 END,
                           c.name,c.courier_id))[1] AS recommended_courier
                FROM public.logistics_zones z JOIN public.logistics_couriers c USING(courier_id)
                WHERE z.country='Kosovo' AND lower(z.city)=lower({municipality})
            ) match ON o.country='Kosovo'
            WHERE s.order_id IS NULL AND o.status IN ('pending','confirmed','processing')
              AND (%s::text IS NULL OR o.status=%s)
              AND concat_ws(' ',o.order_id, {municipality},o.country) ILIKE %s ESCAPE '!'
            ORDER BY {SORTS[sort]} LIMIT 26 OFFSET %s
            """, (status,status,pattern(search),(page-1)*25)).fetchall()


@router.post('/orders/{order_id}/confirm', status_code=204, dependencies=mutation)
def confirm_order(order_id: OrderID, user=Depends(auth.get_current_user)):
    with account_connection() as db:
        check_installed(db)
        order_actor(db,user)
        row = db.execute("""
            UPDATE public.customer_orders SET status='confirmed' WHERE order_id=%s AND status='pending'
            RETURNING order_id
            """, (order_id,)).fetchone()
        if not row:
            raise HTTPException(409, 'Only pending orders can be confirmed.')
        publish_order_event(db, order_id, 'confirmed')


@router.get('/couriers', dependencies=read)
def companies():
    with account_connection() as db:
        check_installed(db)
        couriers = db.execute('SELECT courier_id::text,name FROM public.logistics_couriers ORDER BY name').fetchall()
        zones = db.execute("""
            SELECT z.zone_id::text,z.courier_id::text,z.country,z.city,c.name
            FROM public.logistics_zones z JOIN public.logistics_couriers c USING(courier_id)
            ORDER BY c.name,z.country,z.city
            """).fetchall()
    return dict(couriers=couriers, zones=zones)


@router.post('/couriers', status_code=201, dependencies=mutation)
def create_company(payload: CourierInput):
    try:
        with account_connection() as db:
            check_installed(db)
            return db.execute('INSERT INTO public.logistics_couriers(name) VALUES (%s) RETURNING courier_id::text,name',
                              (payload.name,)).fetchone()
    except UniqueViolation:
        raise HTTPException(409, 'Courier already exists.') from None


@router.post('/zones', status_code=201, dependencies=mutation)
def create_zone(payload: ZoneInput):
    try:
        with account_connection() as db:
            check_installed(db)
            if not db.execute('SELECT 1 FROM public.logistics_couriers WHERE courier_id=%s', (payload.courier_id,)).fetchone():
                raise HTTPException(404, 'Courier not found.')
            return db.execute("""
                INSERT INTO public.logistics_zones(courier_id,country,city) VALUES (%s,%s,%s) RETURNING zone_id::text
                """, (payload.courier_id, payload.country, payload.city)).fetchone()
    except UniqueViolation:
        raise HTTPException(409, 'Coverage zone already exists.') from None


def audit_event(user, status, notes='', collection=None):
    return dict(actor_id=str(user['user_id']), status=status, notes=notes,
                collection=collection, at=datetime.now(timezone.utc).isoformat())


@router.post('/shipments/{order_id}', status_code=201, dependencies=mutation)
def register_shipment(order_id: OrderID, payload: ShipmentInput, user=Depends(auth.get_current_user)):
    with account_connection() as db:
        check_installed(db)
        municipality = "coalesce(delivery_address_details->>'municipality',city)" if kosovo_columns(db) else 'city'
        order = db.execute('SELECT status,country,' + municipality +
                           ' AS city FROM public.customer_orders WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, 'Order not found.')
        if order['status'] not in ('confirmed', 'processing'):
            raise HTTPException(409, 'Confirm the order before registering a shipment.')
        if order['country'] != 'Kosovo':
            raise HTTPException(409, 'Delivery is available only within Kosovo.')
        if not db.execute("""
            SELECT 1 FROM public.logistics_zones WHERE courier_id=%s AND lower(country)=lower(%s) AND lower(city)=lower(%s)
            """, (payload.courier_id, order['country'], order['city'])).fetchone():
            raise HTTPException(409, 'The courier does not cover this destination.')
        shipment = db.execute("""
            INSERT INTO public.logistics_shipments(order_id,courier_id,tracking_code,history)
            VALUES (%s,%s,%s,%s) ON CONFLICT (order_id) DO NOTHING RETURNING tracking_code
            """, (order_id, payload.courier_id, uuid4(), Jsonb([audit_event(user, 'registered')]))).fetchone()
        if not shipment:
            raise HTTPException(409, 'Order already has a shipment.')
        if order['status'] == 'confirmed':
            order_actor(db,user)
            db.execute("UPDATE public.customer_orders SET status='processing' WHERE order_id=%s", (order_id,))
            publish_order_event(db, order_id, 'processing')
        publish_order_event(db, order_id, 'registered')
    return shipment


@router.get('/shipments', dependencies=read)
def shipments(status: Status | None = None, page: int = Query(1, ge=1, le=100000), search: Search = '',
              collection: Literal['cash','card','collected','pending','failed'] | None = None,
              sort: LogisticsSort = 'default'):
    clauses,params=["concat_ws(' ',o.order_id,s.tracking_code,o.address,o.city,o.postal_code,o.country,o.recipient_first_name,o.recipient_last_name,c.name) ILIKE %s ESCAPE '!'"],[pattern(search)]
    if status:
        clauses.append("s.status=%s AND o.status<>'cancelled'")
        params.append(status)
    if collection in ('cash','card'):
        clauses.append('o.payment_method=%s')
        params.append(collection)
    elif collection:
        clauses.append("o.payment_method='cash' AND s.collection_status=%s")
        params.append(collection)
    with account_connection() as db:
        check_installed(db)
        currency = 'o.currency' if kosovo_columns(db) else "'GBP'::text"
        return db.execute(f"""
            SELECT o.order_id::text,
                   concat('ORD-',extract(year from o.created_at)::int,'-',lpad(o.order_id::text,6,'0')) AS order_reference,
                   c.name AS courier, s.tracking_code,
                   CASE WHEN o.status='cancelled' THEN 'cancelled' ELSE s.status END AS status,
                   s.collection_status, s.collected_at,
                   CASE WHEN o.status='cancelled' THEN 'void'
                        WHEN pay.paid>0 AND pay.refunded=pay.paid THEN 'refunded'
                        WHEN pay.refunded>0 THEN 'partially_refunded'
                        WHEN pay.paid>=o.total THEN 'paid'
                        WHEN pay.paid>0 THEN 'partial' ELSE 'outstanding' END AS payment_status,
                   s.history, o.recipient_first_name, o.recipient_last_name, o.address,o.city,o.country,o.postal_code,
                   o.phone,o.delivery_latitude,o.delivery_longitude,o.total,o.payment_method,{currency} AS currency
            FROM public.logistics_shipments s JOIN public.customer_orders o USING(order_id)
            JOIN public.logistics_couriers c USING(courier_id)
            LEFT JOIN LATERAL (
                SELECT coalesce(sum(amount) FILTER (WHERE kind='payment'),0) AS paid,
                       coalesce(sum(amount) FILTER (WHERE kind='refund'),0) AS refunded
                FROM public.operational_payment_events e WHERE e.order_id=o.order_id
            ) pay ON true
            """ + ' WHERE ' + ' AND '.join(clauses) + ' ORDER BY ' + SORTS[sort] + ' LIMIT 26 OFFSET %s', (*params, (page-1)*25)).fetchall()


@router.patch('/shipments/{order_id}', dependencies=mutation)
def update_shipment(order_id: OrderID, payload: ShipmentUpdate, user=Depends(auth.get_current_user), tasks: BackgroundTasks = None):
    return move_shipment(order_id,payload,user,tasks=tasks)


def move_shipment(order_id, payload, user, *, assigned=False, tasks=None):
    with account_connection() as db:
        check_installed(db)
        order = db.execute('SELECT status,payment_method FROM public.customer_orders WHERE order_id=%s FOR UPDATE',
                           (order_id,)).fetchone()
        scope = (' AND assigned_user_id=%s AND EXISTS (SELECT 1 FROM public.logistics_courier_staff cs '
                 'JOIN public.users cu USING(user_id) WHERE cs.user_id=logistics_shipments.assigned_user_id '
                 'AND cs.courier_id=logistics_shipments.courier_id AND cu.role=\'courier\' AND cu.is_active)') if assigned else ''
        args = (order_id,user['user_id']) if assigned else (order_id,)
        shipment = db.execute('SELECT status,collection_status,history FROM public.logistics_shipments '
                              'WHERE order_id=%s' + scope + ' FOR UPDATE',args).fetchone()
        if not order or not shipment:
            raise HTTPException(404, 'Shipment not found.')
        if assigned and payload.status not in ('accepted','picked_up','in_transit','out_for_delivery','delivered','failed','rescheduled','returned'):
            raise HTTPException(403,'This status requires dispatch staff.')
        if assigned and payload.status=='returned' and shipment['status'] not in ('failed','rescheduled'):
            raise HTTPException(409,'Only an interrupted delivery can be returned by its courier.')
        if payload.status in ('failed','rescheduled','returned') and not payload.notes:
            raise HTTPException(422,'Enter a reason for this delivery update.')
        if payload.status=='rescheduled':
            if not payload.scheduled_for or payload.scheduled_for<=datetime.now(timezone.utc):
                raise HTTPException(422,'Select a future delivery date and time.')
        elif payload.scheduled_for is not None:
            raise HTTPException(422,'A schedule is only accepted when rescheduling.')
        current = shipment['status']
        if order['status'] == 'cancelled' or payload.status not in TRANSITIONS[current]:
            raise HTTPException(409, 'Shipment status cannot transition to this value.')
        if payload.collection and (order['payment_method'] != 'cash' or
                                   (payload.collection == 'collected' and payload.status != 'delivered') or
                                   (payload.collection == 'failed' and payload.status != 'failed')):
            raise HTTPException(409, 'Collection outcome does not match the shipment.')
        if payload.status == 'delivered' and order['payment_method'] == 'cash' and payload.collection != 'collected':
            raise HTTPException(409, 'Confirm cash collection to complete delivery.')
        if payload.status == 'in_transit' and order['status'] == 'processing':
            order_actor(db,user,payload.notes)
            db.execute("UPDATE public.customer_orders SET status='shipped' WHERE order_id=%s", (order_id,))
        if payload.status == 'delivered':
            if order['status'] != 'shipped':
                raise HTTPException(409, 'Order must be shipped before delivery.')
            order_actor(db,user,payload.notes)
            db.execute("UPDATE public.customer_orders SET status='delivered' WHERE order_id=%s", (order_id,))
        event = audit_event(user, payload.status, payload.notes, payload.collection)
        event['previous_status'] = current
        if payload.scheduled_for:
            event['scheduled_for'] = payload.scheduled_for.isoformat()
            db.execute('UPDATE public.logistics_shipments SET estimated_delivery_at=%s WHERE order_id=%s',
                       (payload.scheduled_for,order_id))
        history = Jsonb([*shipment['history'], event])
        collection = payload.collection or shipment['collection_status']
        db.execute("""
            UPDATE public.logistics_shipments SET status=%s,collection_status=%s,history=%s,
            collected_at=CASE WHEN %s='collected' THEN coalesce(collected_at,now()) ELSE NULL END
            WHERE order_id=%s
            """, (payload.status, collection, history, collection, order_id))
        publish_order_event(db, order_id, payload.status, sequence=len(shipment['history']))
        if collection == 'collected' and shipment['collection_status'] != 'collected':
            publish_order_event(db, order_id, 'cash_collected')
        recipient = None
        if tasks is not None and payload.status in ('in_transit','out_for_delivery','delivered','failed','rescheduled'):
            recipient=db.execute("""SELECT u.email,to_jsonb(u)->'notification_preferences' AS notification_preferences,
                    s.tracking_code AS tracking_reference
                FROM public.customer_orders o JOIN public.users u USING(user_id)
                JOIN public.logistics_shipments s USING(order_id)
                WHERE o.order_id=%s AND u.is_active""",(order_id,)).fetchone()
    if recipient and email_allowed(recipient,'delivery'):
        status='shipped' if payload.status=='in_transit' else payload.status
        if status == 'shipped':
            tasks.add_task(send_shipping_confirmation,recipient['email'],order_id,recipient['tracking_reference'])
        else:
            tasks.add_task(send_order_status,recipient['email'],order_id,status)
    return {'status': payload.status, 'collection_status': collection}
