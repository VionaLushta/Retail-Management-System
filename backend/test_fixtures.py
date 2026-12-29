"""Test-only SQL adapter and deterministic fixtures, entirely in memory.

This adapter is not PostgreSQL emulation. PostgreSQL syntax/schema checks remain
in test_schema_mapping; this fixture exercises API behavior without live data.
"""
from decimal import Decimal
import json
import re
import sqlite3


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class FixtureDB:
    def __init__(self, *, include_invoices=True, writable_catalog=False, writable_customers=False):
        self.connection = sqlite3.connect(':memory:', check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.create_function(
            'regexp_replace', 4,
            lambda value, pattern, replacement, flags: (
                None if value is None else
                re.sub(pattern.replace('[[:space:]]', r'\s'), replacement, value, count=0 if 'g' in flags else 1)
            ),
        )
        self.connection.create_function('to_char', 2, lambda value, _: value[:7])
        self.connection.executescript("""
            CREATE TABLE products(product_id INTEGER PRIMARY KEY,stock_code TEXT,description TEXT,unit_price NUMERIC,is_active BOOLEAN DEFAULT FALSE);
            CREATE TABLE customers(customer_id INTEGER PRIMARY KEY,source_customer_id TEXT UNIQUE,first_name TEXT,last_name TEXT,email TEXT,phone TEXT,country TEXT,user_id INTEGER,city TEXT,address TEXT);
            CREATE TABLE customer_orders(order_id INTEGER PRIMARY KEY,user_id INTEGER,created_at TEXT,total NUMERIC,
                status TEXT DEFAULT 'pending',payment_method TEXT DEFAULT 'cash',items TEXT DEFAULT '[]');
            CREATE TABLE invoices(invoice_id INTEGER,invoice_no TEXT,invoice_date TEXT,customer_id INTEGER,country TEXT);
            CREATE TABLE invoice_items(invoice_item_id INTEGER,invoice_id INTEGER,product_id INTEGER,quantity INTEGER,unit_price NUMERIC);
        """)
        products = [(1,'PADS','PADS',0,False),(2,'10123G',None,9,False),
                    (3,'HEART','WHITE HANGING HEART',9,True)]
        products += [(i,'SKU'+str(i),'Fixture product',9,True) for i in range(4,161)]
        self.connection.executemany('INSERT INTO products VALUES (?,?,?,?,?)', products)
        self.connection.executemany('INSERT INTO customers (customer_id,source_customer_id,first_name,last_name,email,phone,country,user_id) VALUES (?,?,?,?,?,?,?,?)', [
            (1,'17850',None,None,None,None,'UK',None),
            (2,'12431',None,None,None,None,None,None),
            (3,'00123',None,None,None,None,'UK',None)])
        self.connection.executemany('INSERT INTO invoices (invoice_id,invoice_no,invoice_date,customer_id) VALUES (?,?,?,?)', [
            (1,'536365','2010-12-01T08:26:00',1),
            (2,'C536379','2010-12-01T09:00:00',1),
            (3,'536414','2010-12-01T10:00:00',None),
            (4,'536409','2010-12-01T11:00:00',2),
            (5,'EXTRA-1','2010-12-01T12:00:00',None),
            (6,'EXTRA-2','2010-12-01T13:00:00',None)] if include_invoices else [])
        lines = [(1,1,3,1,'139.12'),(2,2,3,-1,'27.50'),(3,3,1,1,'0')]
        # 54 distinct occurrences and four repeats, with a signed exact total.
        for i, product in enumerate(list(range(4,58)) + list(range(4,8)), start=4):
            lines.append((i,4,product,1,'15.28' if i==57 else '4.00'))
        self.connection.executemany('INSERT INTO invoice_items VALUES (?,?,?,?,?)', lines if include_invoices else [])
        self.writable_catalog = writable_catalog
        if writable_catalog:
            self.connection.executescript('''
                CREATE UNIQUE INDEX products_stock_code_key ON products(stock_code);
                ALTER TABLE products ADD COLUMN catalog_revision INTEGER NOT NULL DEFAULT 0;
                ALTER TABLE products ADD COLUMN stock_quantity INTEGER NOT NULL DEFAULT 0;
                UPDATE products SET stock_quantity=6 WHERE product_id=3;
            ''')
        self.writable_customers = writable_customers
        if writable_customers:
            self.connection.executescript("""
                ALTER TABLE customers ADD COLUMN customer_revision INTEGER NOT NULL DEFAULT 0;
                UPDATE customers SET user_id=17 WHERE customer_id=2;
                INSERT INTO customer_orders(order_id,user_id,created_at,total,status,payment_method,items) VALUES
                    (8,17,'2026-11-01T12:00:00',12.50,'delivered','cash','[{"product_id":3,"stock_code":"HEART","description":"WHITE HANGING HEART","quantity":2,"unit_price":"6.25"}]'),
                    (9,17,'2026-11-02T12:00:00',7.25,'pending','card','[{"product_id":4,"stock_code":"SKU4","description":"Fixture product","quantity":1,"unit_price":"7.25"}]'),
                    (10,99,'2026-11-03T12:00:00',100,'cancelled','cash','[]');
            """)
        self.connection.commit()
        if not (writable_catalog or writable_customers):
            self.connection.execute('PRAGMA query_only=ON')

    def snapshot(self): return self.connection.serialize()
    def close(self): self.connection.close()

    def execute(self, query, params=()):
        query = query if isinstance(query, str) else query.as_string()
        command = ' '.join(query.upper().split())
        catalog_write = self.writable_catalog and command.startswith(
            ('INSERT INTO PUBLIC.PRODUCTS ', 'UPDATE PUBLIC.PRODUCTS '))
        customer_write = self.writable_customers and command.startswith(
            ('INSERT INTO PUBLIC.CUSTOMERS ', 'UPDATE PUBLIC.CUSTOMERS '))
        if not (command.startswith('SELECT ') or catalog_write or customer_write):
            raise AssertionError('Fixture accepts SELECT and explicitly enabled mutations only')
        if "FROM PG_ATTRIBUTE" in command and "ATTNAME='CURRENCY'" in command:
            return Rows([{"present":False}])
        if "FROM PG_ATTRIBUTE" in command and "PUBLIC.PRODUCTS" in command:
            return Rows([{'attname': 'stock_quantity'}] if self.writable_catalog else [])
        if command.startswith("SELECT SET_CONFIG("):
            return self.connection.execute('SELECT 1')
        query = query.replace('"public".', '').replace('public.', '').replace(' ILIKE ', ' LIKE ')
        # Translate the stock-only catalog projection used by this fixture.
        from .routes import PRODUCT_MUTATION_FIELDS
        pairs = ', '.join(f"'{name}', {'stock_quantity' if name=='stock_quantity' else 'NULL'}"
                          for name in PRODUCT_MUTATION_FIELDS)
        query = query.replace(f'jsonb_build_object({pairs})', 'to_jsonb(products)')
        from .pricing import EFFECTIVE_PRICE, PROMOTION_PROJECTION, REGULAR_PRICE
        if catalog_write:
            query = query.replace('(stock_quantity::text)::bigint', 'stock_quantity')
            query = query.replace('catalog_metadata AS catalog_metadata', 'NULL AS catalog_metadata')
        query = query.replace(EFFECTIVE_PRICE, 'unit_price')
        query = query.replace(PROMOTION_PROJECTION, 'unit_price AS regular_price, NULL AS sale_ends_at')
        query = query.replace(REGULAR_PRICE, 'unit_price')
        query = query.replace("(to_jsonb(products)->'catalog_metadata'->>'featured')::boolean", 'NULL')
        query = query.replace("(to_jsonb(products)->'catalog_metadata'->>'low_stock_threshold')::bigint", 'NULL')
        query = query.replace("to_jsonb(products)->'catalog_metadata'", 'NULL')
        query = query.replace("(NULL->>'low_stock_threshold')::bigint", 'NULL')
        stock = 'stock_quantity' if self.writable_catalog else 'NULL'
        revision = 'CAST(catalog_revision AS TEXT)' if self.writable_catalog else 'NULL'
        query = query.replace("(to_jsonb(products)->>'stock_quantity')::bigint", stock)
        query = query.replace("to_jsonb(products)->>'catalog_revision'", revision)
        query = query.replace('catalog_revision::text', revision)
        customer_revision = 'CAST(customer_revision AS TEXT)' if self.writable_customers else 'NULL'
        query = query.replace("to_jsonb(customers)->>'customer_revision'", customer_revision)
        query = query.replace('customer_revision::text', customer_revision)
        from .routes import INVENTORY_LEDGER_FIELDS
        for name, kind in INVENTORY_LEDGER_FIELDS.items():
            query = query.replace(f"(to_jsonb(products)->>'{name}')::{kind}", 'NULL')
        query = query.replace("'GBP'::text", "'GBP'")
        values = []
        # Expand PostgreSQL array parameters only in test SQL.
        parts = re.split(r'(=ANY\(%s\)|%s)', query)
        parameters = iter(params)
        for i, part in enumerate(parts):
            if part == '=ANY(%s)':
                array = next(parameters)
                parts[i] = ' IN (' + ','.join('?' for _ in array) + ')'
                values.extend(array)
            elif part == '%s':
                parts[i] = '?'
                values.append(next(parameters))
        cursor = self.connection.execute(''.join(parts), [str(v) if isinstance(v, Decimal) else v for v in values])
        result = []
        for raw in cursor.fetchall():
            row = dict(raw)
            if isinstance(row.get('items'), str):
                row['items'] = json.loads(row['items'])
            for key in ('unit_price','current_price','total'):
                if key in row and row[key] is not None and (key != 'total' or 'sum(' in query.lower()):
                    row[key] = Decimal(str(row[key]))
            if 'is_active' in row: row['is_active'] = bool(row['is_active'])
            result.append(row)
        return Rows(result)
