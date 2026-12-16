import csv
import io
import json
import logging
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from psycopg import Connection, sql
from psycopg.errors import InsufficientPrivilege, UndefinedColumn
from pydantic import BaseModel, ConfigDict, Field

from . import auth, invoice_pdf
from .account_database import account_connection
from .database import get_connection
from .inventory_operations import InventoryOperation, InventoryOperationResult, OperationalStatus, save_operation
from .schemas import Customer, Invoice, InvoiceDetail, Page, Product, StockProduct
from .search import pattern
from .auth import get_current_user, require_permission

logger = logging.getLogger(__name__)

def validate_query(request: Request):
    allowed = set() if request.path_params else {'page', 'page_size', 'search'}
    if request.url.path in {'/api/catalog/products', '/api/public/products'}:
        allowed.update({'available_only', 'category', 'min_price', 'max_price'})
    if request.url.path in {'/api/inventory', '/api/inventory/export'}:
        allowed.update({'low_stock', 'stock_status', 'sort', 'direction', 'product_id', 'operational_status'})
    if request.url.path == '/api/inventory/export':
        allowed.difference_update({'page', 'page_size'})
    if request.url.path.endswith('/history') and request.url.path.startswith('/api/inventory/'):
        allowed.update({'page', 'page_size', 'search'})
    allowed.update({
        '/api/products': {'catalog_status', 'sort', 'direction'},
        '/api/customers': {'country', 'sort', 'direction'},
        '/api/invoices': {'year', 'sort', 'direction'},
    }.get(request.url.path, ()))
    keys = list(request.query_params.keys())
    if set(keys) - allowed or any(len(request.query_params.getlist(k)) != 1 for k in keys):
        raise HTTPException(422, 'Unexpected or repeated query parameters.')


router = APIRouter(prefix='/api', dependencies=[Depends(get_current_user), Depends(validate_query)])
public_catalog = APIRouter(prefix='/api/public', dependencies=[Depends(validate_query)])
PRODUCT_READ = Depends(require_permission('products:read'))
CATALOG_READ = Depends(require_permission('catalog:read'))
CUSTOMER_STAFF = Depends(require_permission('customers:read'))
INVENTORY_ADMIN = Depends(auth.require_roles('super_admin'))
DB = Annotated[Connection, Depends(get_connection)]
ID = Annotated[int, Path(ge=1, le=9223372036854775807)]
PAGE = Annotated[int, Query(ge=1, le=1000000)]
SIZE = Annotated[int, Query(ge=1, le=100)]
SEARCH = Annotated[str | None, Query(max_length=200)]
DIRECTION = Literal['asc', 'desc']
PRODUCT_SORT = Literal['description', 'stock_code', 'current_price']
CUSTOMER_SORT = Literal['first_name', 'original_customer_id', 'country']
INVOICE_SORT = Literal['invoice_no', 'invoice_date', 'total']
PRODUCT_COLUMNS = 'product_id,stock_code,description,unit_price AS current_price,is_active'
STOCK_VALUE = "(to_jsonb(products)->>'stock_quantity')::bigint"
STOCK_PRODUCT_COLUMNS = PRODUCT_COLUMNS + f', {STOCK_VALUE} AS stock_quantity'
DISCONTINUED = "coalesce((to_jsonb(products)->>'inventory_discontinued')::boolean, false)"
CATALOG_STOCK_COLUMNS = STOCK_PRODUCT_COLUMNS.replace('is_active', f'is_active AND NOT {DISCONTINUED} AS is_active')
LOW_STOCK_THRESHOLD = 5
STOCK_STATUS = (f"CASE WHEN {STOCK_VALUE} = 0 THEN 'out_of_stock' "
                f"WHEN {STOCK_VALUE} BETWEEN 1 AND {LOW_STOCK_THRESHOLD} THEN 'low_stock' "
                f"WHEN {STOCK_VALUE} > {LOW_STOCK_THRESHOLD} THEN 'in_stock' END")
