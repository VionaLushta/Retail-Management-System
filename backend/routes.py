import json
from decimal import Decimal
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from psycopg import Connection, sql
from psycopg.errors import CheckViolation, UndefinedColumn, UniqueViolation
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .account_database import account_connection
from .activity_context import set_activity_actor
from .inventory_operations import InventoryOperation, InventoryOperationResult, save_operation
from .database import get_connection
from .pricing import EFFECTIVE_PRICE, PROMOTION_PROJECTION, REGULAR_PRICE, audit_context
from .schemas import (AuthUser, Customer, Invoice, InvoiceDetail, Page, Product,
                      ProductDetail, ProductEdit, ProductInput, ProductStatus, StockProduct,
                      CustomerCreate, CustomerDetail, CustomerEdit, CustomerHistory)
from .auth import check_same_origin, get_current_user, require_permission

def validate_query(request: Request):
    allowed = set() if request.path_params else {'page', 'page_size', 'search'}
    if request.url.path in {'/api/catalog/products', '/api/public/products'}:
        allowed.add('available_only')
    if request.url.path == '/api/inventory':
        allowed.update({'low_stock', 'sort', 'direction'})
    allowed.update({
        '/api/products': {'catalog_status', 'status', 'sort', 'direction', 'category', 'min_price', 'max_price'},
        '/api/customers': {'country', 'sort', 'direction'},
        '/api/auth/accounts': {'sort', 'direction', 'status', 'role'},
        '/api/finance/report': {'start', 'end', 'group', 'currency'},
        '/api/finance/performance': {'start', 'end', 'group', 'currency', 'format'},
        '/api/finance/expenses': {'status'},
        '/api/invoices': {'year', 'sort', 'direction'},
    }.get(request.url.path, ()))
    if request.url.path.endswith('/history') and request.url.path.startswith('/api/inventory/'):
        allowed.update({'page', 'page_size'})
    if request.url.path.endswith('/history') and request.url.path.startswith('/api/customers/'):
        allowed.update({'order_page', 'invoice_page', 'page_size'})
    keys = list(request.query_params.keys())
    if set(keys) - allowed or any(len(request.query_params.getlist(k)) != 1 for k in keys):
        raise HTTPException(422, 'Unexpected or repeated query parameters.')


router = APIRouter(prefix='/api', dependencies=[Depends(get_current_user), Depends(validate_query)])
public_catalog = APIRouter(prefix='/api/public', dependencies=[Depends(validate_query)])
PRODUCT_READ = Depends(require_permission('products:read'))
CATALOG_READ = Depends(require_permission('catalog:read'))
CUSTOMER_STAFF = Depends(require_permission('customers:read'))
SUPER_ADMIN = Depends(auth.require_roles('super_admin'))
DB = Annotated[Connection, Depends(get_connection)]
ID = Annotated[int, Path(ge=1, le=9223372036854775807)]
PAGE = Annotated[int, Query(ge=1, le=1000000)]
SIZE = Annotated[int, Query(ge=1, le=100)]
SEARCH = Annotated[str | None, Query(max_length=200)]
DIRECTION = Literal['asc', 'desc']
PRODUCT_SORT = Literal['description', 'stock_code', 'current_price']
CUSTOMER_SORT = Literal['first_name', 'original_customer_id', 'country']
INVOICE_SORT = Literal['invoice_no', 'invoice_date', 'total']
STATUS = Literal['all', 'active', 'inactive']

PRODUCT_COLUMNS = 'product_id,stock_code,description,unit_price AS current_price,is_active'
STOCK_VALUE = "(to_jsonb(products)->>'stock_quantity')::bigint"
STOCK_PRODUCT_COLUMNS = PRODUCT_COLUMNS + f', {STOCK_VALUE} AS stock_quantity'
CATALOG_PRODUCT_COLUMNS = STOCK_PRODUCT_COLUMNS.replace('unit_price AS current_price', f'({EFFECTIVE_PRICE}) AS current_price') + ', ' + PROMOTION_PROJECTION + ", to_jsonb(products)->'catalog_metadata' AS catalog_metadata"
PRODUCT_MUTATION_FIELDS = ('stock_quantity', 'catalog_metadata', 'promotion_kind',
                           'promotion_value', 'promotion_starts_at', 'promotion_ends_at')


