"""Customer-owned address book, profile preferences and wishlist."""
from contextlib import contextmanager
import re
from datetime import date, datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from . import auth
from .account_database import account_connection
from .account_schemas import ProfileRequest
from .accounts import rate_limit
from .order_email import COURIER_NAMES
from .orders import DeliveryLocation, DeliveryText, OrderID, OrderStatus, RecipientName, kosovo_columns, my_order
from .schemas import AuthUser, Product
from .kosovo import KosovoAddressDetails, KosovoPhone, PostalCode

router = APIRouter(prefix='/api/my/account', tags=['customer account'],
                   dependencies=[Depends(auth.same_origin), Depends(auth.require_roles('customer'))])
public_reviews = APIRouter(prefix='/api/public/products', tags=['product reviews'])
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^\+?[0-9][0-9 .()-]{5,29}$')]


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    phone: Phone | None = None
    birth_date: date | None = None
    language: Literal['en', 'sq'] = 'en'
    remember_views: bool = False

    @field_validator('birth_date')
    @classmethod
    def valid_date(cls, value):
        if value and not date(1900, 1, 1) <= value <= date.today():
            raise ValueError('Enter a valid date of birth.')
        return value


class Address(BaseModel):
    model_config = ConfigDict(extra='forbid')
    label: Literal['Home', 'Work', 'Other']
    first_name: RecipientName
    last_name: RecipientName
    phone: Phone
    address: DeliveryText
    city: DeliveryText
    postal_code: DeliveryText
    country: DeliveryText
    apartment: str = Field(default='', max_length=100)
    instructions: str = Field(default='', max_length=300)
    location: DeliveryLocation | None = None
    default_shipping: bool = False
    default_billing: bool = False
    address_details: KosovoAddressDetails | None = None

    @model_validator(mode='after')
    def valid_shipping_line(self):
        if len(', '.join(filter(None, (self.address, self.apartment)))) > 200:
            raise ValueError('Street and apartment must fit in 200 characters.')
        return self


class SavedAddress(Address):
    id: UUID


class KosovoSavedAddress(Address):
    country: Literal['Kosovo'] = 'Kosovo'
    phone: KosovoPhone
    postal_code: PostalCode
    address_details: KosovoAddressDetails


class AccountPreferences(BaseModel):
    enabled: bool
    profile: Preferences = Field(default_factory=Preferences)
    addresses: list[SavedAddress] = Field(default_factory=list)


class ProfileUpdate(Preferences, ProfileRequest):
    pass


class WishProduct(Product):
    in_stock: bool
    viewed_at: datetime | None = None


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    rating: int = Field(ge=1, le=5, strict=True)
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ''
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class PurchaseReview(ReviewInput):
    order_id: str
    product_id: int
    product_name: str
    created_at: datetime


class PublicReview(ReviewInput):
    created_at: datetime


class ProductReviews(BaseModel):
    average: float | None
    count: int
    distribution: dict[int, int]
    items: list[PublicReview]