STOCK_UPDATED = "(to_jsonb(products)->>'stock_updated_at')::timestamptz"
INVENTORY_STATE_COLUMNS = {
    'inventory_manual_reserved': 'bigint',
    'inventory_order_reserved': 'bigint',
    'inventory_incoming': 'bigint',
    'inventory_expected_date': 'date',
    'inventory_supplier': 'text',
    'inventory_reference': 'text',
    'inventory_notes': 'text',
    'inventory_discontinued': 'boolean',
    'inventory_version': 'bigint',
}
INVENTORY_STATE_SQL = {
    column: f"(to_jsonb(products)->>'{column}')::{kind}" for column, kind in INVENTORY_STATE_COLUMNS.items()
}
OPERATIONAL_FILTERS = {
    'pending_restock': f"{INVENTORY_STATE_SQL['inventory_incoming']} > 0",
    'reserved': f"({INVENTORY_STATE_SQL['inventory_manual_reserved']} + "
                f"{INVENTORY_STATE_SQL['inventory_order_reserved']}) > 0",
    'discontinued': DISCONTINUED,
}
INVENTORY_COLUMNS = (STOCK_PRODUCT_COLUMNS + f', {STOCK_STATUS} AS stock_status, {STOCK_UPDATED} AS stock_updated_at, '
                     + ', '.join(f'{value} AS {column}' for column, value in INVENTORY_STATE_SQL.items()))
CUSTOMER_COLUMNS = 'customer_id,source_customer_id AS original_customer_id,first_name,last_name,email,phone,country'


def alias_part(values, step):
    # Match customer.js using integer arithmetic supported by both PostgreSQL and SQLite.
    index = sql.SQL('(customer_id * {})').format(sql.Literal(step))
    cases = sql.SQL(' ').join(sql.SQL('WHEN {} THEN {}').format(sql.Literal(i), sql.Literal(value))
                              for i, value in enumerate(values))
    return sql.SQL('(CASE ({0} - ({0} / {1}) * {1}) {2} END)').format(index, sql.Literal(len(values)), cases)


# Search and sort display aliases before pagination. Keep original API fields intact.
_names = json.loads((FilePath(__file__).resolve().parents[1] / 'frontend/src/services/customer-names.json')
                    .read_text(encoding='utf-8'))
_given = alias_part(_names['first'], 1)
_family = alias_part(_names['last'], 7)
_real_name = sql.SQL("nullif(trim(coalesce(trim(first_name),'') || ' ' || coalesce(trim(last_name),'')), '')")
CUSTOMER_NAME = sql.SQL("coalesce({}, {} || ' ' || {})").format(_real_name, _given, _family)
CUSTOMER_EMAIL = sql.SQL("""coalesce(nullif(trim(email),''), CASE WHEN {} IS NULL THEN
    lower({} || '.' || {} || '.' || CAST(customer_id AS text) || '@example.invalid') END)""").format(
        _real_name, _given, _family)

IMAGE_DESCRIPTIONS = json.loads(
    (FilePath(__file__).resolve().parents[1] / 'frontend/src/services/product-image-descriptions.json')
    .read_text(encoding='utf-8')
)
IMAGE_MATCHES = [
    (code, ' '.join(description.split()).upper())
    for code, descriptions in IMAGE_DESCRIPTIONS.items()
    for description in descriptions
]


def image_match(matches):
    predicate = sql.SQL("""
        (stock_code, upper(trim(regexp_replace(description, '[[:space:]]+', ' ', 'g'))))
        IN (VALUES {})
    """).format(sql.SQL(', ').join(sql.SQL('(%s, %s)') for _ in matches))
    return predicate, [value for match in matches for value in match]


