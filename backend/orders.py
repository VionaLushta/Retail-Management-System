"""Checkout for authenticated customer accounts."""
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field, model_validator

from . import auth, neon_runtime, store_extras
from .account_database import account_connection
from .communication import email_allowed, publish_order_event
from .database import DatabaseAccessError
from .kosovo import KosovoAddressDetails
from .order_email import send_confirmed_invoice, send_order_confirmation, send_order_status
from .routes import DB, STOCK_VALUE
from .pricing import EFFECTIVE_PRICE
from .schemas import Page

CUSTOMER = Depends(auth.require_roles('customer'))
ORDER_COLUMNS = 'order_id,created_at,payment_method,total'

def order_list_request(request: Request):
    auth.check_same_origin(request)
    params = request.query_params
    allowed = {'page', 'page_size'}
    if request.url.path == '/api/staff/orders':
        allowed |= {'status', 'sort', 'direction'}
    if set(params) - allowed or any(len(params.getlist(key)) != 1 for key in params):
        raise HTTPException(422, 'Unexpected or repeated query parameters.')


router = APIRouter(prefix='/api/my/orders', tags=['orders'])
DeliveryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RecipientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Courier = Literal['lumi', 'mali', 'ylli', 'dhl', 'posta_ks', 'eds', 'albanian_courier']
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
    discount: store_extras.Discount | None = None
    delivery: DeliveryDetails | None = None
    location: DeliveryLocation | None = None

    address_details: KosovoAddressDetails | None = None
    currency: Literal['GBP','EUR'] = 'GBP'
    expected_delivery_fee: Decimal | None = Field(default=None,ge=0,max_digits=12,decimal_places=2)
    exchange_rate: Decimal | None = Field(default=None,gt=0,max_digits=16,decimal_places=8)
    exchange_rate_date: date | None = None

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
    currency: Literal['GBP','EUR'] | None = None
    original_currency: Literal['GBP'] = 'GBP'
    exchange_rate: Decimal | None = None
    exchange_rate_date: date | None = None
    created_at: datetime

    @computed_field
    @property
    def order_reference(self) -> str:
        return f"ORD-{self.created_at.year}-{int(self.order_id):06d}"


class OrderSummary(BaseModel):
    order_id: str
    user_id: str
    total: Decimal
    status: OrderStatus
    created_at: datetime
    currency: Literal['GBP','EUR'] = 'GBP'

    @computed_field
    @property
    def order_reference(self) -> str:
        return f"ORD-{self.created_at.year}-{int(self.order_id):06d}"

    @model_validator(mode='before')
    @classmethod
    def stringify_ids(cls, row):
        return {**row, 'order_id': str(row['order_id']), 'user_id': str(row['user_id'])}


class PurchasedItem(OrderItem):
    # A purchased product snapshot can include newer catalog pricing fields
    # (for example regular_eur) that are not checkout line fields.
    model_config = ConfigDict(extra='ignore')
    # Older persisted orders may predate the catalog snapshot fields. Keep
    # their order details readable without inventing SKU metadata.
    stock_code: str | None = None
    description: str | None = None
    regular_eur: Decimal | None = Field(default=None, exclude_if=lambda value: value is None)
    discount: store_extras.Discount | None = Field(default=None, exclude_if=lambda value: value is None)
    original_unit_price: Decimal | None = Field(default=None, exclude_if=lambda value: value is None)
    original_currency: Literal['GBP'] | None = Field(default=None, exclude_if=lambda value: value is None)
    selected_currency: Literal['GBP','EUR'] | None = Field(default=None, exclude_if=lambda value: value is None)
    exchange_rate: Decimal | None = Field(default=None, exclude_if=lambda value: value is None)
    exchange_rate_date: date | None = Field(default=None, exclude_if=lambda value: value is None)


class OrderDetail(OrderSummary):
    tracking_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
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
    delivery_address_details: dict | None = None


class StatusChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: OrderStatus
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''

    @model_validator(mode='after')
    def cancellation_requires_reason(self):
        if self.status == 'cancelled' and not self.reason:
            raise ValueError('A cancellation reason is required.')
        return self