def product_mutation_columns(db):
    # Whole-row conversion requires SELECT on every column, including fields
    # deliberately excluded from the account writer. Use only catalog fields.
    present = {row['attname'] for row in db.execute(
        """SELECT attname FROM pg_attribute
           WHERE attrelid='public.products'::regclass AND attname=ANY(%s)
             AND NOT attisdropped AND has_column_privilege(current_user,attrelid,attnum,'SELECT')""",
        (list(PRODUCT_MUTATION_FIELDS),)).fetchall()}
    pairs = ', '.join(f"'{name}', {name if name in present else 'NULL'}"
                      for name in PRODUCT_MUTATION_FIELDS)
    projection = CATALOG_PRODUCT_COLUMNS.replace('to_jsonb(products)', f'jsonb_build_object({pairs})')
    return projection + ', catalog_revision::text AS catalog_revision'
CATALOG_AVAILABLE = ("is_active AND unit_price > 0 AND stock_code NOT IN ('D', 'POST')"
                     f" AND coalesce({STOCK_VALUE}, 1) > 0")
CUSTOMER_COLUMNS = 'customer_id,source_customer_id AS original_customer_id,first_name,last_name,email,phone,country'
CUSTOMER_DETAILS = CUSTOMER_COLUMNS + ',city,address,(user_id IS NOT NULL) AS has_account'
CUSTOMER_REVISION = "to_jsonb(customers)->>'customer_revision' AS customer_revision"
CUSTOMER_EDIT_FIELDS = ('first_name', 'last_name', 'email', 'phone', 'country', 'city', 'address')
TEAM_COLUMNS = 'user_id,first_name,last_name,email,role,is_active'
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


def pattern(search):
    # Search is a literal substring: user '%'/'_' never become wildcard syntax.
    return '%' + search.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'


def listing(db, table, columns, search_columns, search, page, page_size, *, images_first=False,
            available_only=False, low_stock=False, conditions=(), sort_expression=None, direction='asc'):
    filters, params = [], []
    for condition, value in conditions:
        filters.append(sql.SQL(condition))
        params.append(value)
    if search and search.strip():
        terms = [sql.SQL("CAST({} AS text) ILIKE %s ESCAPE '!'").format(sql.Identifier(c))
                 for c in search_columns]
        params.extend([pattern(search)] * len(search_columns))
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
        filters.append(sql.SQL(CATALOG_AVAILABLE))
    if low_stock:
        filters.append(sql.SQL(f'is_active AND {STOCK_VALUE} <= 5'))
    where = sql.SQL(' WHERE ') + sql.SQL(' AND ').join(filters) if filters else sql.SQL('')
    table_sql = sql.Identifier('public', table)
    total = db.execute(sql.SQL('SELECT count(*) AS total FROM {}').format(table_sql) + where, params).fetchone()['total']
    query = sql.SQL('SELECT {} FROM {}').format(sql.SQL(columns), table_sql) + where
    query += sql.SQL(' ORDER BY ')
    if images_first:
        condition, match_params = image_match(IMAGE_MATCHES)
        query += sql.SQL("coalesce((to_jsonb(products)->'catalog_metadata'->>'featured')::boolean,false) DESC, ")
        query += sql.SQL('coalesce({}, false) DESC, ').format(condition)
        params.extend(match_params)
    if sort_expression is not None:
        query += sql.SQL('{} {} NULLS LAST, ').format(
            sort_expression, sql.SQL({'asc': 'ASC', 'desc': 'DESC'}[direction]))
    query += sql.SQL('{} LIMIT %s OFFSET %s').format(sql.Identifier(table[:-1] + '_id'))
    rows = db.execute(query, [*params, page_size, (page-1)*page_size]).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('/auth/accounts', tags=['accounts'], response_model=Page[AuthUser],
            dependencies=[Depends(check_same_origin), Depends(require_permission('users:read'))])