@public_reviews.get('/{product_id}/reviews', response_model=ProductReviews)
def product_reviews(product_id: Annotated[int, Path(ge=1, le=9223372036854775807)],
                    sort: Literal['recent', 'highest', 'lowest'] = 'recent',
                    page: int = Query(1, ge=1, le=10000)):
    ordering = {'recent': 'created_at DESC', 'highest': 'rating DESC, created_at DESC',
                'lowest': 'rating ASC, created_at DESC'}[sort]
    with account_connection() as db:
        installed = db.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='public.users'::regclass
                AND attname='storefront_preferences' AND NOT attisdropped) AS present
            """).fetchone()['present']
        if not installed:
            return dict(average=None, count=0, distribution={}, items=[])
        source = """
            FROM public.users u CROSS JOIN LATERAL
                jsonb_to_recordset(u.storefront_preferences->'reviews')
                    AS r(product_id bigint, rating int, title text, text text, created_at timestamptz)
            WHERE u.is_active AND u.role='customer' AND r.product_id=%s
            """
        counts = db.execute('SELECT rating,count(*) AS count ' + source + ' GROUP BY rating', (product_id,)).fetchall()
        rows = db.execute("SELECT rating,coalesce(title,'') AS title,text,created_at " + source +
                          ' ORDER BY ' + ordering + ', u.user_id LIMIT 12 OFFSET %s',
                          (product_id, (page-1)*12)).fetchall()
    distribution = {row['rating']: row['count'] for row in counts}
    count = sum(distribution.values())
    average = sum(rating * amount for rating, amount in distribution.items()) / count if count else None
    return dict(average=average, count=count, distribution=distribution, items=rows)


class AccountNotification(BaseModel):
    id: str
    order_id: str
    status: OrderStatus
    occurred_at: datetime
    read: bool


class NotificationCenter(BaseModel):
    enabled: bool
    unread: int = 0
    items: list[AccountNotification] = Field(default_factory=list)


class AssistantQuestion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


@router.post('/assistant')
def shopping_assistant(payload: AssistantQuestion, request: Request, customer=Depends(auth.get_current_user)):
    rate_limit(request, 'shopping_assistant', str(customer['user_id']))
    question = payload.message.lower()
    match = re.search(r'(?:#\s*|\border\s+(?:number\s+)?)([0-9]+)', question)
    if match:
        number = match[1]
        if len(number) > 19 or not 0 < int(number) <= 9223372036854775807:
            return {'reply': 'Please enter a valid order number.', 'orders': []}
        try:
            order = my_order(int(number), customer)
        except HTTPException as failure:
            if failure.status_code != 404:
                raise
            return {'reply': 'I could not find that order in your account.', 'orders': []}
        status = order['status']
        items = ', '.join(f"{item['quantity']} × {item['description'] or item['stock_code']}"
                          for item in order['items'][:5])
        if len(order['items']) > 5:
            items += ', and more'
        method = 'Cash on delivery' if order['payment_method'] == 'cash' else 'Card on delivery'
        courier = COURIER_NAMES.get(order['courier'], 'No courier recorded')
        payment = ('Payment not recorded' if status == 'delivered' else
                   'Order cancelled' if status == 'cancelled' else 'Due on delivery')
        currency = order.get('currency', 'GBP')
        reply = (f"Order #{order['order_id']} is {status}. Items: {items}. Total: {currency} {order['total']:.2f}. "
                 f"Courier: {courier}. {method}: {payment}.")
        if shipment := order.get('shipment'):
            delivery_status = shipment['status'].replace('_', ' ')
            reply = (f"Order #{order['order_id']} is {status}. Items: {items}. Total: {currency} {order['total']:.2f}. "
                     f"Courier: {shipment['courier']}. Shipment: {delivery_status}. "
                     f"Tracking code: {shipment['tracking_code']}. {method}.")
            if order['payment_method'] == 'cash':
                reply += f" Cash collection: {shipment['collection_status']}."
        events = order.get('status_history', [])
        if events:
            reply += ' Recorded updates: ' + ', '.join(event['status'] for event in events) + '.'
        if 'cancel' in question:
            reply += (' You can cancel this pending order from its order page.' if status == 'pending'
                      else ' This order is past the customer cancellation window.')
        if any(word in question for word in ('arriv', 'track', 'where', 'deliver')):
            reply += ' Open the order for your delivery details. A carrier arrival date is currently unavailable.'
        return {'reply': reply, 'orders': [str(order['order_id'])]}
    with account_connection() as db:
        if 'spent' in question:
            currency_column = 'currency' if kosovo_columns(db) else "'GBP'::text"
            totals = db.execute(f"""
                SELECT {currency_column} AS currency, sum(total) AS total FROM public.customer_orders
                WHERE user_id=%s AND status<>'cancelled' GROUP BY 1 ORDER BY 1
                """, (customer['user_id'],)).fetchall()
            amount = ', '.join(f"{row['currency']} {row['total']:.2f}" for row in totals)
            return {'reply': f"Your non-cancelled order value is {amount}." if totals else
                    'You have no non-cancelled orders.', 'orders': []}
        recent = db.execute("""
            SELECT order_id,status FROM public.customer_orders WHERE user_id=%s
            ORDER BY created_at DESC,order_id DESC LIMIT 3
            """, (customer['user_id'],)).fetchall()
    if not recent:
        return {'reply': 'There are no orders in your account yet.', 'orders': []}
    summary = ', '.join(f"#{row['order_id']} ({row['status']})" for row in recent)
    return {'reply': f'Your recent orders are {summary}. Which order would you like to check?',
            'orders': [str(row['order_id']) for row in recent]}


@contextmanager
def customer_data(user_id, *, writable=False):
    with account_connection() as db:
        installed = db.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='public.users'::regclass
                AND attname='storefront_preferences' AND NOT attisdropped) AS present
            """).fetchone()['present']
        if not installed:
            if writable:
                raise HTTPException(503, 'Account preferences are unavailable.')
            yield db, None
            return
        lock = ' FOR UPDATE' if writable else ''
        account = db.execute('SELECT storefront_preferences FROM public.users '
                             "WHERE user_id=%s AND is_active AND role='customer'" + lock, (user_id,)).fetchone()
        if account is None:
            raise HTTPException(404, 'Account unavailable.')
        data = account['storefront_preferences']
        yield db, data
        if writable:
            db.execute('UPDATE public.users SET storefront_preferences=%s WHERE user_id=%s',
                       (Jsonb(data), user_id))