def order_actor(db, actor, reason=''):
    db.execute("SELECT set_config('retail.order_actor',%s,true),set_config('retail.order_reason',%s,true)",
               (str(actor['user_id']),reason))


SUMMARY_COLUMNS = 'order_id, user_id, total, status, created_at'
DETAIL_COLUMNS = SUMMARY_COLUMNS + (', payment_method, address, city, postal_code, country, phone, '
                                    'items, recipient_first_name, recipient_last_name, courier, '
                                    'delivery_latitude, delivery_longitude')


def kosovo_columns(db):
    return db.execute("""SELECT EXISTS(SELECT 1 FROM pg_attribute
        WHERE attrelid='public.customer_orders'::regclass AND attname='currency' AND NOT attisdropped)
        AS present""").fetchone()['present']


def order_currency_columns(db):
    return ', currency' if kosovo_columns(db) else ''


def order_history(page, page_size, user_id=None, *, status=None, sort='order_id', direction='desc'):
    conditions, params = [], []
    if user_id is not None:
        conditions.append('user_id=%s')
        params.append(user_id)
    if status is not None:
        conditions.append('status=%s')
        params.append(status)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    order_by = {
        'order_id': 'order_id', 'created_at': 'created_at', 'total': 'total', 'status': 'status',
    }[sort] + {'asc': ' ASC', 'desc': ' DESC'}[direction]
    with account_connection() as db:
        total = db.execute('SELECT count(*) AS total FROM public.customer_orders' + where, params).fetchone()['total']
        rows = db.execute('SELECT ' + SUMMARY_COLUMNS + order_currency_columns(db) + ' FROM public.customer_orders' + where +
                          f' ORDER BY {order_by}, order_id DESC LIMIT %s OFFSET %s',
                          (*params, page_size, (page - 1) * page_size)).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('', response_model=Page[OrderSummary], dependencies=[Depends(order_list_request)])
def my_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100),
              customer=Depends(auth.require_roles('customer'))):
    return order_history(page, page_size, customer['user_id'])


@router.get('/{order_id}', response_model=OrderDetail, dependencies=[Depends(auth.same_origin)])
def my_order(order_id: OrderID, customer=Depends(auth.require_roles('customer'))):
    return read_order(order_id, user_id=customer['user_id'])


def read_order(order_id, *, user_id=None):
    owner_filter, params = (' AND user_id=%s', (user_id,)) if user_id is not None else ('', ())
    with account_connection() as db:
        tracking = ', tracking_id' if getattr(db, 'dispatch_ready', False) is True else ''
        extra = ', currency, delivery_address_details' if kosovo_columns(db) else ''
        row = db.execute('SELECT ' + DETAIL_COLUMNS + tracking + extra +
                         ' FROM public.customer_orders WHERE order_id=%s' + owner_filter,
                         (order_id, *params)).fetchone()
    if row is None:
        raise HTTPException(404, 'Order not found.')
    return row


@staff_router.get('', response_model=Page[OrderSummary], dependencies=[Depends(order_list_request)])
def staff_orders(page: int = Query(1, ge=1, le=1000000), page_size: int = Query(12, ge=1, le=100),
                 status: OrderStatus | None = None,
                 sort: Literal['order_id', 'created_at', 'total', 'status'] = 'order_id',
                 direction: Literal['asc', 'desc'] = 'desc'):
    return order_history(page, page_size, status=status, sort=sort, direction=direction)


@staff_router.get('/{order_id}', response_model=OrderDetail, dependencies=[Depends(auth.same_origin)])
def staff_order(order_id: OrderID):
    return read_order(order_id)


