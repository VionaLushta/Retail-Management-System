"""Private customer favorites, notification settings and shipment tracking."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator

from . import auth
from .account_database import account_connection
from .routes import CATALOG_PRODUCT_COLUMNS, DB, ID

router = APIRouter(prefix='/api', tags=['customer experience'], dependencies=[Depends(auth.check_same_origin)])
customer = Depends(auth.require_roles('customer'))
courier = Depends(auth.require_roles('courier'))
dispatch = Depends(auth.require_roles('super_admin','logistics_manager'))
mutations = [Depends(auth.same_origin)]


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order: StrictBool = True
    delivery: StrictBool = True
    message: StrictBool = True
    promotion: StrictBool = False
    email: StrictBool = True
    in_app: StrictBool = True


@router.get('/auth/notification-preferences')
def preferences(user=Depends(auth.get_current_user)):
    with account_connection() as db:
        prefs = db.execute('SELECT notification_preferences FROM public.users WHERE user_id=%s',
                           (user['user_id'],)).fetchone()['notification_preferences']
    return Preferences.model_validate(prefs)


@router.put('/auth/notification-preferences', dependencies=mutations)
def save_preferences(payload: Preferences,user=Depends(auth.get_current_user)):
    with account_connection() as db:
        db.execute('UPDATE public.users SET notification_preferences=%s WHERE user_id=%s AND is_active',
                   (Jsonb(payload.model_dump()),user['user_id']))
    return payload


@router.get('/my/wishlist')
def wishlist(db: DB, before: Annotated[int | None,Query(gt=0,le=9223372036854775807)]=None, user=customer):
    with account_connection() as writer:
        saved = writer.execute("""SELECT product_id,saved_price FROM public.customer_wishlist
           WHERE user_id=%s AND (%s::bigint IS NULL OR product_id<%s)
           ORDER BY product_id DESC LIMIT 51""",(user['user_id'],before,before)).fetchall()
    items = saved[:50]
    products = db.execute('SELECT '+CATALOG_PRODUCT_COLUMNS+
        ' FROM public.products WHERE product_id=ANY(%s)',([row['product_id'] for row in items],)).fetchall()
    by_id={row['product_id']:row for row in products}
    return {'items':[dict(by_id[row['product_id']],saved_price=row['saved_price'])
                     for row in items if row['product_id'] in by_id],
            'next':str(items[-1]['product_id']) if len(saved)>50 else None}


@router.get('/my/wishlist/ids')
def favorites(user=customer):
    with account_connection() as db:
        rows=db.execute('SELECT product_id FROM public.customer_wishlist WHERE user_id=%s',
                        (user['user_id'],)).fetchall()
    return [str(row['product_id']) for row in rows]


@router.put('/my/wishlist/{product_id}',status_code=204,dependencies=mutations)
def add_favorite(product_id: ID,db: DB,user=customer):
    product=db.execute('SELECT '+CATALOG_PRODUCT_COLUMNS+
       ' FROM public.products WHERE product_id=%s AND is_active AND stock_code NOT IN (%s,%s)',
       (product_id,'D','POST')).fetchone()
    if product is None:
        raise HTTPException(404,'Product not found.')
    with account_connection() as writer:
        writer.execute("""INSERT INTO public.customer_wishlist(user_id,product_id,saved_price)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",(user['user_id'],product_id,product['current_price']))
    return Response(status_code=204)


@router.delete('/my/wishlist/{product_id}',status_code=204,dependencies=mutations)
def remove_favorite(product_id: ID,user=customer):
    with account_connection() as db:
        db.execute('DELETE FROM public.customer_wishlist WHERE user_id=%s AND product_id=%s',
                   (user['user_id'],product_id))
    return Response(status_code=204)