def listing(db, table, columns, search_columns, search, page, page_size, *, images_first=False,
            available_only=False, conditions=(), sort_expression=None, direction='asc', search_expressions=()):
    filters, params = [], []
    for condition, value in conditions:
        filters.append(sql.SQL(condition))
        if value is not None:
            params.append(value)
    if search and search.strip():
        terms = [sql.SQL("CAST({} AS text) ILIKE %s ESCAPE '!'").format(sql.Identifier(c))
                 for c in search_columns]
        terms.extend(sql.SQL("{} ILIKE %s ESCAPE '!'").format(expression) for expression in search_expressions)
        params.extend([pattern(search)] * len(terms))
        if images_first:
            query = ' '.join(search.split()).upper()
            matches = [(code, label) for code, label in IMAGE_MATCHES
                       if query in IMAGE_DESCRIPTIONS[code][0].upper()]
            if matches:
                condition, match_params = image_match(matches)
                terms.append(condition)
                params.extend(match_params)
        filters.append(sql.SQL('(') + sql.SQL(' OR ').join(terms) + sql.SQL(')'))
    if available_only:
        filters.append(sql.SQL("is_active AND unit_price > 0 AND stock_code NOT IN ('D', 'POST')"
                               f" AND coalesce({STOCK_VALUE}, 1) > 0 AND NOT {DISCONTINUED}"))
    where = sql.SQL(' WHERE ') + sql.SQL(' AND ').join(filters) if filters else sql.SQL('')
    table_sql = sql.Identifier('public', table)
    if page_size is not None:
        total = db.execute(sql.SQL('SELECT count(*) AS total FROM {}').format(table_sql) + where, params).fetchone()['total']
    query = sql.SQL('SELECT {} FROM {}').format(sql.SQL(columns), table_sql) + where
    query += sql.SQL(' ORDER BY ')
    if images_first:
        condition, match_params = image_match(IMAGE_MATCHES)
        query += sql.SQL('coalesce({}, false) DESC, ').format(condition)
        params.extend(match_params)
    if sort_expression is not None:
        query += sql.SQL('{} {} NULLS LAST, ').format(
            sort_expression, sql.SQL({'asc': 'ASC', 'desc': 'DESC'}[direction]))
    query += sql.SQL('{}').format(sql.Identifier(table[:-1] + '_id'))
    if page_size is None:
        return db.execute(query, params).fetchall()
    query += sql.SQL(' LIMIT %s OFFSET %s')
    rows = db.execute(query, [*params, page_size, (page-1)*page_size]).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('/products', response_model=Page[Product], dependencies=[PRODUCT_READ],
            description='Read products. Requires super_admin or supervisor; payment_admin is denied.')
def products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
             catalog_status: Literal['active', 'inactive'] | None = None,
             sort: PRODUCT_SORT | None = None, direction: DIRECTION = 'asc'):
    conditions = [('is_active=%s', catalog_status == 'active')] if catalog_status else ()
    ordering = sql.Identifier(sort) if sort else None
    return listing(db, 'products', PRODUCT_COLUMNS, ('stock_code', 'description', 'product_id'), search, page, page_size,
                   conditions=conditions, sort_expression=ordering, direction=direction)


@router.get('/products/{product_id}', response_model=Product, dependencies=[PRODUCT_READ],
            description='Read one product. Requires super_admin or supervisor; payment_admin is denied.')
