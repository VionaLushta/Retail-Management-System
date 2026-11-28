from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from psycopg import Connection, sql

from .database import get_connection
from .schemas import AuthUser, Customer, Invoice, InvoiceDetail, Page, Product
from .auth import check_same_origin, get_current_user, require_permission

def validate_query(request: Request):
    allowed = {
        '/api/products': {'sort', 'direction', 'status'},
        '/api/customers': {'sort', 'direction'},
        '/api/invoices': {'sort', 'direction'},
        '/api/auth/accounts': {'sort', 'direction', 'status', 'role'},
        '/api/finance/report': {'start', 'end', 'group'},
        '/api/finance/expenses': {'status'},
    }.get(request.url.path, set())
    if not request.path_params:
        allowed = allowed | {'page', 'page_size', 'search'}
    keys = list(request.query_params.keys())
    if set(keys) - allowed or any(len(request.query_params.getlist(k)) != 1 for k in keys):
        raise HTTPException(422, 'Unexpected or repeated query parameters.')


router = APIRouter(prefix='/api', dependencies=[Depends(get_current_user), Depends(validate_query)])
public_catalog = APIRouter(prefix='/api/public', dependencies=[Depends(validate_query)])
PRODUCT_READ = Depends(require_permission('products:read'))
CATALOG_READ = Depends(require_permission('catalog:read'))
CUSTOMER_STAFF = Depends(require_permission('customers:read'))
DB = Annotated[Connection, Depends(get_connection)]
ID = Annotated[int, Path(ge=1, le=9223372036854775807)]
PAGE = Annotated[int, Query(ge=1, le=1000000)]
SIZE = Annotated[int, Query(ge=1, le=100)]
SEARCH = Annotated[str | None, Query(max_length=200)]
DIRECTION = Literal['asc', 'desc']
STATUS = Literal['all', 'active', 'inactive']
INVOICE_TOTAL = """COALESCE((SELECT sum(l.quantity*l.unit_price) FROM public.invoice_items l
    WHERE l.invoice_id=invoices.invoice_id), 0) AS total"""
PRODUCT_COLUMNS = 'product_id,stock_code,description,unit_price AS current_price,is_active'
CUSTOMER_COLUMNS = 'customer_id,source_customer_id AS original_customer_id,first_name,last_name,email,phone,country'
TEAM_COLUMNS = 'user_id,first_name,last_name,email,role,is_active'


def pattern(search):
    # Search is a literal substring: user '%'/'_' never become wildcard syntax.
    return '%' + search.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'


def listing(db, table, columns, search_columns, search, page, page_size, *,
            sort=None, direction='asc', filters=None):
    conditions, params = [], []
    if search and search.strip():
        conditions.append(sql.SQL('({})').format(sql.SQL(' OR ').join(
            sql.SQL("CAST({} AS text) ILIKE %s ESCAPE '!'").format(sql.Identifier(c)) for c in search_columns)))
        params = [pattern(search)] * len(search_columns)
    for column, value in (filters or {}).items():
        conditions.append(sql.SQL('{}=%s').format(sql.Identifier(column)))
        params.append(value)
    where = sql.SQL(' WHERE ') + sql.SQL(' AND ').join(conditions) if conditions else sql.SQL('')
    table_sql = sql.Identifier('public', table)
    total = db.execute(sql.SQL('SELECT count(*) AS total FROM {}').format(table_sql) + where, params).fetchone()['total']
    query = sql.SQL('SELECT {} FROM {}').format(sql.SQL(columns), table_sql) + where
    primary = sql.Identifier(table[:-1] + '_id')
    ordering = primary
    if sort:
        ordering = sql.SQL('{} {} NULLS LAST, {}').format(
            sql.Identifier(sort), sql.SQL('DESC' if direction == 'desc' else 'ASC'), primary)
    query += sql.SQL(' ORDER BY {} LIMIT %s OFFSET %s').format(ordering)
    rows = db.execute(query, [*params, page_size, (page-1)*page_size]).fetchall()
    return dict(items=rows, total=total, page=page, page_size=page_size)