@router.get('', response_model=AccountPreferences)
def preferences(customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id']) as (_, data):
        return dict(enabled=data is not None, profile=(data or {}).get('profile', {}),
                    addresses=(data or {}).get('addresses', []))


@router.put('/preferences', response_model=AuthUser)
def update_preferences(payload: ProfileUpdate, customer=Depends(auth.get_current_user)):
    user_id = customer['user_id']
    with customer_data(user_id, writable=True) as (db, data):
        data['profile'] = payload.model_dump(mode='json', exclude={'first_name', 'last_name'})
        if not payload.remember_views:
            data.pop('recent', None)
        updated = db.execute("""
            UPDATE public.users SET first_name=%s,last_name=%s WHERE user_id=%s
            RETURNING user_id,first_name,last_name,email,role,is_active
            """, (payload.first_name, payload.last_name, user_id)).fetchone()
    return updated


def save_address(address_id, payload, user_id, *, create=False):
    with customer_data(user_id, writable=True) as (_, data):
        addresses = data.setdefault('addresses', [])
        if create and len(addresses) >= 20:
            raise HTTPException(409, 'Address limit reached.')
        if not create and not any(row['id'] == address_id for row in addresses):
            raise HTTPException(404, 'Address not found.')
        shipping = payload.default_shipping
        billing = payload.default_billing
        saved = dict(payload.model_dump(mode='json'), id=address_id)
        other_addresses = [address for address in addresses if address['id'] != address_id]
        for address in other_addresses:
            if shipping:
                address['default_shipping'] = False
            if billing:
                address['default_billing'] = False
        data['addresses'] = other_addresses + [saved]
    return saved


@router.post('/addresses', response_model=SavedAddress, status_code=201)
def create_address(payload: KosovoSavedAddress, customer=Depends(auth.get_current_user)):
    return save_address(str(uuid4()), payload, customer['user_id'], create=True)


@router.put('/addresses/{address_id}', response_model=SavedAddress)
def edit_address(address_id: UUID, payload: KosovoSavedAddress, customer=Depends(auth.get_current_user)):
    return save_address(str(address_id), payload, customer['user_id'])


@router.delete('/addresses/{address_id}', status_code=204)
def delete_address(address_id: UUID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        addresses = data.get('addresses', [])
        remaining = [row for row in addresses if row['id'] != str(address_id)]
        if len(remaining) == len(addresses):
            raise HTTPException(404, 'Address not found.')
        data['addresses'] = remaining


@router.get('/wishlist', response_model=list[WishProduct])
def get_wishlist(customer=Depends(auth.get_current_user)):
    return saved_products(customer['user_id'], 'wishlist')


def saved_products(user_id, key):
    with customer_data(user_id) as (db, data):
        saved = (data or {}).get(key, [])
        viewed = {item['id']: item.get('viewed_at') for item in saved if isinstance(item, dict)}
        ids = [item['id'] if isinstance(item, dict) else item for item in saved]
        if not ids:
            return []
        has_stock = db.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='public.products'::regclass
                AND attname='stock_quantity' AND NOT attisdropped) AS present
            """).fetchone()['present']
        stock_check = ' AND stock_quantity > 0' if has_stock else ''
        rows = db.execute('SELECT product_id,stock_code,description,unit_price AS current_price,is_active, '
                          '(is_active AND unit_price > 0' + stock_check + ') AS in_stock '
                          'FROM public.products WHERE product_id=ANY(%s)', (ids,)).fetchall()
        by_id = {row['product_id']: row for row in rows}
        return [dict(by_id[product_id], viewed_at=viewed.get(product_id))
                for product_id in ids if product_id in by_id]


ProductID = Annotated[int, Path(ge=1, le=9223372036854775807)]


@router.put('/wishlist/{product_id}', status_code=204)
def add_wishlist_product(product_id: ProductID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (db, data):
        wishlist = data.setdefault('wishlist', [])
        if product_id in wishlist:
            return
        if len(wishlist) >= 100:
            raise HTTPException(409, 'Wishlist limit reached.')
        if not db.execute('SELECT 1 FROM public.products WHERE product_id=%s AND is_active',
                          (product_id,)).fetchone():
            raise HTTPException(404, 'Product not available.')
        wishlist.insert(0, product_id)


@router.delete('/wishlist/{product_id}', status_code=204)
def remove_wishlist_product(product_id: ProductID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        data['wishlist'] = [value for value in data.get('wishlist', []) if value != product_id]


@router.get('/recent', response_model=list[WishProduct])
def recent_products(customer=Depends(auth.get_current_user)):
    return saved_products(customer['user_id'], 'recent')


@router.put('/recent/{product_id}', status_code=204)
def record_product_view(product_id: ProductID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (db, data):
        if data.get('profile', {}).get('remember_views') and db.execute(
                'SELECT 1 FROM public.products WHERE product_id=%s AND is_active', (product_id,)).fetchone():
            previous = [value for value in data.get('recent', [])
                        if (value['id'] if isinstance(value, dict) else value) != product_id]
            data['recent'] = [dict(id=product_id, viewed_at=datetime.now(timezone.utc).isoformat()), *previous][:12]


@router.delete('/recent/{product_id}', status_code=204)
def remove_recent_product(product_id: ProductID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        data['recent'] = [value for value in data.get('recent', [])
                          if (value['id'] if isinstance(value, dict) else value) != product_id]


@router.delete('/recent', status_code=204)
def clear_recent_products(customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        data.pop('recent', None)


@router.get('/reviews', response_model=list[PurchaseReview])
def purchase_reviews(customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id']) as (_, data):
        return (data or {}).get('reviews', [])


@router.post('/reviews/{order_id}/{product_id}', response_model=PurchaseReview, status_code=201)
def submit_review(order_id: OrderID, product_id: ProductID, payload: ReviewInput,
                  customer=Depends(auth.get_current_user)):
    user_id = customer['user_id']
    with customer_data(user_id, writable=True) as (db, data):
        row = db.execute("""
            SELECT coalesce(item->>'description', item->>'stock_code') AS name
            FROM public.customer_orders o CROSS JOIN LATERAL jsonb_array_elements(o.items) AS line(item)
            WHERE o.order_id=%s AND o.user_id=%s AND o.status='delivered' AND item->>'product_id'=%s
            """, (order_id, user_id, str(product_id))).fetchone()
        if row is None:
            raise HTTPException(404, 'Eligible purchase not found.')
        reviews = data.setdefault('reviews', [])
        if any(review['order_id'] == str(order_id) and review['product_id'] == product_id for review in reviews):
            raise HTTPException(409, 'This purchase has already been reviewed.')
        if len(reviews) >= 30:
            raise HTTPException(409, 'Review limit reached.')
        saved = dict(payload.model_dump(mode='json'), order_id=str(order_id), product_id=product_id,
                     product_name=row['name'], created_at=datetime.now(timezone.utc).isoformat())
        reviews.insert(0, saved)
    return saved


@router.put('/reviews/{order_id}/{product_id}', response_model=PurchaseReview)
def edit_review(order_id: OrderID, product_id: ProductID, payload: ReviewInput,
                customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        for review in data.get('reviews', []):
            if review['order_id'] == str(order_id) and review['product_id'] == product_id:
                review.update(payload.model_dump(mode='json'))
                return review
        raise HTTPException(404, 'Review not found.')


@router.delete('/reviews/{order_id}/{product_id}', status_code=204)
def delete_review(order_id: OrderID, product_id: ProductID, customer=Depends(auth.get_current_user)):
    with customer_data(customer['user_id'], writable=True) as (_, data):
        reviews = data.get('reviews', [])
        remaining = [review for review in reviews
                     if review['order_id'] != str(order_id) or review['product_id'] != product_id]
        if len(remaining) == len(reviews):
            raise HTTPException(404, 'Review not found.')
        data['reviews'] = remaining


def has_order_events(db):
    return db.execute("SELECT to_regclass('public.order_status_events') IS NOT NULL AS present").fetchone()['present']


@router.get('/notifications', response_model=NotificationCenter)
def notifications(customer=Depends(auth.get_current_user)):
    user_id = customer['user_id']
    with customer_data(user_id) as (db, data):
        if data is None or not has_order_events(db):
            return dict(enabled=False)
        through = data.get('notifications_read_through', 0)
        read_ids = data.get('notifications_read', [])
        unread = db.execute("""
            SELECT count(*) AS total FROM public.order_status_events e
            JOIN public.customer_orders o ON o.order_id=e.order_id
            WHERE o.user_id=%s AND e.event_id>%s AND NOT (e.event_id=ANY(%s::bigint[]))
            """, (user_id, through, read_ids)).fetchone()['total']
        rows = db.execute("""
            SELECT e.event_id, e.order_id, e.status, e.occurred_at FROM public.order_status_events e
            JOIN public.customer_orders o ON o.order_id=e.order_id
            WHERE o.user_id=%s ORDER BY e.event_id DESC LIMIT 50
            """, (user_id,)).fetchall()
        known = set(read_ids)
        items = [dict(id=str(row['event_id']), order_id=str(row['order_id']), status=row['status'],
                      occurred_at=row['occurred_at'], read=row['event_id'] <= through or row['event_id'] in known)
                 for row in rows]
        return dict(enabled=True, unread=unread, items=items)


@router.put('/notifications/read', status_code=204)
def mark_all_notifications(customer=Depends(auth.get_current_user)):
    user_id = customer['user_id']
    with customer_data(user_id, writable=True) as (db, data):
        if not has_order_events(db):
            raise HTTPException(503, 'Notifications are unavailable.')
        latest = db.execute("""
            SELECT coalesce(max(e.event_id),0) AS latest FROM public.order_status_events e
            JOIN public.customer_orders o ON o.order_id=e.order_id WHERE o.user_id=%s
            """, (user_id,)).fetchone()['latest']
        data['notifications_read_through'] = latest
        data.pop('notifications_read', None)


@router.put('/notifications/{event_id}/read', status_code=204)
def mark_notification(event_id: OrderID, customer=Depends(auth.get_current_user)):
    user_id = customer['user_id']
    with customer_data(user_id, writable=True) as (db, data):
        if not has_order_events(db):
            raise HTTPException(503, 'Notifications are unavailable.')
        if not db.execute("""
            SELECT 1 FROM public.order_status_events e JOIN public.customer_orders o ON o.order_id=e.order_id
            WHERE o.user_id=%s AND e.event_id=%s
            """, (user_id, event_id)).fetchone():
            raise HTTPException(404, 'Notification not found.')
        read_ids = data.setdefault('notifications_read', [])
        if event_id > data.get('notifications_read_through', 0) and event_id not in read_ids:
            if len(read_ids) >= 500:
                raise HTTPException(409, 'Mark all notifications read to clear the read list.')
            read_ids.append(event_id)
