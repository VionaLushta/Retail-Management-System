"""Supplemental data for the single-machine storefront."""
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import sqlite3
import os
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from . import auth
from .account_database import account_connection

FILE = Path(__file__).resolve().parents[1] / 'local-artifacts' / 'store.sqlite3'


def local_enabled():
    return os.getenv('APP_ENV', 'development') in ('development','local','test')


def require_local():
    if not local_enabled():
        raise HTTPException(404, 'Local store tools are disabled.')


router = APIRouter(prefix='/api', dependencies=[Depends(require_local)])
admin = auth.require_roles('super_admin')
customer = auth.require_roles('customer')
Code = Annotated[str, Field(pattern=r'^[A-Z0-9]{3,20}$')]
Product = Annotated[int, Field(gt=0, le=9223372036854775807)]


@contextmanager
def local():
    FILE.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(FILE)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS ratings (
                    product INTEGER, buyer INTEGER, stars INTEGER CHECK(stars BETWEEN 1 AND 5),
                    PRIMARY KEY(product,buyer));
                CREATE TABLE IF NOT EXISTS coupons (
                    code TEXT PRIMARY KEY, percent INTEGER CHECK(percent BETWEEN 1 AND 90),
                    active INTEGER);
                CREATE TABLE IF NOT EXISTS activity (
                    actor INTEGER, action TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
            """)
            yield db
    finally:
        db.close()


def record(actor, action):
    with local() as db:
        db.execute('INSERT INTO activity(actor,action) VALUES (?,?)', (actor, action))


class Rating(BaseModel):
    stars: int = Field(strict=True, ge=1, le=5)


@router.get('/public/ratings/{product}')
def ratings(product: Product):
    with local() as db:
        return dict(db.execute('SELECT count(*) AS votes, round(avg(stars),1) AS score '
                               'FROM ratings WHERE product=?', (product,)).fetchone())


@router.post('/my/ratings/{product}', dependencies=[Depends(auth.same_origin)])
def rate(product: Product, body: Rating, buyer=Depends(customer)):
    with account_connection() as db:
        eligible = db.execute("""SELECT 1 FROM public.customer_orders
            WHERE user_id=%s AND status='delivered' AND items @> %s LIMIT 1""",
            (buyer['user_id'], Jsonb([{'product_id': product}]))).fetchone()
    if not eligible:
        raise HTTPException(403, 'Only customers who received this product can rate it.')
    with local() as db:
        db.execute('INSERT OR REPLACE INTO ratings VALUES (?,?,?)',
                   (product, buyer['user_id'], body.stars))
    return ratings(product)


class Discount(BaseModel):
    code: Code
    percent: int = Field(strict=True, ge=1, le=90)


class Coupon(Discount):
    active: bool = Field(strict=True)


@router.get('/staff/extras', dependencies=[Depends(admin)])
def extras():
    with local() as db:
        return {
            'coupons': [dict(row) for row in db.execute('SELECT * FROM coupons ORDER BY code')],
            'activity': [dict(row) for row in db.execute(
                'SELECT * FROM activity ORDER BY rowid DESC LIMIT 30')],
        }


@router.post('/staff/coupons', dependencies=[Depends(admin), Depends(auth.same_origin)])
def save_coupon(body: Coupon):
    with local() as db:
        db.execute('INSERT OR REPLACE INTO coupons VALUES (?,?,?)',
                   (body.code, body.percent, body.active))
    return body


@router.get('/my/coupons/{code}', dependencies=[Depends(customer)])
def quote(code: Code):
    with local() as db:
        row = db.execute('SELECT code, percent FROM coupons WHERE code=? AND active=1', (code,)).fetchone()
    if not row:
        raise HTTPException(422, 'Coupon unavailable.')
    return Discount(**dict(row))


@router.get('/my/best-coupon', dependencies=[Depends(customer)])
def best_coupon():
    """Return the strongest active storefront coupon, if one is configured."""
    with local() as db:
        row = db.execute('SELECT code, percent FROM coupons WHERE active=1 '
                         'ORDER BY percent DESC, code ASC LIMIT 1').fetchone()
    return {'coupon': Discount(**dict(row)).model_dump() if row else None}


def discount_factor(discount):
    if not discount:
        return Decimal(1)
    require_local()
    current = quote(discount.code)
    if current.percent != discount.percent:
        raise HTTPException(422, 'Discount changed. Apply the coupon again.')
    return Decimal(100 - current.percent) / 100


def discounted_price(price, factor):
    return max(Decimal('0.01'), (price * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


@router.get('/staff/delivered-sales/{currency}/{extension}', dependencies=[Depends(admin)])
def sales_report(currency: Literal['GBP', 'EUR'], extension: Literal['pdf','xlsx']):
    from .sales_export import export_sales
    from .orders import kosovo_columns
    with account_connection() as db:
        if kosovo_columns(db):
            clause = "coalesce(currency,'GBP')=%s"
        else:
            clause = "%s='GBP'"
        rows = db.execute(f'''WITH delivered AS (
                SELECT created_at, total FROM public.customer_orders
                WHERE status='delivered' AND {clause}
            )
            SELECT to_char(m,'YYYY-MM') AS month, coalesce(sum(d.total),0) AS sales,
                   (SELECT coalesce(sum(total),0) FROM delivered) AS lifetime
            FROM generate_series(date_trunc('month',now()) - interval '5 months',
                date_trunc('month',now()),interval '1 month') m
            LEFT JOIN delivered d ON d.created_at>=m AND d.created_at<m+interval '1 month'
            GROUP BY m ORDER BY m''', (currency,)).fetchall()
    return export_sales({'months': rows, 'sales': rows[0]['lifetime']}, extension, currency)


@router.get('/my/carrier-options', dependencies=[Depends(customer)])
def carrier_options():
    with account_connection() as db:
        return {'enabled': getattr(db, 'dispatch_ready', False) is True}