def product(product_id: ID, db: DB):
    row = db.execute('SELECT ' + PRODUCT_COLUMNS + ' FROM public.products WHERE product_id=%s', (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    return row


Category = Literal['lighting', 'kitchen', 'decor', 'accessories', 'other']
CATEGORY_WORDS = {
    'lighting': ('candle', 'lamp', 'lantern', 'light'),
    'kitchen': ('mug', 'cup', 'bowl', 'plate', 'kitchen', 'teapot', 'glass', 'cake', 'bottle'),
    'decor': ('heart', 'frame', 'clock', 'cushion', 'hanging', 'mirror', 'vase', 'decoration'),
    'accessories': ('bag', 'purse', 'scarf', 'necklace', 'bracelet', 'ring', 'earring'),
}
PriceFilter = Annotated[Decimal | None, Query(ge=0, le=9999999999, decimal_places=2)]


@router.get('/catalog/products', response_model=Page[StockProduct], dependencies=[CATALOG_READ],
            description='Authenticated read-only catalog with stock when inventory tracking is configured.')
def catalog_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                     available_only: bool = False, category: Category | None = None,
                     min_price: PriceFilter = None, max_price: PriceFilter = None):
    filters = []
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(422, 'Minimum price exceeds maximum price.')
    if min_price is not None:
        filters.append(('unit_price >= %s', min_price))
    if max_price is not None:
        filters.append(('unit_price <= %s', max_price))
    if category:
        clauses = []
        for group, words in CATEGORY_WORDS.items():
            matches = ' OR '.join(f"strpos(lower(coalesce(description,'')), '{word}') > 0" for word in words)
            clauses.append(f"WHEN {matches} THEN '{group}'")
        filters.append(("(CASE " + ' '.join(clauses) + " ELSE 'other' END)=%s", category))
    return listing(db, 'products', CATALOG_STOCK_COLUMNS, ('stock_code', 'description', 'product_id'), search, page, page_size,
                   images_first=True, available_only=available_only, conditions=filters)


@router.get('/catalog/products/{product_id}', response_model=StockProduct, dependencies=[CATALOG_READ],
            description='Read one catalog product. Does not expose customer, invoice or credential data.')
def catalog_product(product_id: ID, db: DB):
    row = db.execute('SELECT ' + CATALOG_STOCK_COLUMNS +
                     ' FROM public.products WHERE product_id=%s', (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    return row


@public_catalog.get('/products', response_model=Page[StockProduct])
def public_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                    available_only: bool = False, category: Category | None = None,
                    min_price: PriceFilter = None, max_price: PriceFilter = None):
    return catalog_products(db, page, page_size, search, available_only, category, min_price, max_price)


@public_catalog.get('/products/{product_id}', response_model=StockProduct)
def public_product(product_id: ID, db: DB):
    return catalog_product(product_id, db)


class StockAdjustment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_quantity: int = Field(strict=True, ge=0)
    stock_quantity: int = Field(strict=True, ge=0, le=1_000_000_000)
    reason: str | None = Field(default=None, max_length=500)


class StockLevel(BaseModel):
    stock_quantity: int


StockStatus = Literal['in_stock', 'low_stock', 'out_of_stock']
StockSort = Literal['description', 'stock_quantity']
InventoryProductID = Annotated[int | None, Query(ge=1, le=9223372036854775807)]


class InventoryProduct(StockProduct):
    stock_status: StockStatus | None
    stock_updated_at: datetime | None
    inventory_manual_reserved: int | None = None
    inventory_order_reserved: int | None = None
    inventory_incoming: int | None = None
    inventory_expected_date: date | None = None
    inventory_supplier: str | None = None
    inventory_reference: str | None = None
    inventory_notes: str | None = None
    inventory_discontinued: bool | None = None
    inventory_version: int | None = None


class InventorySummary(BaseModel):
    total: int
    in_stock: int
    low_stock: int
    out_of_stock: int
    pending_restock: int | None = None
    reserved_units: int | None = None


class InventoryPage(Page[InventoryProduct]):
    summary: InventorySummary
    history_available: bool
    stock_writes_available: bool


class BulkStockItem(StockAdjustment):
    product_id: int = Field(strict=True, ge=1, le=9223372036854775807)


class BulkStockAdjustment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[BulkStockItem] = Field(min_length=1, max_length=50)


class InventoryHistoryEntry(BaseModel):
    adjustment_id: int
    description: str
    stock_code: str
    previous_quantity: int
    new_quantity: int
    quantity_difference: int
    administrator: str
    changed_at: datetime
    reason: str | None
    operation: str = 'set'
    previous_operational_status: list[OperationalStatus] | None = None
    new_operational_status: list[OperationalStatus] | None = None


def inventory_rows(db, search, page, page_size, low_stock, stock_status, sort, direction, product_id, operational_status):
    status = stock_status or ('low_stock' if low_stock else None)
    conditions = [(f'({STOCK_STATUS})=%s', status)] if status else []
    if product_id is not None:
        conditions.append(('product_id=%s', product_id))
    if operational_status:
        conditions.append((OPERATIONAL_FILTERS[operational_status], None))
    ordering = {'description': sql.Identifier('description'), 'stock_quantity': sql.SQL(STOCK_VALUE)}
    return listing(db, 'products', INVENTORY_COLUMNS, ('stock_code', 'description', 'product_id'),
                   search, page, page_size, conditions=conditions,
                   sort_expression=ordering.get(sort), direction=direction)


def inventory_history_available(db):
    return db.execute("""SELECT to_regclass('public.inventory_adjustments') IS NOT NULL
        AS available""").fetchone()['available']


def stock_writes_available(db):
    return db.execute("""SELECT EXISTS(SELECT 1 FROM pg_roles r CROSS JOIN pg_attribute a
        WHERE r.rolname='retail_account_writer' AND a.attrelid='public.products'::regclass
          AND a.attname='stock_quantity' AND NOT a.attisdropped
          AND has_column_privilege(r.oid,a.attrelid,a.attnum,'UPDATE')) AS stock_writes_available""").fetchone()[
              'stock_writes_available']


@router.get('/inventory', response_model=InventoryPage, dependencies=[INVENTORY_ADMIN])
def inventory(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
              low_stock: bool = False, stock_status: StockStatus | None = None,
              operational_status: OperationalStatus | None = None,
              sort: StockSort | None = None, direction: DIRECTION = 'asc', product_id: InventoryProductID = None):
    result = inventory_rows(db, search, page, page_size, low_stock, stock_status, sort, direction,
                            product_id, operational_status)
    result['summary'] = db.execute(f"""SELECT count(*) AS total,
        count(*) FILTER (WHERE status='in_stock') AS in_stock,
        count(*) FILTER (WHERE status='low_stock') AS low_stock,
        count(*) FILTER (WHERE status='out_of_stock') AS out_of_stock,
        sum(CASE WHEN incoming > 0 THEN 1 WHEN incoming = 0 THEN 0 END) AS pending_restock,
        sum(reserved) AS reserved_units
        FROM (SELECT {STOCK_STATUS} AS status, {INVENTORY_STATE_SQL['inventory_incoming']} AS incoming,
              {INVENTORY_STATE_SQL['inventory_manual_reserved']} + {INVENTORY_STATE_SQL['inventory_order_reserved']} AS reserved
              FROM public.products) stock""").fetchone()
    result['history_available'] = inventory_history_available(db)
    result['stock_writes_available'] = stock_writes_available(db)
    return result


def csv_cell(value):
    if value is None:
        return ''
    if isinstance(value, str) and (value.lstrip().startswith(('=', '+', '-', '@'))
                                  or value.startswith(('\t', '\r', '\n'))):
        return "'" + value
    return value


@router.get('/inventory/export', dependencies=[INVENTORY_ADMIN], response_class=Response)
def export_inventory(db: DB, search: SEARCH = None, low_stock: bool = False,
                     stock_status: StockStatus | None = None, operational_status: OperationalStatus | None = None,
                     sort: StockSort | None = None,
                     direction: DIRECTION = 'asc', product_id: InventoryProductID = None):
    rows = inventory_rows(db, search, 1, None, low_stock, stock_status, sort, direction, product_id, operational_status)
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['Product name', 'SKU', 'Available quantity', 'Stock status', 'Last updated'])
    for row in rows:
        writer.writerow([csv_cell(row[key]) for key in
                         ('description', 'stock_code', 'stock_quantity', 'stock_status', 'stock_updated_at')])
    return Response(output.getvalue(), media_type='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="inventory.csv"'})


