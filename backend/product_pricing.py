"""Revision-checked pricing edits and append-only history."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator

from . import auth
from .account_database import account_connection
from .pricing import audit_context
from .schemas import ProductInput, ProductRevision

router = APIRouter(prefix='/api/products', tags=['product pricing'],
                   dependencies=[Depends(auth.same_origin)])
admin = Depends(auth.require_roles('super_admin'))
ProductID = Annotated[int, Field(gt=0, le=9223372036854775807)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2, allow_inf_nan=False)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
FIELDS = ('stock_code', 'description', 'catalog_metadata', 'is_active', 'unit_price', 'promotion_kind', 'promotion_value', 'promotion_starts_at', 'promotion_ends_at')
PROJECTION = ', '.join(FIELDS) + ', catalog_revision::text AS catalog_revision'


class Promotion(BaseModel):
    kind: Literal['percent', 'fixed', 'price']
    value: Amount
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    @model_validator(mode='after')
    def validate_window(self):
        if self.starts_at and self.ends_at and self.starts_at >= self.ends_at:
            raise ValueError('Promotion end must follow its start.')
        return self


CatalogLabel = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]


class CatalogMetadata(BaseModel):
    name: CatalogLabel = ''
    category: CatalogLabel = ''
    subcategory: CatalogLabel = ''
    featured: bool = False
    promotion_enabled: bool = True
    low_stock_threshold: int = Field(default=5, ge=0, le=1000000)
    visibility: Literal['active','inactive','draft','archived'] = 'inactive'
    scheduled_price: Amount | None = None
    price_starts_at: AwareDatetime | None = None
    images: list[Annotated[str, StringConstraints(max_length=500)]] = Field(default_factory=list, max_length=6)

    @model_validator(mode='after')
    def validate_schedule(self):
        if (self.scheduled_price is None) != (self.price_starts_at is None):
            raise ValueError('A scheduled price needs a start time.')
        return self

    @field_validator('images')
    @classmethod
    def validate_images(cls, values):
        for url in values:
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in url):
                raise ValueError('Image links must be HTTPS URLs without credentials.')
        return values


class CatalogDetails(ProductInput):
    current_price: Decimal = Field(default=Decimal('0'), exclude=True)


class PricingEdit(ProductRevision):
    details: CatalogDetails | None = None
    regular_price: Amount
    promotion: Promotion | None = None
    metadata: CatalogMetadata | None = None
    reason: Reason


class Selection(ProductRevision):
    product_id: ProductID


class BulkPricing(BaseModel):
    products: list[Selection] = Field(default_factory=list, max_length=100)
    selection_category: CatalogLabel = ''
    percent: Amount | None = None
    action: Literal['promotion','active','inactive','archived','category'] = 'promotion'
    category: CatalogLabel = ''
    reason: Reason


def product_row(db, product_id, *, lock=False):
    row = db.execute('SELECT ' + PROJECTION + ' FROM public.products WHERE product_id=%s'
                     + (' FOR UPDATE' if lock else ''), (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    return row


def change(db, product_id, revision, regular, promotion, reason, actor, *, previous=None, metadata=None, details=None):
    previous = previous if previous is not None else product_row(db, product_id, lock=True)
    if previous['catalog_revision'] != revision:
        raise HTTPException(412, 'Product changed. Reload before retrying.')
    stored_metadata = metadata or (CatalogMetadata.model_validate(previous['catalog_metadata']) if previous['catalog_metadata'] else None)
    prices = [regular]
    if stored_metadata and stored_metadata.scheduled_price is not None:
        prices.append(stored_metadata.scheduled_price)
    for price in prices if promotion else ():
        lowered = {
            'percent': lambda: (price * (100-promotion.value) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
            'fixed': lambda: price - promotion.value,
            'price': lambda: promotion.value,
        }[promotion.kind]()
        if not 0 < lowered < price:
            raise HTTPException(422, 'Discount must produce a positive price below the regular price.')
    fields = (promotion.kind, promotion.value, promotion.starts_at, promotion.ends_at) if promotion else (None,)*4
    updates = ''
    args = ()
    if metadata is not None:
        updates = ', catalog_metadata=%s, is_active=%s'
        args = (Jsonb(metadata.model_dump(mode='json')), metadata.visibility == 'active')
    if details is not None:
        updates += ', stock_code=%s, description=%s'
        args += (details.stock_code, details.description)
    audit_context(db, actor, reason)
    current = db.execute("""UPDATE public.products SET unit_price=%s,promotion_kind=%s,promotion_value=%s,
        promotion_starts_at=%s,promotion_ends_at=%s,catalog_revision=catalog_revision+1""" + updates +
        ' WHERE product_id=%s RETURNING ' + PROJECTION, (regular, *fields, *args, product_id)).fetchone()
    return current


@router.get('/{product_id}/pricing')
def pricing(product_id: ProductID, user=admin):
    with account_connection() as db:
        row = product_row(db, product_id)
        history = db.execute("""SELECT id,actor_id::text,reason,previous,current,changed_at
            FROM public.product_pricing_audit WHERE product_id=%s ORDER BY changed_at DESC,id DESC LIMIT 30""",
            (product_id,)).fetchall()
    return {'product': row, 'history': history}


@router.put('/{product_id}/pricing')
def edit_pricing(product_id: ProductID, payload: PricingEdit, user=admin):
    try:
        with account_connection() as db:
            return change(db, product_id, payload.expected_revision, payload.regular_price, payload.promotion,
                          payload.reason, user['user_id'], metadata=payload.metadata, details=payload.details)
    except UniqueViolation as exc:
        if exc.diag.constraint_name != 'products_stock_code_key':
            raise
        raise HTTPException(409, 'Stock code already exists.') from exc


@router.post('/pricing/bulk')
def bulk_pricing(payload: BulkPricing, user=admin):
    if bool(payload.products) == bool(payload.selection_category):
        raise HTTPException(422, 'Select products or specify one category.')
    if payload.selection_category and payload.action != 'promotion':
        raise HTTPException(422, 'Category selection is available for promotion changes.')
    ids = {row.product_id for row in payload.products}
    if len(ids) != len(payload.products):
        raise HTTPException(422, 'Product selection contains duplicates.')
    promotion = Promotion(kind='percent', value=payload.percent) if payload.percent is not None else None
    with account_connection() as db:
        selection = payload.products
        if payload.selection_category:
            rows = db.execute("""SELECT product_id,catalog_revision::text AS expected_revision
                FROM public.products WHERE lower(catalog_metadata->>'category')=lower(%s)
                ORDER BY product_id LIMIT 101 FOR UPDATE""", (payload.selection_category,)).fetchall()
            if len(rows) > 100:
                raise HTTPException(422, 'This category exceeds the 100-product limit. Select a smaller batch.')
            if not rows:
                raise HTTPException(404, 'No products in this category.')
            selection = [Selection.model_validate(row) for row in rows]
        for item in sorted(selection, key=lambda row: row.product_id):
            previous = product_row(db, item.product_id, lock=True)
            try:
                metadata = None
                effective_promotion = promotion
                if payload.action != 'promotion':
                    stored = previous['catalog_metadata'] or {}
                    updates = {'category': payload.category} if payload.action == 'category' else {'visibility': payload.action}
                    metadata = CatalogMetadata.model_validate({
                        'visibility': 'active' if previous['is_active'] else 'inactive', **stored, **updates,
                    })
                    effective_promotion = Promotion(
                        kind=previous['promotion_kind'], value=previous['promotion_value'],
                        starts_at=previous['promotion_starts_at'], ends_at=previous['promotion_ends_at'],
                    ) if previous['promotion_kind'] else None
                change(db, item.product_id, item.expected_revision, previous['unit_price'], effective_promotion,
                       payload.reason, user['user_id'], previous=previous, metadata=metadata)
            except HTTPException as exc:
                raise HTTPException(exc.status_code, f'Product {item.product_id}: {exc.detail}') from exc
    return {'updated': len(selection)}