def team_accounts(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                  sort: Literal['first_name', 'email', 'role', 'is_active'] | None = None,
                  direction: DIRECTION = 'asc', status: STATUS = 'all',
                  role: Literal['super_admin', 'supervisor', 'payment_admin', 'customer'] | None = None):
    conditions = [('is_active=%s', status == 'active')] if status != 'all' else []
    if role:
        conditions.append(('role=%s', role))
    return listing(db, 'users', TEAM_COLUMNS, ('first_name', 'last_name', 'email'),
                   search, page, page_size, conditions=conditions,
                   sort_expression=sql.Identifier(sort) if sort else None, direction=direction)


@router.get('/products', response_model=Page[StockProduct], dependencies=[PRODUCT_READ],
            description='Read products. Requires super_admin or supervisor; payment_admin is denied.')
def products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
             catalog_status: Literal['active', 'inactive', 'draft', 'archived', 'sale', 'regular', 'low_stock', 'out_of_stock'] | None = None,
             status: STATUS = 'all', sort: PRODUCT_SORT | None = None, direction: DIRECTION = 'asc',
             category: Annotated[str | None, Query(max_length=100)] = None,
             min_price: Annotated[Decimal | None, Query(ge=0, max_digits=12, decimal_places=2)] = None,
             max_price: Annotated[Decimal | None, Query(ge=0, max_digits=12, decimal_places=2)] = None):
    catalog_status = catalog_status or (status if status != 'all' else None)
    metadata = "(to_jsonb(products)->'catalog_metadata')"
    conditions = {
        'draft': [(f"{metadata}->>'visibility'=%s AND NOT is_active", 'draft')],
        'archived': [(f"{metadata}->>'visibility'=%s AND NOT is_active", 'archived')],
        'active': [('is_active=%s', True)], 'inactive': [('is_active=%s', False)],
        'sale': [(f'(({EFFECTIVE_PRICE}) < ({REGULAR_PRICE}))=%s', True)],
        'regular': [(f'(({EFFECTIVE_PRICE}) < ({REGULAR_PRICE}))=%s', False)],
        'low_stock': [(f"{STOCK_VALUE} BETWEEN 1 AND coalesce(({metadata}->>'low_stock_threshold')::bigint,%s)", 5)],
        'out_of_stock': [(f'{STOCK_VALUE}=%s', 0)],
    }.get(catalog_status, [])
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(422, 'Minimum price exceeds maximum price.')
    if category:
        conditions.append((f"lower({metadata}->>'category')=lower(%s)", category.strip()))
    if min_price is not None:
        conditions.append((f'({EFFECTIVE_PRICE}) >= %s', min_price))
    if max_price is not None:
        conditions.append((f'({EFFECTIVE_PRICE}) <= %s', max_price))
    ordering = sql.Identifier('regular_price' if sort == 'current_price' else sort) if sort else None
    return listing(db, 'products', CATALOG_PRODUCT_COLUMNS, ('stock_code', 'description'), search, page, page_size,
                   conditions=conditions, sort_expression=ordering, direction=direction)


@router.get('/products/summary', dependencies=[SUPER_ADMIN])
def product_summary(db: DB):
    return db.execute(f"""SELECT count(*) AS total,
        count(*) FILTER (WHERE is_active) AS active,
        count(*) FILTER (WHERE NOT is_active) AS inactive,
        count(*) FILTER (WHERE is_active AND ({EFFECTIVE_PRICE}) < ({REGULAR_PRICE})) AS sale,
        count(*) FILTER (WHERE {STOCK_VALUE} BETWEEN 1 AND
            coalesce((to_jsonb(products)->'catalog_metadata'->>'low_stock_threshold')::bigint,5)) AS low_stock,
        count(*) FILTER (WHERE {STOCK_VALUE}=0) AS out_of_stock
        FROM public.products""").fetchone()


@router.get('/products/{product_id}', response_model=ProductDetail, response_model_exclude_unset=True,
            dependencies=[PRODUCT_READ],
            description='Read one product. Requires super_admin or supervisor; payment_admin is denied.')