@router.get('/inventory/{product_id}/history', response_model=Page[InventoryHistoryEntry],
            dependencies=[INVENTORY_ADMIN])
def inventory_history(product_id: ID, db: DB, page: PAGE = 1, page_size: SIZE = 10, search: SEARCH = None):
    if not inventory_history_available(db):
        raise HTTPException(503, 'Inventory history is not configured.')
    where = ' FROM public.inventory_adjustments WHERE product_id=%s'
    params = [product_id]
    operation = "coalesce(to_jsonb(inventory_adjustments)->>'operation','set')"
    if search and search.strip():
        where += (f" AND (reason ILIKE %s ESCAPE '!' OR administrator ILIKE %s ESCAPE '!' "
                  f"OR stock_code ILIKE %s ESCAPE '!' OR {operation} ILIKE %s ESCAPE '!')")
        params.extend([pattern(search)] * 4)
    total = db.execute('SELECT count(*) AS total' + where, params).fetchone()['total']
    items = db.execute(f"""SELECT adjustment_id,description,stock_code,previous_quantity,new_quantity,
        new_quantity-previous_quantity AS quantity_difference,administrator,changed_at,reason,{operation} AS operation,
        to_jsonb(inventory_adjustments)->'previous_operational_status' AS previous_operational_status,
        to_jsonb(inventory_adjustments)->'new_operational_status' AS new_operational_status"""
        + where + ' ORDER BY changed_at DESC,adjustment_id DESC LIMIT %s OFFSET %s',
        (*params, page_size, (page-1)*page_size)).fetchall()
    return dict(items=items, total=total, page=page, page_size=page_size)


