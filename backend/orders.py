"""Checkout for authenticated customer accounts."""
from datetime import datetime
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import auth, neon_runtime, dhl, store_extras
from .account_database import account_settings
from .account_database import account_connection
from .database import DatabaseAccessError, get_connection
from .order_email import send_order_confirmation, send_order_status
from .schemas import Page
from .search import pattern

def order_list_request(request: Request):
    auth.check_origin(request)
    params = request.query_params
    allowed = {'page', 'page_size', 'search'}
    if request.url.path == '/api/staff/orders':
        allowed |= {'status', 'sort', 'direction'}
    if set(params) - allowed or any(len(params.getlist(key)) != 1 for key in params):
        raise HTTPException(422, 'Unexpected or repeated query parameters.')


router = APIRouter(prefix='/api/my/orders', tags=['orders'])
DeliveryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RecipientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Courier = Literal['dhl', 'posta_ks', 'eds', 'albanian_courier']
OrderStatus = Literal['pending', 'confirmed', 'processing', 'shipped', 'delivered', 'cancelled']
OrderID = Annotated[int, Path(ge=1, le=9223372036854775807)]
staff_router = APIRouter(prefix='/api/staff/orders', tags=['orders'],
                         dependencies=[Depends(auth.require_roles('super_admin'))])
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
    discount: store_extras.Discount | None = None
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
    tracking_id: str | None = None
    carrier_managed: bool = False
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
    discount: store_extras.Discount | None = Field(default=None, exclude_if=lambda value: value is None)
    stock_code: str
    description: str | None


class OrderDetail(OrderSummary):
    can_dispatch: bool = False
    invoice_id: int | None = None
    payment_status: str | None = None
    payment_method: Literal['cash', 'card']
    address: str | None
    city: str | None
    postal_code: str | None
    country: str | None
    phone: str | None
    items: list[PurchasedItem]
    recipient_first_name: str | None
    recipient_last_name: str | None
    courier: Courier | None
    delivery_latitude: float | None
    delivery_longitude: float | None


class StatusChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: OrderStatus


SUMMARY_COLUMNS = ("order_id, user_id, total, status, created_at, tracking_id, "
                   "dispatch_state IS NOT NULL AS carrier_managed")
DETAIL_COLUMNS = SUMMARY_COLUMNS + (
    ", payment_method, address, city, postal_code, country, phone, items, "
    "recipient_first_name, recipient_last_name, "
    "CASE WHEN courier IN ('lumi','mali','ylli') THEN NULL ELSE courier END AS courier, "
    "delivery_latitude, delivery_longitude")



def order_columns(db, columns):
    if getattr(db, 'dispatch_ready', True) is False:
        return columns.replace(SUMMARY_COLUMNS,
            'order_id, user_id, total, status, created_at, NULL AS tracking_id, false AS carrier_managed')
    return columns


def require_dispatch_schema(db):
    if getattr(db, 'dispatch_ready', True) is False:
        raise HTTPException(503, 'Courier selection is temporarily unavailable. Please try again later.')


def order_history(page, page_size, user_id=None, *, status=None, sort='order_id', direction='desc', search=None):
    conditions, params = [], []
    if user_id is not None:
        conditions.append('user_id=%s')
        params.append(user_id)
    if status is not None:
        conditions.append('status=%s')
        params.append(status)
    if search and search.strip():
        fields = ['order_id', 'status'] if user_id is not None else ['order_id', 'status', 'user_id']
        conditions.append('(' + ' OR '.join(f"CAST({field} AS text) ILIKE %s ESCAPE '!'" for field in fields) + ')')
        params.extend([pattern(search)] * len(fields))
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    order_by = {
        'order_id': 'order_id', 'created_at': 'created_at', 'total': 'total', 'status': 'status',
    }[sort] + {'asc': ' ASC', 'desc': ' DESC'}[direction]
    with account_connection() as db:
        total = db.execute('SELECT count(*) AS total FROM public.customer_orders' + where, params).fetchone()['total']
        rows = db.execute('SELECT ' + order_columns(db, SUMMARY_COLUMNS) + ' FROM public.customer_orders' + where +
                          f' ORDER BY {order_by}, order_id DESC LIMIT %s OFFSET %s',
                          (*params, page_size, (page - 1) * page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('', response_model=Page[OrderSummary], dependencies=[Depends(order_list_request)])
def my_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100),
              search: str | None = Query(None, max_length=200),
              customer=Depends(auth.require_roles('customer'))):
    return order_history(page, page_size, customer['user_id'], search=search)


@router.post('/{order_id}/cancel', response_model=OrderSummary, dependencies=[Depends(auth.same_origin)])
def cancel_order(order_id: OrderID, tasks: BackgroundTasks, customer=Depends(auth.require_roles('customer'))):
    with account_connection() as db:
        row = db.execute("UPDATE public.customer_orders SET status='cancelled' "
                         "WHERE order_id=%s AND user_id=%s AND status='pending' RETURNING " + order_columns(db, SUMMARY_COLUMNS),
                         (order_id, customer['user_id'])).fetchone()
        if not row:
            raise HTTPException(409, 'Only your pending orders can be cancelled.')
    tasks.add_task(send_order_status, customer['email'], order_id, 'cancelled')
    return row


@router.get('/{order_id}', response_model=OrderDetail, dependencies=[Depends(auth.same_origin)])
def my_order(order_id: OrderID, customer=Depends(auth.require_roles('customer'))):
    return read_order(order_id, user_id=customer['user_id'])