@staff_router.patch('/{order_id}/status', response_model=OrderSummary, dependencies=[Depends(auth.same_origin)])
def update_status(order_id: OrderID, payload: StatusChange, tasks: BackgroundTasks, actor=Depends(auth.get_current_user)):
    with account_connection() as db:
        columns = SUMMARY_COLUMNS + order_currency_columns(db)
        row = db.execute('SELECT ' + columns +
                         ' FROM public.customer_orders WHERE order_id=%s FOR UPDATE', (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Order not found.')
        if (getattr(db, 'dispatch_ready', False) is True and db.execute(
                'SELECT dispatch_state IS NOT NULL AS managed FROM public.customer_orders WHERE order_id=%s',
                (order_id,)).fetchone()['managed']):
            raise HTTPException(409, 'This order is managed by a carrier.')
        if row['status'] == payload.status:
            return row
        if payload.status not in TRANSITIONS[row['status']]:
            raise HTTPException(409, 'Order status cannot transition to this value.')
        if payload.status in ('shipped','delivered'):
            raise HTTPException(409,'Update the assigned shipment to advance this order.')
        order_actor(db,actor,payload.reason)
        updated = db.execute('UPDATE public.customer_orders SET status=%s WHERE order_id=%s RETURNING ' +
                             columns, (payload.status, order_id)).fetchone()
        publish_order_event(db, order_id, payload.status)
        recipient = db.execute('SELECT email,to_jsonb(users)->\'notification_preferences\' AS notification_preferences FROM public.users WHERE user_id=%s', (row['user_id'],)).fetchone()
    if email_allowed(recipient, 'delivery' if payload.status in ('shipped','delivered') else 'order'):
        tasks.add_task(send_order_status, recipient['email'], order_id, payload.status)
        if payload.status == 'confirmed':
            tasks.add_task(send_confirmed_invoice, recipient['email'], order_id,
                           {'user_id': actor['user_id'], 'role': actor['role']})
    return updated


class HistoricalOrderItem(BaseModel):
    stock_code: str
    description: str | None
    quantity: int
    unit_price: Decimal


class RecoveredOrder(BaseModel):
    order_id: str
    created_at: datetime
    currency: Literal['GBP','EUR'] = 'GBP'
    payment_method: Literal['cash', 'card']
    total: Decimal
    status: Literal['recorded'] = 'recorded'
    items: list[HistoricalOrderItem]
    original_currency: Literal['GBP'] = 'GBP'
    exchange_rate: Decimal | None = None
    exchange_rate_date: date | None = None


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
def order_by_request(request_id: UUID, customer=CUSTOMER):
    # Recovery needs the same narrow order columns granted to the checkout role.
    # The general read-only API role intentionally has a smaller column allowlist.
    with account_connection(read_only=True) as db:
        row = db.execute('SELECT ' + ORDER_COLUMNS + order_currency_columns(db) + ', items FROM public.customer_orders'
                         ' WHERE user_id=%s AND request_id=%s', (customer['user_id'], request_id)).fetchone()
    if row is None:
        raise HTTPException(404, 'Order not found.')
    snapshots = row.get('items') or []
    rate_item = next((item for item in snapshots if item.get('exchange_rate')), {})
    return {**row, 'order_id': str(row['order_id']),
            'original_currency': rate_item.get('original_currency', 'GBP'),
            'exchange_rate': rate_item.get('exchange_rate'),
            'exchange_rate_date': rate_item.get('exchange_rate_date')}


def available_products(db, items, *, include_stock=False):
    stock = f', {STOCK_VALUE} AS stock_quantity' if include_stock else ''
    source = 'public.products'
    if neon_runtime.required():
        # Whole-row JSON requires SELECT on every underlying column. Project only
        # the columns the checkout role can read, including stock when available.
        optional = ('catalog_metadata','promotion_kind','promotion_value',
                    'promotion_starts_at','promotion_ends_at','inventory_discontinued')
        if include_stock:
            optional += ('stock_quantity',)
        readable = {row['attname'] for row in db.execute("""
            SELECT attname FROM pg_attribute WHERE attrelid='public.products'::regclass
            AND attname=ANY(%s) AND NOT attisdropped
            AND has_column_privilege(current_user,attrelid,attnum,'SELECT')
        """, (list(optional),)).fetchall()}
        fields = ', '.join(('product_id','stock_code','description','unit_price','is_active',
                            *(name for name in optional if name in readable)))
        source = f"(SELECT {fields} FROM public.products) AS products"
        if include_stock:
            stock = ', stock_quantity' if 'stock_quantity' in readable else ''
    return db.execute(f'''SELECT product_id, stock_code, description, ({EFFECTIVE_PRICE}) AS unit_price{stock}
        FROM {source} WHERE product_id=ANY(%s) AND is_active AND unit_price>0 AND stock_code NOT IN ('D', 'POST')
        AND NOT coalesce((to_jsonb(products)->>'inventory_discontinued')::boolean,false)''',
        ([item.product_id for item in items],)).fetchall()

@router.post('/quote', response_model=list[QuoteItem], dependencies=[Depends(auth.same_origin), CUSTOMER])
def order_quote(payload: QuoteRequest, db: DB, customer=CUSTOMER):
    quantities = {item.product_id: item.quantity for item in payload.items}
    prices = {
        row['product_id']: row['unit_price']
        for row in available_products(db, payload.items, include_stock=True)
        if row.get('stock_quantity') is None or row['stock_quantity'] >= quantities[row['product_id']]
    }
    return [dict(product_id=item.product_id, available=item.product_id in prices,
                 unit_price=prices.get(item.product_id)) for item in payload.items]


def find_order(db, user_id, request_id):
    return db.execute('''SELECT order_id, created_at, request_hash, payment_method, total, items, currency
        FROM public.customer_orders WHERE user_id=%s AND request_id=%s''',
        (user_id, request_id)).fetchone()


def save_order(db, user_id, payload):
    request_hash = sha256(payload.model_dump_json(exclude={'request_id'}, exclude_none=True).encode()).hexdigest()
    order = find_order(db, user_id, payload.request_id)
    new_items = None
    rate, rate_date = Decimal('1.00000000'), None
    if not order:
        address, phone = payload.address, payload.phone
        if payload.address_details is not None and payload.currency != 'EUR':
            raise HTTPException(422, 'Structured Kosovo address requires EUR checkout.')
        if payload.currency=='EUR':
            from .eur_checkout import quote, normalize_delivery
            address_details, address, phone = normalize_delivery(payload)
            if not payload.delivery:
                raise HTTPException(422,'Choose a courier before requesting EUR delivery pricing.')
            products, fee, rate, rate_date = quote(
                db,payload.items,municipality_name=address_details['municipality'],
                courier=payload.delivery.courier,lock=True)
            if payload.expected_delivery_fee != fee:
                raise HTTPException(409,'EUR delivery fee changed.')
            if payload.exchange_rate != rate or payload.exchange_rate_date != rate_date:
                raise HTTPException(409,'GBP/EUR reference rate changed. Review the latest total.')
        else:
            products = available_products(db, payload.items)
            fee = Decimal('0.00')
            rate, rate_date = Decimal('1.00000000'), None
        by_id = {product['product_id']: product for product in products}
        items = []
        total = fee
        factor = store_extras.discount_factor(payload.discount)
        for item in payload.items:
            product = by_id.get(item.product_id)
            if not product or product['unit_price'] != item.unit_price:
                raise HTTPException(409, 'Product availability or price changed.')
            original = product.get('original_unit_price', product['unit_price'])
            price = product['unit_price']
            if payload.discount:
                price = store_extras.discounted_price(price, factor)
                product = {**product, 'unit_price': price, 'discount': payload.discount.model_dump()}
            product = {**product, 'original_unit_price': original,
                       'original_currency': 'GBP', 'selected_currency': payload.currency,
                       'exchange_rate': rate, 'exchange_rate_date': rate_date}
            total += price * item.quantity
            items.append({key: str(value) if isinstance(value,(Decimal,date)) else value for key,value in product.items()}
                         | {'quantity':item.quantity})
        values = (user_id, payload.request_id, request_hash, address, payload.city,
                  payload.postal_code, payload.country, phone, payload.payment_method,
                  Jsonb(items), total)
        delivery = payload.delivery
        extra_columns = ', recipient_first_name, recipient_last_name, courier' if delivery else ''
        extra_values = ', %s, %s, %s' if delivery else ''
        if delivery:
            if (delivery.courier not in ('lumi', 'mali', 'ylli')
                    and getattr(db, 'dispatch_ready', False) is not True):
                raise HTTPException(409, 'Carrier selection is unavailable.')
            values += (delivery.first_name, delivery.last_name, delivery.courier)
        if payload.location:
            extra_columns += ', delivery_latitude, delivery_longitude'
            extra_values += ', %s, %s'
            values += (payload.location.latitude, payload.location.longitude)
        if payload.currency=='EUR':
            extra_columns += ', currency, delivery_address_details, delivery_fee'
            extra_values += ', %s, %s, %s'
            values += ('EUR',Jsonb(address_details),fee)
        order = db.execute(f'''INSERT INTO public.customer_orders
            (user_id, request_id, request_hash, address, city, postal_code, country, phone,
             payment_method, items, total{extra_columns})
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s{extra_values})
            ON CONFLICT (user_id, request_id) DO NOTHING
            RETURNING order_id, created_at, request_hash, payment_method, total''', values).fetchone()
        if order:
            new_items = items
        else:
            order = find_order(db, user_id, payload.request_id)
    if order and payload.currency == 'EUR':
        # The request hash was validated above; replay the exact rate already
        # captured in that request rather than refreshing FX during recovery.
        rate = payload.exchange_rate
        rate_date = payload.exchange_rate_date
    if order['request_hash'] != request_hash:
        raise HTTPException(409, 'Checkout reference was already used.')
    receipt = OrderReceipt(order_id=str(order['order_id']), customer_id=str(user_id),
                           payment_method=order['payment_method'], total=order['total'], currency=payload.currency,
                           courier=payload.delivery.courier if payload.delivery else None,
                           exchange_rate=rate if payload.currency=='EUR' else None,
                           exchange_rate_date=rate_date if payload.currency=='EUR' else None,
                           created_at=order['created_at'])
    return receipt, new_items


@router.post('', response_model=OrderReceipt, response_model_exclude_none=True, status_code=201,
             dependencies=[Depends(auth.same_origin)])
def place_order(payload: CheckoutRequest, tasks: BackgroundTasks, customer=CUSTOMER):
    if not neon_runtime.required():
        raise DatabaseAccessError('Checkout requires the protected Neon profile.')
    try:
        with account_connection() as db:
            db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                       (f"retail-order:{customer['user_id']}:{payload.request_id}",))
            receipt, new_items = save_order(db, customer['user_id'], payload)
            if new_items is not None:
                publish_order_event(db, int(receipt.order_id), 'placed')
                recipient=db.execute("SELECT to_jsonb(users)->'notification_preferences' AS notification_preferences FROM public.users WHERE user_id=%s",
                                     (customer['user_id'],)).fetchone()
    except CheckViolation as exc:
        if exc.diag.constraint_name == 'customer_orders_stock_available':
            raise HTTPException(409, 'Product availability or stock changed.') from exc
        raise
    if new_items is not None and email_allowed(recipient, 'order'):
        tasks.add_task(send_order_confirmation, {'email': customer['email']}, receipt, new_items)
    return receipt

class RecordReturn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    product_id: Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]
    quantity: Annotated[int, Field(strict=True, gt=0, le=2147483647)]
    restock: Annotated[bool, Field(strict=True)]


@staff_router.post('/{order_id}/returns', dependencies=[Depends(auth.same_origin)])
def record_return(order_id: OrderID, payload: RecordReturn, actor=Depends(auth.get_current_user)):
    from psycopg.errors import UndefinedFunction

    try:
        with account_connection() as db:
            recorded = db.execute("""SELECT public.record_order_return(%s,%s,%s,%s,%s,%s)
                                 AS received_at""",
                              (order_id,payload.request_id,payload.product_id,payload.quantity,
                               payload.restock,actor['user_id'])).fetchone()
            publish_order_event(db,order_id,'return_recorded',sequence=payload.request_id)
            return recorded
    except CheckViolation as exc:
        raise HTTPException(409, 'Return exceeds delivered units, or the request conflicts.') from exc
    except UndefinedFunction as exc:
        raise HTTPException(503, 'Return recording is unavailable in this database profile.') from exc
