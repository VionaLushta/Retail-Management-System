"""Storefront logistics, isolated from historical sales."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from . import auth
from .account_database import account_connection
from .communication import email_allowed, notify, publish_order_event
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


def courier_key(value):
    normalized = ''.join(character for character in (value or '').casefold() if character.isalnum())
    return normalized[5:] if normalized.startswith('posta') else normalized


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
    assigned_user_id: int = Field(gt=0, le=9223372036854775807)
    change_reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''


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
                   count(*) FILTER (WHERE o.status IN ('confirmed','processing') AND s.order_id IS NULL) AS awaiting_assignment,
                   count(*) FILTER (WHERE o.status<>'cancelled') AS total,
                   count(*) FILTER (WHERE o.status='pending' AND s.order_id IS NULL) AS pending_confirmation,
                   count(*) FILTER (WHERE o.status IN ('confirmed','processing') AND s.order_id IS NULL) AS confirmed,
                   count(*) FILTER (WHERE o.status<>'cancelled' AND s.status IN ('picked_up','in_transit','out_for_delivery','delivered','failed','rescheduled','returned')) AS dispatched,
                   count(*) FILTER (WHERE o.status<>'cancelled' AND s.status IN ('registered','ready','accepted')) AS assigned
            FROM public.customer_orders o LEFT JOIN public.logistics_shipments s USING (order_id)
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
                    status: Literal['pending','confirmed','processing','assigned','dispatched'] | None = None,
                    sort: LogisticsSort = 'default'):
    with account_connection() as db:
        check_installed(db)
        upgraded = kosovo_columns(db)
        municipality = "coalesce(o.delivery_address_details->>'municipality',o.city)" if upgraded else 'o.city'
        currency = 'o.currency' if upgraded else "'GBP'::text"
        conditions = {
            'pending': "o.status='pending' AND s.order_id IS NULL",
            'confirmed': "o.status IN ('confirmed','processing') AND s.order_id IS NULL",
            'processing': "o.status='processing' AND s.order_id IS NULL",
            'assigned': "s.status IN ('registered','ready','accepted')",
            'dispatched': "s.order_id IS NOT NULL AND s.status NOT IN ('registered','ready','accepted')",
        }
        status_condition = conditions.get(status, 'o.status<>\'cancelled\'')
        selected_name = "coalesce(preferred.name,CASE WHEN o.courier IS NULL THEN NULL ELSE initcap(replace(o.courier,'_',' ')) END)"
        return db.execute(f"""
            SELECT o.order_id::text,
                   concat('ORD-',extract(year from o.created_at)::int,'-',lpad(o.order_id::text,6,'0')) AS order_reference,
                   o.status, s.status AS shipment_status,
                   CASE WHEN s.order_id IS NULL AND o.status='processing' THEN 'confirmed'
                        WHEN s.order_id IS NULL THEN o.status
                        WHEN s.status IN ('registered','ready','accepted') THEN 'assigned' ELSE 'dispatched' END AS queue_status,
                   o.created_at, o.city, o.country, o.total, o.payment_method,o.courier AS selected_courier_key,
                   {selected_name} AS selected_courier, company.name AS assigned_courier,
                   coalesce(nullif(concat_ws(' ',o.recipient_first_name,o.recipient_last_name),''),
                       concat_ws(' ',buyer.first_name,buyer.last_name)) AS customer_name,
                   {currency} AS currency, {municipality} AS municipality,
                   o.delivery_fee,
                   s.tracking_code::text AS tracking_reference,
                   coalesce(match.eligible,'[]'::jsonb) AS eligible_couriers, match.recommended_courier
            FROM public.customer_orders o LEFT JOIN public.logistics_shipments s USING (order_id)
            JOIN public.users buyer USING (user_id)
            LEFT JOIN public.logistics_couriers company USING (courier_id)
            LEFT JOIN LATERAL (SELECT c.name FROM public.logistics_couriers c
                WHERE lower(c.name)=lower('Posta '||o.courier) OR lower(c.name)=lower(o.courier)
                ORDER BY CASE WHEN lower(c.name)=lower('Posta '||o.courier) THEN 0 ELSE 1 END LIMIT 1) preferred ON true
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
            WHERE {status_condition}
              AND concat_ws(' ',o.order_id,o.created_at,o.recipient_first_name,o.recipient_last_name,
                buyer.first_name,buyer.last_name,buyer.email,{municipality},o.country,o.courier,preferred.name,company.name)
                ILIKE %s ESCAPE '!'
            ORDER BY {SORTS[sort]} LIMIT 26 OFFSET %s
            """, (pattern(search),(page-1)*25)).fetchall()


@router.get('/orders/{order_id}', dependencies=read)
def order_details(order_id: OrderID, user=Depends(auth.get_current_user)):
    if user.get('role') not in ('super_admin','logistics_manager'):
        raise HTTPException(403,'Order details are not available to this account.')
    with account_connection() as db:
        check_installed(db)
        upgraded = kosovo_columns(db)
        municipality = "coalesce(o.delivery_address_details->>'municipality',o.city)" if upgraded else 'o.city'
        currency = 'o.currency' if upgraded else "'GBP'::text"
        delivery_fee = 'o.delivery_fee' if upgraded else '0::numeric'
        details = 'o.delivery_address_details' if upgraded else 'NULL::jsonb'
        row = db.execute(f"""SELECT o.order_id::text,
                concat('ORD-',extract(year from o.created_at)::int,'-',lpad(o.order_id::text,6,'0')) AS order_reference,
                o.status,o.created_at,o.user_id::text,coalesce(nullif(concat_ws(' ',o.recipient_first_name,o.recipient_last_name),''),
                    concat_ws(' ',buyer.first_name,buyer.last_name)) AS customer_name,
                buyer.email,o.phone,o.address,o.city,{municipality} AS municipality,o.postal_code,o.country,
                {details} AS delivery_address_details,o.items,o.total,{currency} AS currency,{delivery_fee} AS delivery_fee,
                o.payment_method,o.courier AS selected_courier_key,preferred.name AS selected_courier,company.name AS assigned_courier,
                s.status AS shipment_status,s.tracking_code::text AS tracking_reference,
                i.invoice_no,o.status_history,s.history AS shipment_history,
                coalesce(pay.paid,0) AS paid,coalesce(pay.refunded,0) AS refunded,
                coalesce(pay.paid,0)-coalesce(pay.refunded,0) AS net_paid
            FROM public.customer_orders o JOIN public.users buyer USING(user_id)
            LEFT JOIN public.logistics_shipments s USING(order_id)
            LEFT JOIN public.logistics_couriers company USING(courier_id)
            LEFT JOIN LATERAL (SELECT c.name FROM public.logistics_couriers c
                WHERE lower(c.name)=lower('Posta '||o.courier) OR lower(c.name)=lower(o.courier)
                ORDER BY CASE WHEN lower(c.name)=lower('Posta '||o.courier) THEN 0 ELSE 1 END LIMIT 1) preferred ON true
            LEFT JOIN public.operational_invoices i USING(order_id)
            LEFT JOIN LATERAL (SELECT sum(amount) FILTER (WHERE kind='payment') AS paid,
                    sum(amount) FILTER (WHERE kind='refund') AS refunded
                FROM public.operational_payment_events e WHERE e.order_id=o.order_id) pay ON true
            WHERE o.order_id=%s""",(order_id,)).fetchone()
        if not row:
            raise HTTPException(404,'Order not found.')
        row['status_history'] = row.get('status_history') or []
        row['shipment_history'] = row.get('shipment_history') or []
        row['payment_status'] = ('paid' if row['net_paid'] >= row['total'] else
            'partial' if row['net_paid'] > 0 else 'outstanding')
        return row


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


@router.get('/couriers/{courier_id}/staff', dependencies=read)
def courier_staff(courier_id: int = Path(gt=0, le=9223372036854775807)):
    with account_connection() as db:
        check_installed(db)
        if not db.execute("SELECT to_regclass('public.logistics_courier_staff') IS NOT NULL AS ready").fetchone()['ready']:
            raise HTTPException(503,'Courier staff assignments are not configured. Apply the development courier-membership setup.')
        if not db.execute('SELECT 1 FROM public.logistics_couriers WHERE courier_id=%s',(courier_id,)).fetchone():
            raise HTTPException(404,'Courier company not found.')
        return db.execute("""SELECT u.user_id::text,u.first_name,u.last_name
            FROM public.logistics_courier_staff cs JOIN public.users u USING(user_id)
            WHERE cs.courier_id=%s AND u.is_active AND u.role='courier'
            ORDER BY u.last_name,u.first_name,u.user_id""",(courier_id,)).fetchall()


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
def register_shipment(order_id: OrderID, payload: ShipmentInput, tasks: BackgroundTasks = None,
                      user=Depends(auth.get_current_user)):
    with account_connection() as db:
        check_installed(db)
        municipality = "coalesce(delivery_address_details->>'municipality',city)" if kosovo_columns(db) else 'city'
        order = db.execute('SELECT status,country,' + municipality +
                           ' AS city,courier,user_id FROM public.customer_orders WHERE order_id=%s FOR UPDATE',
                           (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, 'Order not found.')
        if order['status'] not in ('confirmed', 'processing'):
            raise HTTPException(409, 'Confirm the order before registering a shipment.')
        if order['country'] != 'Kosovo':
            raise HTTPException(409, 'Delivery is available only within Kosovo.')
        courier = db.execute("""SELECT c.name FROM public.logistics_couriers c
            JOIN public.logistics_zones z USING(courier_id)
            WHERE c.courier_id=%s AND lower(z.country)=lower(%s) AND lower(z.city)=lower(%s)""",
            (payload.courier_id, order['country'], order['city'])).fetchone()
        if not courier:
            raise HTTPException(409, 'The courier does not cover this destination.')
        changed = bool(order['courier']) and courier_key(order['courier']) != courier_key(courier['name'])
        if changed and not payload.change_reason:
            raise HTTPException(422,'Enter a reason for changing the customer-selected courier.')
        staff = db.execute("""SELECT 1 FROM public.logistics_courier_staff cs JOIN public.users u USING(user_id)
            WHERE cs.courier_id=%s AND cs.user_id=%s AND u.is_active AND u.role='courier' FOR SHARE OF u""",
            (payload.courier_id,payload.assigned_user_id)).fetchone()
        if not staff:
            raise HTTPException(409,'Select an active courier staff member from the chosen courier company.')
        event = audit_event(user, 'registered', payload.notes)
        if changed:
            event['courier_change_reason'] = payload.change_reason
        shipment = db.execute("""
            INSERT INTO public.logistics_shipments(order_id,courier_id,tracking_code,history)
            VALUES (%s,%s,%s,%s) ON CONFLICT (order_id) DO NOTHING RETURNING tracking_code
            """, (order_id, payload.courier_id, uuid4(), Jsonb([event]))).fetchone()
        if not shipment:
            raise HTTPException(409, 'Order already has a shipment.')
        assignment = audit_event(user,'assigned')
        assignment.update(event='courier_assignment',assigned_user_id=str(payload.assigned_user_id),
                          courier_id=str(payload.courier_id))
        db.execute('UPDATE public.logistics_shipments SET assigned_user_id=%s,history=history||%s WHERE order_id=%s',
                   (payload.assigned_user_id,Jsonb([assignment]),order_id))
        if order['status'] == 'confirmed':
            order_actor(db,user)
            db.execute("UPDATE public.customer_orders SET status='processing' WHERE order_id=%s", (order_id,))
            publish_order_event(db, order_id, 'processing')
        publish_order_event(db, order_id, 'registered')
        notify(db,payload.assigned_user_id,f'assignment:{order_id}:1','delivery','A delivery was assigned to you',order=order_id)
        publish_order_event(db,order_id,'assigned',sequence=1)
        recipient = db.execute("""SELECT u.email,to_jsonb(u)->'notification_preferences' AS notification_preferences
            FROM public.users u WHERE u.user_id=%s AND u.is_active""",(order['user_id'],)).fetchone()
    if tasks is not None and recipient and recipient['email'] and email_allowed(recipient,'delivery'):
        tasks.add_task(send_shipping_confirmation,recipient['email'],order_id,shipment['tracking_code'])
    return {'order_id':str(order_id),'tracking_reference':str(shipment['tracking_code']),
            'courier':courier['name'],'assigned_user_id':str(payload.assigned_user_id),'status':'registered'}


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
