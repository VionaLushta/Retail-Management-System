"""Staff catalog, reporting and delivery collection. Reads use the existing role boundaries."""
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import CheckViolation, UniqueViolation, UndefinedFunction
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth
from .account_database import account_connection
from .database import get_connection
from .orders import OrderID

admin = auth.require_roles('super_admin')
router = APIRouter(prefix='/api/staff', dependencies=[Depends(admin), Depends(auth.same_origin)])
Price = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class CatalogChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: int | None = Field(default=None, ge=1, le=9223372036854775807)
    stock_code: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=500)
    price: Price
    active: bool = Field(strict=True)
    old_description: str | None = None
    old_price: Decimal | None = None
    old_active: bool | None = None

    @field_validator('stock_code', 'description')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('A product code and name are required.')
        return value


def call_store_function(statement, params):
    try:
        with account_connection() as db:
            return db.execute(statement, params).fetchone()['result']
    except UndefinedFunction as exc:
        raise HTTPException(503, 'Store operations require migration 010.') from exc
    except (UniqueViolation, CheckViolation) as exc:
        raise HTTPException(409, 'Check the product code and current values.') from exc


@router.post('/catalog')
def save_product(change: CatalogChange, user=Depends(admin)):
    result = call_store_function(
        'SELECT public.save_store_product(%s,%s,%s,%s,%s,%s,%s,%s,%s) AS result',
        (change.product_id, change.stock_code, change.description.strip(), change.price, change.active,
         change.old_description, change.old_price, change.old_active, user['user_id']))
    if not result:
        raise HTTPException(409, 'Product changed or was discontinued.')
    return {'product_id': result}


@router.post('/orders/{order_id}/collect')
def collect(order_id: OrderID, user=Depends(admin)):
    if not call_store_function('SELECT public.collect_store_payment(%s,%s) AS result',
                               (order_id, user['user_id'])):
        raise HTTPException(409, 'Payment is not pending for a delivered order.')
    return {'payment_status': 'completed'}


@router.get('/overview')
def overview(db=Depends(get_connection)):
    stock = db.execute("""SELECT count(*) FILTER (WHERE stock_quantity BETWEEN 1 AND 5) AS low,
        count(*) FILTER (WHERE stock_quantity=0) AS empty FROM public.products""").fetchone()
    with account_connection() as orders:
        counts = orders.execute("""SELECT count(*) FILTER (WHERE status='pending') AS pending,
            coalesce(max(order_id),0) AS newest_order,
            count(*) FILTER (WHERE status='delivered') AS delivered,
            coalesce(sum(total) FILTER (WHERE status='delivered'),0) AS sales
            FROM public.customer_orders""").fetchone()
        months = orders.execute("""SELECT to_char(m,'YYYY-MM') AS month,coalesce(sum(o.total),0) AS sales
            FROM generate_series(date_trunc('month',now()) - interval '5 months',
                date_trunc('month',now()),interval '1 month') m
            LEFT JOIN public.customer_orders o ON o.status='delivered'
                AND o.created_at>=m AND o.created_at<m+interval '1 month'
            GROUP BY m ORDER BY m""").fetchall()
    return {**stock, **counts, 'months': months}


@router.get('/overview/{extension}')
def sales_file(extension: Literal['xlsx', 'pdf'], db=Depends(get_connection)):
    from .sales_export import export_sales
    return export_sales(overview(db), extension)