@router.post('/inventory/{product_id}/operations', response_model=InventoryOperationResult,
             dependencies=[Depends(auth.same_origin)])
def inventory_operation(product_id: ID, operation: InventoryOperation, admin=Depends(auth.require_roles('super_admin'))):
    return save_operation(product_id, operation, admin)


def save_inventory_quantity(db, product_id, adjustment):
    row = db.execute('''UPDATE public.products SET stock_quantity=%s
        WHERE product_id=%s AND stock_quantity=%s RETURNING stock_quantity''',
        (adjustment.stock_quantity, product_id, adjustment.expected_quantity)).fetchone()
    if row is None:
        raise HTTPException(409, 'Stock changed. Reload the product and try again.')
    return row


def record_adjustment(db, product_id, adjustment, admin):
    if adjustment.stock_quantity == adjustment.expected_quantity:
        return
    db.execute("""INSERT INTO public.inventory_adjustments
        (product_id,description,stock_code,previous_quantity,new_quantity,administrator_id,administrator,reason)
        SELECT product_id,coalesce(description,stock_code),stock_code,%s,%s,%s,%s,%s
        FROM public.products WHERE product_id=%s""",
        (adjustment.expected_quantity, adjustment.stock_quantity, admin['user_id'], admin['email'],
         (adjustment.reason or '').strip() or None, product_id))


@router.patch('/inventory/bulk', dependencies=[Depends(auth.same_origin)])
def adjust_inventory_bulk(adjustments: BulkStockAdjustment, admin=Depends(auth.require_roles('super_admin'))):
    items = sorted(adjustments.items, key=lambda item: item.product_id)
    if len({item.product_id for item in items}) != len(items):
        raise HTTPException(422, 'Each product may appear only once.')
    try:
        with account_connection() as db:
            if not inventory_history_available(db):
                raise HTTPException(503, 'Bulk adjustment is not configured.')
            for item in items:
                save_inventory_quantity(db, item.product_id, item)
                record_adjustment(db, item.product_id, item, admin)
    except (UndefinedColumn, InsufficientPrivilege) as exc:
        logger.warning('inventory_bulk_write_unavailable sqlstate=%s', exc.sqlstate)
        raise HTTPException(503, 'Inventory changes are currently unavailable.') from exc
    return {'updated': sum(item.stock_quantity != item.expected_quantity for item in items)}


@router.patch('/inventory/{product_id}', response_model=StockLevel,
              dependencies=[Depends(auth.same_origin)])
