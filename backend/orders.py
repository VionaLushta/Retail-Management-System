"""Checkout for authenticated customer accounts."""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import auth, neon_runtime
from .account_database import account_connection
from .database import DatabaseAccessError
from .order_email import send_order_confirmation, send_order_status
from .schemas import Page, Product
from .kosovo import KosovoAddressDetails, PostalCode, KosovoPhone

router = APIRouter(prefix='/api/my/orders', tags=['orders'])
DeliveryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RecipientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Courier = Literal['lumi', 'mali', 'ylli']
OrderStatus = Literal['pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled']
OrderID = Annotated[int, Path(ge=1, le=9223372036854775807)]
staff_router = APIRouter(prefix='/api/staff/orders', tags=['orders'])
TRANSITIONS = {
    'pending': {'confirmed', 'cancelled'},
    'confirmed': {'processing', 'cancelled'},
    'processing': {'shipped', 'cancelled'},
    'shipped': {'delivered'},
    'delivered': set(),
    'cancelled': set(),
}


class DeliveryDetails(BaseModel):
    model_config = ConfigDict(extra='forbid')
    first_name: RecipientName
    last_name: RecipientName
    courier: Courier


class OrderItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int = Field(strict=True, gt=0, le=9223372036854775807)
    quantity: int = Field(strict=True, ge=1, le=99)
    unit_price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class DeliveryLocation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    address: DeliveryText
    city: DeliveryText
    postal_code: DeliveryText
    country: DeliveryText
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^\+?[0-9][0-9 .()-]{5,29}$')]
    payment_method: Literal['cash', 'card']
    items: list[OrderItem] = Field(min_length=1, max_length=100)
    delivery: DeliveryDetails | None = None
    location: DeliveryLocation | None = None
    address_details: KosovoAddressDetails | None = None

    @model_validator(mode='after')
    def unique_products(self):
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError('Each product must appear only once.')
        return self


class OrderReceipt(BaseModel):
    order_id: str
    customer_id: str
    payment_method: Literal['cash', 'card']
    total: Decimal
    courier: Courier | None = None
    currency: Literal['GBP', 'EUR'] = 'GBP'


class KosovoCheckoutRequest(CheckoutRequest):
    country: Literal['Kosovo'] = 'Kosovo'
    phone: KosovoPhone
    postal_code: PostalCode
    address_details: KosovoAddressDetails


class OrderSummary(BaseModel):
    order_id: str
    user_id: str
    total: Decimal
    status: OrderStatus
    created_at: datetime
    currency: Literal['GBP','EUR'] = 'GBP'

    @model_validator(mode='before')
    @classmethod
    def stringify_ids(cls, row):
        return {**row, 'order_id': str(row['order_id']), 'user_id': str(row['user_id'])}


class PurchasedItem(OrderItem):
    stock_code: str
    description: str | None


class OrderEvent(BaseModel):
    status: OrderStatus
    occurred_at: datetime


class ShipmentEvent(BaseModel):
    status: str
    at: datetime


class CustomerShipment(BaseModel):
    tracking_code: UUID
    courier: str
    status: str
    collection_status: str
    history: list[ShipmentEvent]


class OrderDetail(OrderSummary):
    payment_method: Literal['cash', 'card']
    address: str
    city: str
    postal_code: str
    country: str
    phone: str
    items: list[PurchasedItem]
    recipient_first_name: str | None
    recipient_last_name: str | None
    courier: Courier | None
    delivery_latitude: float | None
    delivery_longitude: float | None
    status_history: list[OrderEvent] = Field(default_factory=list)
    shipment: CustomerShipment | None = None
    delivery_address_details: KosovoAddressDetails | None = None


class PurchaseEntry(BaseModel):
    order_id: str
    created_at: datetime
    status: OrderStatus
    product: PurchasedItem
    currency: Literal['GBP','EUR'] = 'GBP'

    @model_validator(mode='before')
    @classmethod
    def stringify_id(cls, row):
        return {**row, 'order_id': str(row['order_id'])}