class Location(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    latitude: Annotated[float,Field(ge=-90,le=90)]
    longitude: Annotated[float,Field(ge=-180,le=180)]
    consent: Literal[True]

    @field_validator('consent', mode='before')
    @classmethod
    def require_explicit_consent(cls, value):
        if value is not True:
            raise ValueError('Location sharing requires explicit consent.')
        return value


class Estimate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    estimated_delivery_at: AwareDatetime | None


ACTIVE = ('in_transit','out_for_delivery')
TRACKING_READERS = ('customer','super_admin','logistics_manager','courier')


@router.get('/orders/{order_id}/tracking')
def tracking(order_id: ID,user=Depends(auth.require_roles(*TRACKING_READERS))):
    with account_connection() as db:
        row=db.execute("""SELECT o.status,o.created_at,o.tracking_stages,
            s.status AS shipment_status,s.tracking_code,s.estimated_delivery_at,
            (SELECT coalesce(jsonb_object_agg(e.value->>'status',e.value->'at' ORDER BY e.ordinality),'{}'::jsonb)
             FROM jsonb_array_elements(s.history) WITH ORDINALITY AS e
             WHERE e.value->>'status' IS NOT NULL AND e.value->>'at' IS NOT NULL) AS shipment_stages,
            CASE WHEN s.status=ANY(%s) AND o.status='shipped' AND a.is_active AND a.role='courier'
                      AND s.shared_at>now()-interval '2 minutes' THEN s.shared_location END AS location
            FROM public.customer_orders o LEFT JOIN public.logistics_shipments s USING(order_id)
            LEFT JOIN public.users a ON a.user_id=s.assigned_user_id
            WHERE o.order_id=%s AND (%s<>'customer' OR o.user_id=%s)
              AND (%s<>'courier' OR (s.assigned_user_id=%s AND EXISTS (
                SELECT 1 FROM public.logistics_courier_staff cs JOIN public.users cu USING(user_id)
                WHERE cs.user_id=s.assigned_user_id AND cs.courier_id=s.courier_id
                  AND cu.role='courier' AND cu.is_active)))""",
            (list(ACTIVE),order_id,user['role'],user['user_id'],user['role'],user['user_id'])).fetchone()
    if row is None:
        raise HTTPException(404,'Order not found.')
    if row['status'] in ('cancelled','delivered') or row['shipment_status'] in ('failed','returned'):
        row['estimated_delivery_at']=None
    return row


@router.put('/courier/deliveries/{order_id}/location',status_code=204,dependencies=mutations)
def share_location(order_id: ID,payload: Location,user=courier):
    with account_connection() as db:
        active=db.execute("SELECT status FROM public.customer_orders WHERE order_id=%s FOR UPDATE",(order_id,)).fetchone()
        if not active or active['status']!='shipped':
            raise HTTPException(404,'Active delivery not found.')
        row=db.execute("""UPDATE public.logistics_shipments SET shared_location=%s,shared_at=now()
            WHERE order_id=%s AND assigned_user_id=%s AND status=ANY(%s) AND EXISTS (
              SELECT 1 FROM public.logistics_courier_staff cs JOIN public.users cu USING(user_id)
              WHERE cs.user_id=logistics_shipments.assigned_user_id AND cs.courier_id=logistics_shipments.courier_id
                AND cu.role='courier' AND cu.is_active) RETURNING order_id""",
            (Jsonb({'latitude':round(payload.latitude,3),'longitude':round(payload.longitude,3)}),
             order_id,user['user_id'],list(ACTIVE))).fetchone()
        if row is None:
            raise HTTPException(404,'Active delivery not found.')
    return Response(status_code=204)


@router.delete('/courier/deliveries/{order_id}/location',status_code=204,dependencies=mutations)
def stop_sharing(order_id: ID,user=courier):
    with account_connection() as db:
        db.execute("""UPDATE public.logistics_shipments SET shared_location=NULL,shared_at=NULL
            WHERE order_id=%s AND assigned_user_id=%s""",(order_id,user['user_id']))
    return Response(status_code=204)


@router.put('/logistics/shipments/{order_id}/estimate',status_code=204,dependencies=mutations)
def save_estimate(order_id: ID,payload: Estimate,user=dispatch):
    with account_connection() as db:
        row=db.execute("""UPDATE public.logistics_shipments SET estimated_delivery_at=%s
           WHERE order_id=%s AND status NOT IN ('delivered','returned') RETURNING order_id""",
           (payload.estimated_delivery_at,order_id)).fetchone()
        if row is None:
            raise HTTPException(404,'Active delivery not found.')
    return Response(status_code=204)