def product(product_id: ID, db: DB):
    row = db.execute('SELECT ' + CATALOG_PRODUCT_COLUMNS +
                     ", to_jsonb(products)->>'catalog_revision' AS catalog_revision"
                     ' FROM public.products WHERE product_id=%s', (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    if row['catalog_revision'] is None:
        row.pop('catalog_revision')
    return row


@router.post('/products', response_model=ProductDetail, status_code=201,
             dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def create_product(payload: ProductInput, actor=Depends(auth.get_current_user)):
    try:
        with account_connection() as db:
            audit_context(db, actor['user_id'], 'Created product')
            return db.execute('INSERT INTO public.products (stock_code, description, unit_price)'
                              ' VALUES (%s, %s, %s) RETURNING ' + product_mutation_columns(db),
                              (payload.stock_code, payload.description, payload.current_price)).fetchone()
    except UniqueViolation as exc:
        if exc.diag.constraint_name != 'products_stock_code_key':
            raise
        raise HTTPException(409, 'Stock code already exists.') from exc


def update_product_row(product_id, expected_revision, assignments, values, actor, reason):
    with account_connection() as db:
        audit_context(db, actor, reason)
        row = db.execute('UPDATE public.products SET ' + assignments +
                         ', catalog_revision=catalog_revision+1'
                         ' WHERE product_id=%s AND catalog_revision::text=%s RETURNING ' +
                         product_mutation_columns(db), (*values, product_id, expected_revision)).fetchone()
        if row is not None:
            return row
        if db.execute('SELECT product_id FROM public.products WHERE product_id=%s',
                      (product_id,)).fetchone() is None:
            raise HTTPException(404, 'Product not found.')
        raise HTTPException(412, 'Product changed. Reload before retrying.')


@router.patch('/products/{product_id}', response_model=ProductDetail,
              dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def edit_product(product_id: ID, payload: ProductEdit, actor=Depends(auth.get_current_user)):
    try:
        return update_product_row(product_id, payload.expected_revision,
                                  'stock_code=%s, description=%s, unit_price=%s',
                                  (payload.stock_code, payload.description, payload.current_price), actor['user_id'], 'Edited product')
    except CheckViolation as exc:
        if exc.diag.constraint_name != 'products_valid_promotion':
            raise
        raise HTTPException(422, 'Update or remove the promotion before changing this price.') from exc
    except UniqueViolation as exc:
        if exc.diag.constraint_name != 'products_stock_code_key':
            raise
        raise HTTPException(409, 'Stock code already exists.') from exc

@router.patch('/products/{product_id}/status', response_model=ProductDetail,
              dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def set_product_status(product_id: ID, payload: ProductStatus, actor=Depends(auth.get_current_user)):
    return update_product_row(product_id, payload.expected_revision, 'is_active=%s', (payload.is_active,), actor['user_id'], 'Changed catalog status')


@router.get('/catalog/products', response_model=Page[StockProduct], dependencies=[CATALOG_READ],
            description='Authenticated read-only catalog with stock when inventory tracking is configured.')
def catalog_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                     available_only: bool = False):
    return listing(db, 'products', CATALOG_PRODUCT_COLUMNS, ('stock_code', 'description'), search, page, page_size,
                   images_first=True, available_only=True)


@router.get('/catalog/products/{product_id}', response_model=StockProduct, dependencies=[CATALOG_READ],
            description='Read one catalog product. Does not expose customer, invoice or credential data.')
def catalog_product(product_id: ID, db: DB):
    row = db.execute('SELECT ' + CATALOG_PRODUCT_COLUMNS +
                     ' FROM public.products WHERE product_id=%s AND ' + CATALOG_AVAILABLE,
                     (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    return row


@public_catalog.get('/products', response_model=Page[StockProduct])
def public_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                    available_only: bool = False):
    return catalog_products(db, page, page_size, search, available_only)


@public_catalog.get('/products/{product_id}', response_model=StockProduct)
def public_product(product_id: ID, db: DB):
    return catalog_product(product_id, db)


class StockAdjustment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_quantity: int = Field(strict=True, ge=0)
    stock_quantity: int = Field(strict=True, ge=0, le=1_000_000_000)


class StockLevel(BaseModel):
    stock_quantity: int


INVENTORY_LEDGER_FIELDS = {
    'inventory_version':'bigint', 'inventory_manual_reserved':'bigint', 'inventory_order_reserved':'bigint',
    'inventory_incoming':'bigint', 'inventory_expected_date':'text', 'inventory_discontinued':'boolean',
    'inventory_supplier':'text', 'inventory_reference':'text',
}
INVENTORY_COLUMNS = STOCK_PRODUCT_COLUMNS + ''.join(
    f", (to_jsonb(products)->>'{name}')::{kind} AS {name}" for name,kind in INVENTORY_LEDGER_FIELDS.items())


class InventoryProduct(StockProduct):
    inventory_version: int | None = None
    inventory_manual_reserved: int | None = None
    inventory_order_reserved: int | None = None
    inventory_incoming: int | None = None
    inventory_expected_date: str | None = None
    inventory_discontinued: bool | None = None
    inventory_supplier: str | None = None
    inventory_reference: str | None = None


@router.get('/inventory', response_model=Page[InventoryProduct], dependencies=[SUPER_ADMIN])
def inventory(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
              low_stock: bool = False, sort: Literal['description', 'stock_quantity'] | None = None,
              direction: DIRECTION = 'asc'):
    return listing(db, 'products', INVENTORY_COLUMNS, ('stock_code', 'description'),
                   search, page, page_size, low_stock=low_stock,
                   sort_expression=sql.Identifier(sort) if sort else None, direction=direction)



@router.post('/inventory/{product_id}/operations', response_model=InventoryOperationResult,
             dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def inventory_operation(product_id: ID, operation: InventoryOperation, actor=Depends(auth.get_current_user)):
    return save_operation(product_id, operation, actor)


@router.get('/inventory/{product_id}/history', dependencies=[SUPER_ADMIN])
def inventory_history(product_id: ID, db: DB, page: PAGE = 1, page_size: SIZE = 20):
    if not db.execute("SELECT to_regclass('public.inventory_adjustments') IS NOT NULL AS ready").fetchone()['ready']:
        raise HTTPException(503, 'Inventory history is not configured.')
    total = db.execute('SELECT count(*) AS total FROM public.inventory_adjustments WHERE product_id=%s',
                       (product_id,)).fetchone()['total']
    items = db.execute('''SELECT adjustment_id,changed_at,operation,previous_quantity,new_quantity,
                          previous_operational_status,new_operational_status
        FROM public.inventory_adjustments WHERE product_id=%s
        ORDER BY changed_at DESC,adjustment_id DESC LIMIT %s OFFSET %s''',
        (product_id,page_size,(page-1)*page_size)).fetchall()
    return {'items':items,'total':total,'page':page,'page_size':page_size}


@router.patch('/inventory/{product_id}', response_model=StockLevel,
              dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def adjust_stock(product_id: ID, adjustment: StockAdjustment, actor=Depends(auth.get_current_user)):
    try:
        with account_connection() as db:
            audit_context(db, actor['user_id'], 'Adjusted stock')
            row = db.execute('''UPDATE public.products SET stock_quantity=%s
                WHERE product_id=%s AND stock_quantity=%s RETURNING stock_quantity''',
                (adjustment.stock_quantity, product_id, adjustment.expected_quantity)).fetchone()
    except UndefinedColumn as exc:
        raise HTTPException(503, 'Inventory tracking is not configured.') from exc
    if row is None:
        raise HTTPException(409, 'Stock changed. Reload the product and try again.')
    return row


@router.get('/customers', response_model=Page[Customer], dependencies=[CUSTOMER_STAFF])
def customers(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
              country: Annotated[str | None, Query(max_length=100)] = None,
              sort: CUSTOMER_SORT | None = None, direction: DIRECTION = 'asc'):
    conditions = [('lower(country)=lower(%s)', country.strip())] if country and country.strip() else ()
    return listing(db, 'customers', CUSTOMER_COLUMNS, ('source_customer_id','first_name','last_name','email'), search, page, page_size,
                   conditions=conditions, sort_expression=sql.Identifier(sort) if sort else None,
                   direction=direction)


@router.get('/customers/{customer_id}', response_model=CustomerDetail, dependencies=[CUSTOMER_STAFF])
def customer(customer_id: ID, db: DB):
    row = db.execute('SELECT ' + CUSTOMER_DETAILS + ', ' + CUSTOMER_REVISION +
                     ' FROM public.customers WHERE customer_id=%s', (customer_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Customer not found.')
    return row


@router.get('/my/customer', response_model=CustomerDetail | None,
            dependencies=[Depends(auth.same_origin)])
def my_customer(db: DB, user=Depends(auth.require_roles('customer'))):
    return db.execute('SELECT ' + CUSTOMER_DETAILS +
                      ' FROM public.customers WHERE user_id=%s', (user['user_id'],)).fetchone()


@router.post('/customers', response_model=CustomerDetail, status_code=201,
             dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def create_customer(payload: CustomerCreate, actor=Depends(auth.get_current_user)):
    values = tuple(getattr(payload, key) for key in CUSTOMER_EDIT_FIELDS)
    try:
        with account_connection() as db:
            set_activity_actor(db, actor)
            row = db.execute('''INSERT INTO public.customers
                (source_customer_id,first_name,last_name,email,phone,country,city,address)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING ''' + CUSTOMER_DETAILS + ', customer_revision::text AS customer_revision',
                (payload.original_customer_id, *values)).fetchone()
    except UniqueViolation as exc:
        if exc.diag.constraint_name != 'customers_source_customer_id_key':
            raise
        raise HTTPException(409, 'Customer source ID already exists.') from exc
    return row


@router.patch('/customers/{customer_id}', response_model=CustomerDetail,
              dependencies=[SUPER_ADMIN, Depends(auth.same_origin)])
def edit_customer(customer_id: ID, payload: CustomerEdit, actor=Depends(auth.get_current_user)):
    values = tuple(getattr(payload, key) for key in CUSTOMER_EDIT_FIELDS)
    with account_connection() as db:
        set_activity_actor(db, actor)
        row = db.execute('''UPDATE public.customers SET first_name=%s,last_name=%s,email=%s,
            phone=%s,country=%s,city=%s,address=%s,customer_revision=customer_revision+1
            WHERE customer_id=%s AND customer_revision::text=%s
            RETURNING ''' + CUSTOMER_DETAILS + ', customer_revision::text AS customer_revision',
            (*values, customer_id, payload.expected_revision)).fetchone()
        if row is not None:
            return row
        if db.execute('SELECT customer_id FROM public.customers WHERE customer_id=%s',
                      (customer_id,)).fetchone() is None:
            raise HTTPException(404, 'Customer not found.')
        raise HTTPException(412, 'Customer changed. Reload before retrying.')


@router.get('/customers/{customer_id}/history', response_model=CustomerHistory,
            dependencies=[CUSTOMER_STAFF])
def customer_history(customer_id: ID, db: DB, order_page: PAGE = 1, invoice_page: PAGE = 1,
                     page_size: SIZE = 12):
    owner = db.execute('SELECT user_id FROM public.customers WHERE customer_id=%s',
                       (customer_id,)).fetchone()
    if owner is None:
        raise HTTPException(404, 'Customer not found.')
    summary = dict(order_count=0, recorded_order_value=Decimal('0.00'), last_order_at=None)
    orders = []
    if owner['user_id'] is not None:
        from .orders import kosovo_columns
        native = kosovo_columns(db)
        currency = 'currency' if native else "'GBP'::text"
        amounts = db.execute(f'''SELECT {currency} AS currency,count(*) AS orders,
            sum(total) AS value,max(created_at) AS last_order FROM public.customer_orders
            WHERE user_id=%s GROUP BY 1''',(owner['user_id'],)).fetchall()
        summary = dict(order_count=sum(row['orders'] for row in amounts),
            recorded_order_value=next((row['value'] for row in amounts if row['currency']=='GBP'),Decimal(0)),
            order_values_by_currency={row['currency']:row['value'] for row in amounts},
            last_order_at=max((row['last_order'] for row in amounts),default=None))
        orders = db.execute(f'''SELECT order_id,created_at,total,status,payment_method,items,{currency} AS currency FROM public.customer_orders
            WHERE user_id=%s ORDER BY created_at DESC,order_id DESC LIMIT %s OFFSET %s''',
            (owner['user_id'], page_size, (order_page-1)*page_size)).fetchall()
    invoice_total = db.execute('SELECT count(*) AS total FROM public.invoices WHERE customer_id=%s AND invoice_no NOT LIKE %s AND invoice_no NOT LIKE %s',
                               (customer_id, 'WEB-%', 'RMS-ORDER-%')).fetchone()['total']
    invoices = db.execute('''SELECT invoice_id,invoice_no,invoice_date,
        coalesce((SELECT sum(quantity*unit_price) FROM public.invoice_items
                  WHERE invoice_items.invoice_id=invoices.invoice_id),0) AS total
        FROM public.invoices WHERE customer_id=%s AND invoice_no NOT LIKE %s AND invoice_no NOT LIKE %s ORDER BY invoice_date DESC,invoice_id DESC
        LIMIT %s OFFSET %s''', (customer_id, 'WEB-%', 'RMS-ORDER-%', page_size, (invoice_page-1)*page_size)).fetchall()
    return dict(**summary,
                orders=dict(items=[dict(row, order_id=str(row['order_id'])) for row in orders],
                            total=summary['order_count'], page=order_page, page_size=page_size),
                invoices=dict(items=invoices, total=invoice_total, page=invoice_page, page_size=page_size))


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
    conditions = [*conditions,('invoice_no NOT LIKE %s','WEB-%'),('invoice_no NOT LIKE %s','RMS-ORDER-%')]
    if sort == 'total':
        ordering = sql.SQL('coalesce((SELECT sum(quantity*unit_price) FROM public.invoice_items'
                           ' WHERE invoice_items.invoice_id=invoices.invoice_id), 0)')
    else:
        ordering = sql.Identifier(sort) if sort else None
    result = listing(db, 'invoices', 'invoice_id,invoice_no,invoice_date,customer_id',
                     ('invoice_no',), search, page, page_size, conditions=conditions,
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
    row = db.execute('SELECT invoice_id,invoice_no,invoice_date,customer_id FROM public.invoices WHERE invoice_id=%s AND invoice_no NOT LIKE %s AND invoice_no NOT LIKE %s', (invoice_id,'WEB-%','RMS-ORDER-%')).fetchone()
    if row is None:
        raise HTTPException(404, 'Invoice not found.')
    attach_customers(db, [row], restricted=user['role'] == 'payment_admin')
    lines = db.execute('''SELECT l.invoice_item_id,l.quantity,l.unit_price,
        p.product_id,p.stock_code,p.description,p.unit_price AS current_price,p.is_active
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
    where += ' AND i.invoice_no NOT LIKE %s AND i.invoice_no NOT LIKE %s'
    params = [user['user_id'],'WEB-%','RMS-ORDER-%']
    if search and search.strip():
        where += " AND i.invoice_no ILIKE %s ESCAPE '!'"
        params.append(pattern(search))
    total = db.execute('SELECT count(*) AS total FROM public.invoices i' + where, params).fetchone()['total']
    rows = db.execute('SELECT i.invoice_id,i.invoice_no,i.invoice_date,i.customer_id FROM public.invoices i'
                      + where + ' ORDER BY i.invoice_id LIMIT %s OFFSET %s', [*params,page_size,(page-1)*page_size]).fetchall()
    attach_customers(db, rows)
    ids = [r['invoice_id'] for r in rows]
    totals = db.execute('''SELECT invoice_id,sum(quantity*unit_price) AS total FROM public.invoice_items
        WHERE invoice_id=ANY(%s) GROUP BY invoice_id''', (ids,)).fetchall() if ids else []
    mapping = {r['invoice_id']:r['total'] for r in totals}
    for row in rows:
        row['total'] = mapping.get(row['invoice_id'],Decimal('0.00'))
    return dict(items=rows,total=total,page=page,page_size=page_size)