class HistoryFilters(BaseModel):
    page: int = Field(default=1, ge=1, le=1000000)
    page_size: int = Field(default=12, ge=1, le=100)
    search: str = Field(default='', max_length=150)
    order_number: int | None = Field(default=None, ge=1, le=9223372036854775807)
    status: OrderStatus | None = None
    payment_method: Literal['cash', 'card'] | None = None
    from_date: date | None = None
    to_date: date | None = None
    sort: Literal['newest', 'oldest'] = 'newest'

    @model_validator(mode='after')
    def valid_range(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError('Start date must be on or before the end date.')
        return self


class StatusChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: OrderStatus


SUMMARY_COLUMNS = 'order_id, user_id, total, status, created_at'
DETAIL_COLUMNS = SUMMARY_COLUMNS + (', payment_method, address, city, postal_code, country, phone, '
                                    'items, recipient_first_name, recipient_last_name, courier, '
                                    'delivery_latitude, delivery_longitude')


def kosovo_columns(db):
    return db.execute("""SELECT EXISTS(SELECT 1 FROM pg_attribute
        WHERE attrelid='public.customer_orders'::regclass AND attname='currency' AND NOT attisdropped)
        AS present""").fetchone()['present']


def order_history(page, page_size, user_id=None):
    where, params = (' WHERE user_id=%s', (user_id,)) if user_id is not None else ('', ())
    with account_connection() as db:
        total = db.execute('SELECT count(*) AS total FROM public.customer_orders' + where, params).fetchone()['total']
        columns = SUMMARY_COLUMNS + (', currency' if kosovo_columns(db) else '')
        rows = db.execute('SELECT ' + columns + ' FROM public.customer_orders' + where +
                          ' ORDER BY order_id DESC LIMIT %s OFFSET %s',
                          (*params, page_size, (page - 1) * page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


def customer_history(user_id, filters, *, purchases=False):
    conditions = ['o.user_id=%s']
    params = [user_id]
    for value, predicate in (
        (filters.order_number, 'o.order_id=%s'),
        (filters.status, 'o.status=%s'),
        (filters.payment_method, 'o.payment_method=%s'),
        (filters.from_date, "o.created_at >= (%s::date::timestamp AT TIME ZONE 'UTC')"),
        (filters.to_date, "o.created_at < ((%s::date + 1)::timestamp AT TIME ZONE 'UTC')"),
    ):
        if value is not None:
            conditions.append(predicate)
            params.append(value)
    source = ' FROM public.customer_orders o'
    columns = ', '.join('o.' + name.strip() for name in DETAIL_COLUMNS.split(','))
    direction = 'ASC' if filters.sort == 'oldest' else 'DESC'
    ordering = f' ORDER BY o.created_at {direction}, o.order_id {direction}'
    if purchases:
        source += ' CROSS JOIN LATERAL jsonb_array_elements(o.items) WITH ORDINALITY AS line(item, position)'
        columns = 'o.order_id, o.created_at, o.status, line.item AS product'
        ordering += ', line.position'
    if filters.search:
        match = "strpos(lower(coalesce(item->>'description', item->>'stock_code', '')), lower(%s)) > 0"
        conditions.append(match if purchases else
                          'EXISTS (SELECT 1 FROM jsonb_array_elements(o.items) AS entry(item) WHERE ' + match + ')')
        params.append(filters.search)
    where = ' WHERE ' + ' AND '.join(conditions)
    with account_connection() as db:
        if kosovo_columns(db):
            columns += ', o.currency'
            if not purchases:
                columns += ', o.delivery_address_details'
        total = db.execute('SELECT count(*) AS total' + source + where, params).fetchone()['total']
        rows = db.execute('SELECT ' + columns + source + where + ordering + ' LIMIT %s OFFSET %s',
                          (*params, filters.page_size, (filters.page - 1) * filters.page_size)).fetchall()
    return dict(items=rows, total=total, page=filters.page, page_size=filters.page_size)


@router.get('', response_model=Page[OrderDetail], dependencies=[Depends(auth.same_origin_with_query)])
def my_orders(filters: Annotated[HistoryFilters, Query()], customer=Depends(auth.require_roles('customer'))):
    return customer_history(customer['user_id'], filters)


@router.get('/purchases', response_model=Page[PurchaseEntry], dependencies=[Depends(auth.same_origin_with_query)])
def my_purchases(filters: Annotated[HistoryFilters, Query()], customer=Depends(auth.require_roles('customer'))):
    return customer_history(customer['user_id'], filters, purchases=True)


class AccountOverview(BaseModel):
    member_since: datetime
    counts: dict[OrderStatus, int]
    recent_orders: list[OrderDetail]


@router.get('/overview', response_model=AccountOverview, dependencies=[Depends(auth.same_origin)])
def account_overview(customer=Depends(auth.require_roles('customer'))):
    user_id = customer['user_id']
    with account_connection() as db:
        member = db.execute('SELECT created_at FROM public.users WHERE user_id=%s AND is_active',
                            (user_id,)).fetchone()
        if member is None:
            raise HTTPException(401, 'Account unavailable.')
        counts = db.execute("""
            SELECT status, count(*) AS total FROM public.customer_orders WHERE user_id=%s GROUP BY status
            """, (user_id,)).fetchall()
        columns = DETAIL_COLUMNS + (', currency, delivery_address_details' if kosovo_columns(db) else '')
        recent = db.execute('SELECT ' + columns +
                            ' FROM public.customer_orders WHERE user_id=%s '
                            'ORDER BY created_at DESC, order_id DESC LIMIT 3', (user_id,)).fetchall()
    return dict(member_since=member['created_at'],
                counts={row['status']: row['total'] for row in counts}, recent_orders=recent)


@router.get('/{order_id}', response_model=OrderDetail, dependencies=[Depends(auth.same_origin)])
def my_order(order_id: OrderID, customer=Depends(auth.require_roles('customer'))):
    with account_connection() as db:
        row = db.execute('SELECT ' + DETAIL_COLUMNS +
                         ' FROM public.customer_orders WHERE order_id=%s AND user_id=%s',
                         (order_id, customer['user_id'])).fetchone()
        if row is None:
            raise HTTPException(404, 'Order not found.')
        if kosovo_columns(db):
            row.update(db.execute('SELECT currency,delivery_address_details FROM public.customer_orders '
                                  'WHERE order_id=%s AND user_id=%s', (order_id, customer['user_id'])).fetchone())
        available = db.execute("SELECT to_regclass('public.order_status_events') IS NOT NULL AS present").fetchone()
        if available['present']:
            row['status_history'] = db.execute("""
                SELECT e.status, e.occurred_at FROM public.order_status_events e
                JOIN public.customer_orders o ON o.order_id=e.order_id
                WHERE o.order_id=%s AND o.user_id=%s ORDER BY e.event_id
                """, (order_id, customer['user_id'])).fetchall()
        if db.execute("SELECT to_regclass('public.logistics_shipments') IS NOT NULL AS present").fetchone()['present']:
            row['shipment'] = db.execute("""
                SELECT s.tracking_code, c.name AS courier, s.status, s.collection_status, s.history
                FROM public.logistics_shipments s JOIN public.logistics_couriers c USING(courier_id)
                JOIN public.customer_orders o USING(order_id) WHERE o.order_id=%s AND o.user_id=%s
                """, (order_id, customer['user_id'])).fetchone()
    return row


@router.get('/{order_id}/products/{product_id}', response_model=Product, dependencies=[Depends(auth.same_origin)])
def reorder_product(order_id: OrderID, product_id: OrderID, customer=Depends(auth.require_roles('customer'))):
    with account_connection() as db:
        has_stock = db.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_attribute
            WHERE attrelid='public.products'::regclass AND attname='stock_quantity'
            AND NOT attisdropped) AS present
            """).fetchone()['present']
        availability = ' AND p.stock_quantity > 0' if has_stock else ''
        product = db.execute("""
            SELECT p.product_id, p.stock_code, p.description, p.unit_price AS current_price, p.is_active
            FROM public.products p
            WHERE p.product_id=%s AND p.is_active AND p.unit_price>0
              AND EXISTS (SELECT 1 FROM public.customer_orders o
                CROSS JOIN LATERAL jsonb_array_elements(o.items) AS line(item)
                WHERE o.order_id=%s AND o.user_id=%s AND item->>'product_id'=p.product_id::text)
            """ + availability, (product_id, order_id, customer['user_id'])).fetchone()
    if product is None:
        raise HTTPException(404, 'Product unavailable.')
    return product


@router.post('/{order_id}/cancel', response_model=OrderSummary, dependencies=[Depends(auth.same_origin)])
def cancel_order(order_id: OrderID, tasks: BackgroundTasks, customer=Depends(auth.require_roles('customer'))):
    with account_connection() as db:
        row = db.execute('SELECT ' + SUMMARY_COLUMNS +
                         ' FROM public.customer_orders WHERE order_id=%s AND user_id=%s FOR UPDATE',
                         (order_id, customer['user_id'])).fetchone()
        if row is None:
            raise HTTPException(404, 'Order not found.')
        if row['status'] == 'cancelled':
            return row
        if row['status'] != 'pending':
            raise HTTPException(409, 'Only pending orders may be cancelled by customers.')
        updated = db.execute("UPDATE public.customer_orders SET status='cancelled' "
                             'WHERE order_id=%s AND user_id=%s RETURNING ' + SUMMARY_COLUMNS,
                             (order_id, customer['user_id'])).fetchone()
    tasks.add_task(send_order_status, customer['email'], order_id, 'cancelled')
    return updated


@staff_router.get('', response_model=Page[OrderSummary],
                  dependencies=[Depends(auth.same_origin_with_query), Depends(auth.require_roles('super_admin'))])
def staff_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100)):
    return order_history(page, page_size)


@staff_router.patch('/{order_id}/status', response_model=OrderSummary,
                    dependencies=[Depends(auth.same_origin), Depends(auth.require_roles('super_admin'))])
def update_status(order_id: OrderID, payload: StatusChange, tasks: BackgroundTasks):
    with account_connection() as db:
        row = db.execute('SELECT ' + SUMMARY_COLUMNS +
                         ' FROM public.customer_orders WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Order not found.')
        if row['status'] == payload.status:
            return row
        if payload.status not in TRANSITIONS[row['status']]:
            raise HTTPException(409, 'Order status cannot transition to this value.')
        available = db.execute("SELECT to_regclass('public.logistics_shipments') IS NOT NULL AS present").fetchone()
        if available['present'] and db.execute('SELECT 1 FROM public.logistics_shipments WHERE order_id=%s',
                                               (order_id,)).fetchone():
            raise HTTPException(409, 'Manage this order through its logistics shipment.')
        updated = db.execute('UPDATE public.customer_orders SET status=%s WHERE order_id=%s RETURNING ' +
                             SUMMARY_COLUMNS, (payload.status, order_id)).fetchone()
        recipient = db.execute('SELECT email FROM public.users WHERE user_id=%s', (row['user_id'],)).fetchone()
    tasks.add_task(send_order_status, recipient['email'], order_id, payload.status)
    return updated


def find_order(db, user_id, request_id):
    return db.execute('''SELECT order_id, request_hash, payment_method, total
        FROM public.customer_orders WHERE user_id=%s AND request_id=%s''',
        (user_id, request_id)).fetchone()


def save_order(db, user_id, payload):
    request_hash = sha256(payload.model_dump_json(exclude={'request_id'}, exclude_none=True).encode()).hexdigest()
    order = find_order(db, user_id, payload.request_id)
    new_items = None
    if not order:
        products = db.execute('''SELECT product_id, stock_code, description, unit_price
            FROM public.products WHERE product_id=ANY(%s) AND is_active AND unit_price>0''',
            ([item.product_id for item in payload.items],)).fetchall()
        by_id = {product['product_id']: product for product in products}
        items = []
        total = Decimal('0.00')
        for item in payload.items:
            product = by_id.get(item.product_id)
            if not product or product['unit_price'] != item.unit_price:
                raise HTTPException(409, 'Product availability or price changed.')
            total += product['unit_price'] * item.quantity
            items.append({**product, 'unit_price': str(product['unit_price']), 'quantity': item.quantity})
        values = (user_id, payload.request_id, request_hash, payload.address, payload.city,
                  payload.postal_code, payload.country, payload.phone, payload.payment_method,
                  Jsonb(items), total)
        delivery = payload.delivery
        extra_columns = ', recipient_first_name, recipient_last_name, courier' if delivery else ''
        extra_values = ', %s, %s, %s' if delivery else ''
        if delivery:
            values += (delivery.first_name, delivery.last_name, delivery.courier)
        if payload.location:
            extra_columns += ', delivery_latitude, delivery_longitude'
            extra_values += ', %s, %s'
            values += (payload.location.latitude, payload.location.longitude)
        if payload.address_details:
            extra_columns += ', currency, delivery_address_details'
            extra_values += ', %s, %s'
            values += ('EUR', Jsonb(payload.address_details.model_dump(mode='json')))
        order = db.execute(f'''INSERT INTO public.customer_orders
            (user_id, request_id, request_hash, address, city, postal_code, country, phone,
             payment_method, items, total{extra_columns})
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s{extra_values})
            ON CONFLICT (user_id, request_id) DO NOTHING
            RETURNING order_id, request_hash, payment_method, total''', values).fetchone()
        if order:
            new_items = items
        else:
            order = find_order(db, user_id, payload.request_id)
    if order['request_hash'] != request_hash:
        raise HTTPException(409, 'Checkout reference was already used.')
    receipt = OrderReceipt(order_id=str(order['order_id']), customer_id=str(user_id),
                           payment_method=order['payment_method'], total=order['total'],
                           courier=payload.delivery.courier if payload.delivery else None,
                           currency='EUR' if payload.address_details else 'GBP')
    return receipt, new_items


@router.post('', response_model=OrderReceipt, response_model_exclude_none=True, status_code=201,
             dependencies=[Depends(auth.same_origin)])
def place_order(payload: KosovoCheckoutRequest, tasks: BackgroundTasks, customer=Depends(auth.require_roles('customer'))):
    if not neon_runtime.required():
        raise DatabaseAccessError('Checkout requires the protected Neon profile.')
    try:
        with account_connection() as db:
            receipt, new_items = save_order(db, customer['user_id'], payload)
    except CheckViolation as exc:
        if exc.diag.constraint_name == 'customer_orders_stock_available':
            raise HTTPException(409, 'Product availability changed.') from exc
        raise
    if new_items is not None:
        tasks.add_task(send_order_confirmation, customer, receipt, payload, new_items)
    return receipt