def adjust_stock(product_id: ID, adjustment: StockAdjustment, admin=Depends(auth.require_roles('super_admin'))):
    try:
        with account_connection() as db:
            row = save_inventory_quantity(db, product_id, adjustment)
            if inventory_history_available(db):
                record_adjustment(db, product_id, adjustment, admin)
            elif adjustment.reason and adjustment.reason.strip():
                raise HTTPException(503, 'Inventory history is not configured.')
    except (UndefinedColumn, InsufficientPrivilege) as exc:
        logger.warning('inventory_stock_write_unavailable sqlstate=%s', exc.sqlstate)
        raise HTTPException(503, 'Inventory changes are currently unavailable.') from exc
    return row


@router.get('/customers', response_model=Page[Customer], dependencies=[CUSTOMER_STAFF])
def customers(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
              country: Annotated[str | None, Query(max_length=100)] = None,
              sort: CUSTOMER_SORT | None = None, direction: DIRECTION = 'asc'):
    conditions = [('lower(country)=lower(%s)', country.strip())] if country and country.strip() else ()
    ordering = CUSTOMER_NAME if sort == 'first_name' else sql.Identifier(sort) if sort else None
    return listing(db, 'customers', CUSTOMER_COLUMNS, ('source_customer_id', 'customer_id'),
                   search, page, page_size, conditions=conditions,
                   sort_expression=ordering, direction=direction,
                   search_expressions=(CUSTOMER_NAME, CUSTOMER_EMAIL))