def read_order(order_id, *, user_id=None):
    owner_filter, params = (' AND user_id=%s', (user_id,)) if user_id is not None else ('', ())
    with account_connection() as db:
        row = db.execute('SELECT ' + order_columns(db, DETAIL_COLUMNS) +
                         ' FROM public.customer_orders WHERE order_id=%s' + owner_filter,
                         (order_id, *params)).fetchone()
    if row is None:
        raise HTTPException(404, 'Order not found.')
    with closing(get_connection()) as reader:
        linked = next(reader).execute("""SELECT invoice_id,to_jsonb(invoices)->>'payment_status' AS payment_status
            FROM public.invoices WHERE invoice_no=%s AND to_jsonb(invoices)->>'order_id'=%s""",
            (f'WEB-{order_id}', str(order_id))).fetchone()
        if linked:
            row.update(linked)
    return row


@staff_router.get('', response_model=Page[OrderSummary], dependencies=[Depends(order_list_request)])
def staff_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100),
                 search: str | None = Query(None, max_length=200),
                 status: OrderStatus | None = None,
                 sort: Literal['order_id', 'created_at', 'total', 'status'] = 'order_id',
                 direction: Literal['asc', 'desc'] = 'desc'):
    return order_history(page, page_size, status=status, sort=sort, direction=direction, search=search)


@staff_router.get('/{order_id}', response_model=OrderDetail, dependencies=[Depends(auth.same_origin)])
def staff_order(order_id: OrderID):
    row = read_order(order_id)
    if row.get('courier') == 'dhl' and row['status'] == 'processing' and not row.get('carrier_managed'):
        row['can_dispatch'] = dhl.enabled(account_settings(), row['payment_method'])
    return row


@staff_router.post('/{order_id}/dispatch', dependencies=[Depends(auth.same_origin)])
def dispatch(order_id: OrderID, parcel: dhl.Parcel):
    settings = account_settings()
    if not dhl.enabled(settings):
        raise HTTPException(409, 'DHL production shipping is disabled.')
    with account_connection() as db:
        require_dispatch_schema(db)
        row = db.execute("""SELECT order_id,country,address,city,postal_code,phone,
            recipient_first_name,recipient_last_name,payment_method,total
            FROM public.customer_orders WHERE order_id=%s AND courier='dhl'
            AND status='processing' AND dispatch_state IS NULL FOR UPDATE""", (order_id,)).fetchone()
        if not row:
            raise HTTPException(409, 'Order unavailable for dispatch.')
        if not dhl.enabled(settings, row['payment_method']):
            raise HTTPException(409, 'DHL payment method is not configured.')
        try:
            dhl.shipment(row, parcel, settings)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(422, 'Check Kosovo address, future shipping time and DHL payment settings.') from None
        state = {'phase': 'queued', 'parcel': parcel.model_dump(mode='json')}
        db.execute('UPDATE public.customer_orders SET dispatch_state=%s WHERE order_id=%s',
                   (Jsonb(state), order_id))
    return {'queued': True}


@staff_router.patch('/{order_id}/status', response_model=OrderSummary, dependencies=[Depends(auth.same_origin)])
def update_status(order_id: OrderID, payload: StatusChange, tasks: BackgroundTasks):
    with account_connection() as db:
        row = db.execute('SELECT ' + order_columns(db, SUMMARY_COLUMNS) +
                         ' FROM public.customer_orders WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Order not found.')
        if row['status'] == payload.status:
            return row
        if row.get('carrier_managed'):
            raise HTTPException(409, 'Shipment managed by DHL.')
        if payload.status not in TRANSITIONS[row['status']]:
            raise HTTPException(409, 'Order status cannot transition to this value.')
        updated = db.execute('UPDATE public.customer_orders SET status=%s WHERE order_id=%s RETURNING ' +
                             order_columns(db, SUMMARY_COLUMNS), (payload.status, order_id)).fetchone()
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
            FROM public.products WHERE product_id=ANY(%s) AND is_active AND unit_price>0
                AND stock_code NOT IN ('D', 'POST')''',
            ([item.product_id for item in payload.items],)).fetchall()
        by_id = {product['product_id']: product for product in products}
        items = []
        total = Decimal('0.00')
        factor = store_extras.discount_factor(payload.discount)
        for item in payload.items:
            product = by_id.get(item.product_id)
            if not product or product['unit_price'] != item.unit_price:
                raise HTTPException(409, 'Product availability or price changed.')
            price = store_extras.discounted_price(product['unit_price'], factor)
            total += price * item.quantity
            line = {**product, 'unit_price': str(price), 'quantity': item.quantity}
            if payload.discount:
                line['discount'] = payload.discount.model_dump()
            items.append(line)
        values = (user_id, payload.request_id, request_hash, payload.address, payload.city,
                  payload.postal_code, payload.country, payload.phone, payload.payment_method,
                  Jsonb(items), total)
        delivery = payload.delivery
        extra_columns = ', recipient_first_name, recipient_last_name, courier' if delivery else ''
        extra_values = ', %s, %s, %s' if delivery else ''
        if delivery:
            require_dispatch_schema(db)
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
def place_order(payload: CheckoutRequest, tasks: BackgroundTasks, customer=Depends(auth.require_roles('customer'))):
    if not neon_runtime.required():
        raise DatabaseAccessError('Checkout requires the protected Neon profile.')
    try:
        with account_connection() as db:
            receipt, new_items = save_order(db, customer['user_id'], payload)
    except CheckViolation as exc:
        if exc.diag.constraint_name == 'customer_orders_stock_available':
            raise HTTPException(409, 'Product availability or stock changed.') from exc
        raise
    if new_items is not None:
        tasks.add_task(send_order_confirmation, customer, receipt, payload, new_items)
    return receipt
