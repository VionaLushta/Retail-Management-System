"""Checkout for authenticated customer accounts."""
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import auth, neon_runtime
from .account_database import account_connection
from .database import DatabaseAccessError
from .order_email import send_order_confirmation

router = APIRouter(prefix='/api/my/orders', tags=['orders'],
                   dependencies=[Depends(auth.same_origin)])
DeliveryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
RecipientName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Courier = Literal['lumi', 'mali', 'ylli']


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


@router.post('', response_model=OrderReceipt, response_model_exclude_none=True, status_code=201)
def place_order(payload: CheckoutRequest, tasks: BackgroundTasks, customer=Depends(auth.require_roles('customer'))):
    if not neon_runtime.required():
        raise DatabaseAccessError('Checkout requires the protected Neon profile.')
    with account_connection() as db:
        receipt, new_items = save_order(db, customer['user_id'], payload)
    if new_items is not None:
        tasks.add_task(send_order_confirmation, customer, receipt, payload, new_items)
    return receipt