@router.get('/customers/{customer_id}', response_model=Customer, dependencies=[CUSTOMER_STAFF])
def customer(customer_id: ID, db: DB):
    row = db.execute('SELECT ' + CUSTOMER_COLUMNS + ' FROM public.customers WHERE customer_id=%s', (customer_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Customer not found.')
    return row


def attach_customers(db, rows, *, restricted=False):
    if restricted:
        # Invoice identifiers suffice for payment operations. Do not fetch PII.
        for row in rows:
            row.pop('customer_id')
            row['customer'] = None
        return rows
    ids = list({row['customer_id'] for row in rows if row['customer_id'] is not None})
    related = db.execute('SELECT ' + CUSTOMER_COLUMNS + ' FROM public.customers WHERE customer_id=ANY(%s)', (ids,)).fetchall() if ids else []
    mapping = {row['customer_id']: row for row in related}
    for row in rows:
        row['customer'] = mapping.get(row.pop('customer_id'))
    return rows


@router.get('/invoices', response_model=Page[Invoice], description=
            'Read invoices. Requires super_admin, supervisor or payment_admin. '
            'For payment_admin, customer is always null (withheld); customer personal data is not fetched.')
def invoices(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
             year: Annotated[int | None, Query(ge=1, le=9998)] = None,
             sort: INVOICE_SORT | None = None, direction: DIRECTION = 'asc',
             user=Depends(require_permission('invoices:read'))):
    conditions = [('invoice_date >= %s', f'{year:04d}-01-01'),
                  ('invoice_date < %s', f'{year + 1:04d}-01-01')] if year else ()
    if sort == 'total':
        ordering = sql.SQL('coalesce((SELECT sum(quantity*unit_price) FROM public.invoice_items'
                           ' WHERE invoice_items.invoice_id=invoices.invoice_id), 0)')
    else:
        ordering = sql.Identifier(sort) if sort else None
    result = listing(db, 'invoices', "invoice_id,invoice_no,invoice_date,customer_id,"
                     "to_jsonb(invoices)->>'payment_status' AS payment_status",
                     ('invoice_no', 'invoice_id'), search, page, page_size, conditions=conditions,
                     sort_expression=ordering, direction=direction)
    attach_customers(db, result['items'], restricted=user['role'] == 'payment_admin')
    ids = [row['invoice_id'] for row in result['items']]
    totals = db.execute('''SELECT invoice_id,sum(quantity*unit_price) AS total FROM public.invoice_items
        WHERE invoice_id=ANY(%s) GROUP BY invoice_id''', (ids,)).fetchall() if ids else []
    by_id = {row['invoice_id']: row['total'] for row in totals}
    for row in result['items']:
        row['total'] = by_id.get(row['invoice_id'], Decimal('0.00'))
    return result


@router.get('/invoices/{invoice_id}', response_model=InvoiceDetail, description=
            'Read an invoice and historical lines. Requires super_admin, supervisor or payment_admin. '
            'For payment_admin, customer is always null (withheld); customer personal data is not fetched.')
def invoice(invoice_id: ID, db: DB, user=Depends(require_permission('invoices:read'))):
    row = db.execute("SELECT invoice_id,invoice_no,invoice_date,customer_id,"
                     "to_jsonb(invoices)->>'payment_status' AS payment_status FROM public.invoices WHERE invoice_id=%s", (invoice_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Invoice not found.')
    attach_customers(db, [row], restricted=user['role'] == 'payment_admin')
    lines = db.execute('''SELECT l.invoice_item_id,l.quantity,l.unit_price,
        p.product_id,p.stock_code,coalesce(to_jsonb(l)->>'sale_description',p.description) AS description,p.unit_price AS current_price,p.is_active
        FROM public.invoice_items l JOIN public.products p ON p.product_id=l.product_id
        WHERE l.invoice_id=%s ORDER BY l.invoice_item_id''', (invoice_id,)).fetchall()
    row['items'] = [dict(invoice_item_id=line['invoice_item_id'], quantity=line['quantity'],
                         unit_price=line['unit_price'], line_total=line['quantity']*line['unit_price'],
                         product={k: line[k] for k in ('product_id', 'stock_code', 'description', 'current_price', 'is_active')}) for line in lines]
    row['total'] = sum((item['line_total'] for item in row['items']), Decimal('0.00'))
    return row


@router.get('/my/invoices', response_model=Page[Invoice])
def my_invoices(db: DB, user=Depends(require_permission('invoices:read_own')),
                page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None):
    # Identity comes exclusively from the authenticated server-side session.
    # Unknown customer links produce an empty page; no historical links created.
    where = ' WHERE EXISTS (SELECT 1 FROM public.customers c WHERE c.customer_id=i.customer_id AND c.user_id=%s)'
    params = [user['user_id']]
    if search and search.strip():
        where += " AND (i.invoice_no ILIKE %s ESCAPE '!' OR CAST(i.invoice_id AS text) LIKE %s ESCAPE '!')"
        params.extend([pattern(search)] * 2)
    total = db.execute('SELECT count(*) AS total FROM public.invoices i' + where, params).fetchone()['total']
    rows = db.execute("SELECT i.invoice_id,i.invoice_no,i.invoice_date,i.customer_id,"
                      "to_jsonb(i)->>'payment_status' AS payment_status FROM public.invoices i"
                      + where + ' ORDER BY i.invoice_id LIMIT %s OFFSET %s', [*params,page_size,(page-1)*page_size]).fetchall()
    attach_customers(db, rows)
    ids = [r['invoice_id'] for r in rows]
    totals = db.execute('''SELECT invoice_id,sum(quantity*unit_price) AS total FROM public.invoice_items
        WHERE invoice_id=ANY(%s) GROUP BY invoice_id''', (ids,)).fetchall() if ids else []
    mapping = {r['invoice_id']:r['total'] for r in totals}
    for row in rows:
        row['total'] = mapping.get(row['invoice_id'],Decimal('0.00'))
    return dict(items=rows,total=total,page=page,page_size=page_size)


@router.get('/invoices/{invoice_id}/pdf', response_class=Response)
def staff_pdf(invoice_id: ID, db: DB, user=Depends(require_permission('invoices:read'))):
    return invoice_pdf.download(invoice(invoice_id, db, user))


@router.get('/my/invoices/{invoice_id}/pdf', response_class=Response)
def customer_pdf(invoice_id: ID, db: DB, user=Depends(require_permission('invoices:read_own'))):
    owned = db.execute("""SELECT 1 FROM public.invoices i JOIN public.customers c USING(customer_id)
        WHERE i.invoice_id=%s AND c.user_id=%s""", (invoice_id, user['user_id'])).fetchone()
    if not owned:
        raise HTTPException(404, 'Invoice not found.')
    return invoice_pdf.download(invoice(invoice_id, db, user))