@router.get('/auth/accounts', tags=['accounts'], response_model=Page[AuthUser],
            dependencies=[Depends(check_same_origin), Depends(require_permission('users:read'))])
def team_accounts(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
                  sort: Literal['first_name', 'email', 'role', 'is_active'] | None = None,
                  direction: DIRECTION = 'asc', status: STATUS = 'all',
                  role: Literal['super_admin', 'supervisor', 'payment_admin', 'customer'] | None = None):
    filters = {} if status == 'all' else {'is_active': status == 'active'}
    if role:
        filters['role'] = role
    return listing(db, 'users', TEAM_COLUMNS, ('first_name', 'last_name', 'email'),
                   search, page, page_size, sort=sort, direction=direction, filters=filters)


@router.get('/products', response_model=Page[Product], dependencies=[PRODUCT_READ],
            description='Read products. Requires super_admin or supervisor; payment_admin is denied.')
def products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
             sort: Literal['description', 'stock_code', 'current_price'] | None = None,
             direction: DIRECTION = 'asc', status: STATUS = 'all'):
    filters = {} if status == 'all' else {'is_active': status == 'active'}
    return listing(db, 'products', PRODUCT_COLUMNS, ('stock_code', 'description'), search, page, page_size,
                   sort=sort, direction=direction, filters=filters)


@router.get('/products/{product_id}', response_model=Product, dependencies=[PRODUCT_READ],
            description='Read one product. Requires super_admin or supervisor; payment_admin is denied.')
def product(product_id: ID, db: DB):
    row = db.execute('SELECT ' + PRODUCT_COLUMNS + ' FROM public.products WHERE product_id=%s', (product_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found.')
    return row


@router.get('/catalog/products', response_model=Page[Product], dependencies=[CATALOG_READ],
            description='Authenticated read-only catalog for customer, supervisor and super_admin. Historical records; no inventory or product-origin claims.')
def catalog_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None):
    return listing(db, 'products', PRODUCT_COLUMNS, ('stock_code', 'description'), search, page, page_size)


@router.get('/catalog/products/{product_id}', response_model=Product, dependencies=[CATALOG_READ],
            description='Read one catalog product. Does not expose customer, invoice or credential data.')
def catalog_product(product_id: ID, db: DB):
    return product(product_id, db)


@public_catalog.get('/products', response_model=Page[Product])
def public_products(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None):
    return catalog_products(db, page, page_size, search)


@public_catalog.get('/products/{product_id}', response_model=Product)
def public_product(product_id: ID, db: DB):
    return catalog_product(product_id, db)


@router.get('/customers', response_model=Page[Customer], dependencies=[CUSTOMER_STAFF])
def customers(db: DB, page: PAGE = 1, page_size: SIZE = 20, search: SEARCH = None,
              sort: Literal['first_name', 'original_customer_id', 'country'] | None = None,
              direction: DIRECTION = 'asc'):
    return listing(db, 'customers', CUSTOMER_COLUMNS, ('source_customer_id',), search, page, page_size,
                   sort=sort, direction=direction)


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
             sort: Literal['invoice_no', 'invoice_date', 'total'] | None = None, direction: DIRECTION = 'asc',
             user=Depends(require_permission('invoices:read'))):
    columns = 'invoice_id,invoice_no,invoice_date,customer_id'
    if sort == 'total':
        columns += ',' + INVOICE_TOTAL
    result = listing(db, 'invoices', columns, ('invoice_no',), search, page, page_size,
                     sort=sort, direction=direction)
    attach_customers(db, result['items'], restricted=user['role'] == 'payment_admin')
    if sort == 'total':
        return result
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
    row = db.execute('SELECT invoice_id,invoice_no,invoice_date,customer_id FROM public.invoices WHERE invoice_id=%s', (invoice_id,)).fetchone()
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
    params = [user['user_id']]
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
