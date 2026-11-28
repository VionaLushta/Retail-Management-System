"""Checkout for authenticated customer accounts."""
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import auth, neon_runtime
from .account_database import account_connection
from .database import DatabaseAccessError
from .order_email import send_order_confirmation, send_order_status
from .routes import DB, validate_query
from .schemas import Page

router = APIRouter(prefix='/api/my/orders', tags=['orders'],
                   dependencies=[Depends(auth.check_same_origin)])
CUSTOMER = Depends(auth.require_roles('customer'))
ORDER_COLUMNS = 'order_id,created_at,payment_method,total'
DeliveryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RecipientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Courier = Literal['lumi', 'mali', 'ylli']
OrderStatus = Literal['pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled']
OrderID = Annotated[int, Path(ge=1, le=9223372036854775807)]
staff_router = APIRouter(prefix='/api/staff/orders', tags=['orders'],
                         dependencies=[Depends(auth.check_same_origin), Depends(auth.require_roles('super_admin'))])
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


class OrderSummary(BaseModel):
    order_id: str
    user_id: str
    total: Decimal
    status: OrderStatus
    created_at: datetime

    @model_validator(mode='before')
    @classmethod
    def stringify_ids(cls, row):
        return {**row, 'order_id': str(row['order_id']), 'user_id': str(row['user_id'])}


class PurchasedItem(OrderItem):
    stock_code: str
    description: str | None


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


class StatusChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: OrderStatus


SUMMARY_COLUMNS = 'order_id, user_id, total, status, created_at'
DETAIL_COLUMNS = SUMMARY_COLUMNS + (', payment_method, address, city, postal_code, country, phone, '
                                    'items, recipient_first_name, recipient_last_name, courier, '
                                    'delivery_latitude, delivery_longitude')


def order_history(page, page_size, user_id=None):
    where, params = (' WHERE user_id=%s', (user_id,)) if user_id is not None else ('', ())
    with account_connection() as db:
        total = db.execute('SELECT count(*) AS total FROM public.customer_orders' + where, params).fetchone()['total']
        rows = db.execute('SELECT ' + SUMMARY_COLUMNS + ' FROM public.customer_orders' + where +
                          ' ORDER BY order_id DESC LIMIT %s OFFSET %s',
                          (*params, page_size, (page - 1) * page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('', response_model=Page[OrderSummary], dependencies=[Depends(validate_query)])
def my_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100),
              customer=Depends(auth.require_roles('customer'))):
    return order_history(page, page_size, customer['user_id'])


@router.get('/{order_id}', response_model=OrderDetail)
def my_order(order_id: OrderID, customer=Depends(auth.require_roles('customer'))):
    with account_connection() as db:
        row = db.execute('SELECT ' + DETAIL_COLUMNS +
                         ' FROM public.customer_orders WHERE order_id=%s AND user_id=%s',
                         (order_id, customer['user_id'])).fetchone()
    if row is None:
        raise HTTPException(404, 'Order not found.')
    return row


@staff_router.get('', response_model=Page[OrderSummary], dependencies=[Depends(validate_query)])
def staff_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100)):
    return order_history(page, page_size)


@staff_router.patch('/{order_id}/status', response_model=OrderSummary, dependencies=[Depends(auth.same_origin)])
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
        updated = db.execute('UPDATE public.customer_orders SET status=%s WHERE order_id=%s RETURNING ' +
                             SUMMARY_COLUMNS, (payload.status, order_id)).fetchone()
        recipient = db.execute('SELECT email FROM public.users WHERE user_id=%s', (row['user_id'],)).fetchone()
    tasks.add_task(send_order_status, recipient['email'], order_id, payload.status)
    return updated


class HistoricalOrderItem(BaseModel):
    stock_code: str
    description: str | None
    quantity: int
    unit_price: Decimal


class RecoveredOrder(BaseModel):
    order_id: str
    created_at: datetime
    payment_method: Literal['cash', 'card']
    total: Decimal
    status: Literal['recorded'] = 'recorded'
    items: list[HistoricalOrderItem]


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[OrderItem] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def unique_products(self):
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError('Each product must appear only once.')
        return self


class QuoteItem(BaseModel):
    product_id: int
    available: bool
    unit_price: Decimal | None


@router.get('/requests/{request_id}', response_model=RecoveredOrder)
def order_by_request(request_id: UUID, db: DB, customer=CUSTOMER):
    row = db.execute('SELECT ' + ORDER_COLUMNS + ', items FROM public.customer_orders'
                     ' WHERE user_id=%s AND request_id=%s', (customer['user_id'], request_id)).fetchone()
    if row is None:
        raise HTTPException(404, 'Order not found.')
    return {**row, 'order_id': str(row['order_id'])}


def available_products(db, items):
    return db.execute('''SELECT product_id, stock_code, description, unit_price
        FROM public.products WHERE product_id=ANY(%s) AND is_active AND unit_price>0''',
        ([item.product_id for item in items],)).fetchall()


@router.post('/quote', response_model=list[QuoteItem], dependencies=[Depends(auth.same_origin), CUSTOMER])
def order_quote(payload: QuoteRequest, db: DB, customer=CUSTOMER):
    prices = {row['product_id']: row['unit_price'] for row in available_products(db, payload.items)}
    return [dict(product_id=item.product_id, available=item.product_id in prices,
                 unit_price=prices.get(item.product_id)) for item in payload.items]


def find_order(db, user_id, request_id):
    return db.execute('''SELECT order_id, request_hash, payment_method, total
        FROM public.customer_orders WHERE user_id=%s AND request_id=%s''',
        (user_id, request_id)).fetchone()


def save_order(db, user_id, payload):
    request_hash = sha256(payload.model_dump_json(exclude={'request_id'}, exclude_none=True).encode()).hexdigest()
    order = find_order(db, user_id, payload.request_id)
    new_items = None
    if not order:
        products = available_products(db, payload.items)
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
                           courier=payload.delivery.courier if payload.delivery else None)
    return receipt, new_items


@router.post('', response_model=OrderReceipt, response_model_exclude_none=True, status_code=201,
             dependencies=[Depends(auth.same_origin)])
def place_order(payload: CheckoutRequest, tasks: BackgroundTasks, customer=CUSTOMER):
    if not neon_runtime.required():
        raise DatabaseAccessError('Checkout requires the protected Neon profile.')
    with account_connection() as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                   (f"retail-order:{customer['user_id']}:{payload.request_id}",))
        receipt, new_items = save_order(db, customer['user_id'], payload)
    if new_items is not None:
        tasks.add_task(send_order_confirmation, {'email': customer['email']}, receipt, new_items)
    return receipt
