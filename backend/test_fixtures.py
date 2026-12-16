"""Test-only SQL adapter and deterministic fixtures, entirely in memory.

This adapter is not PostgreSQL emulation. PostgreSQL syntax/schema checks remain
in test_schema_mapping; this fixture exercises API behavior without live data.
"""
from decimal import Decimal
import re
import sqlite3


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class FixtureDB:
    def __init__(self, *, include_invoices=True, inventory=False):
        self.inventory = inventory
        self.connection = sqlite3.connect(':memory:', check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.create_function(
            'regexp_replace', 4,
            lambda value, pattern, replacement, flags: (
                None if value is None else
                re.sub(pattern.replace('[[:space:]]', r'\s'), replacement, value, count=0 if 'g' in flags else 1)
            ),
        )
        self.connection.executescript("""
            CREATE TABLE products(product_id INTEGER,stock_code TEXT,description TEXT,unit_price NUMERIC,is_active BOOLEAN);
            CREATE TABLE customers(customer_id INTEGER,source_customer_id TEXT,first_name TEXT,last_name TEXT,email TEXT,phone TEXT,country TEXT,user_id INTEGER);
            CREATE TABLE invoices(invoice_id INTEGER,invoice_no TEXT,invoice_date TEXT,customer_id INTEGER);
            CREATE TABLE invoice_items(invoice_item_id INTEGER,invoice_id INTEGER,product_id INTEGER,quantity INTEGER,unit_price NUMERIC);
        """)
        products = [(1,'PADS','PADS',0,False),(2,'10123G',None,9,False),
                    (3,'HEART','WHITE HANGING HEART',9,True)]
        products += [(i,'SKU'+str(i),'Fixture product',9,True) for i in range(4,161)]
        self.connection.executemany('INSERT INTO products VALUES (?,?,?,?,?)', products)
        if inventory:
            self.connection.executescript("""
                ALTER TABLE products ADD COLUMN stock_quantity INTEGER;
                ALTER TABLE products ADD COLUMN stock_updated_at TEXT;
                ALTER TABLE products ADD COLUMN inventory_manual_reserved INTEGER DEFAULT 0;
                ALTER TABLE products ADD COLUMN inventory_order_reserved INTEGER DEFAULT 0;
                ALTER TABLE products ADD COLUMN inventory_incoming INTEGER DEFAULT 0;
                ALTER TABLE products ADD COLUMN inventory_expected_date TEXT;
                ALTER TABLE products ADD COLUMN inventory_supplier TEXT;
                ALTER TABLE products ADD COLUMN inventory_reference TEXT;
                ALTER TABLE products ADD COLUMN inventory_notes TEXT;
                ALTER TABLE products ADD COLUMN inventory_discontinued INTEGER DEFAULT 0;
                ALTER TABLE products ADD COLUMN inventory_version INTEGER DEFAULT 0;
                UPDATE products SET stock_quantity=CASE product_id
                    WHEN 3 THEN 0 WHEN 4 THEN 1 WHEN 5 THEN 5 WHEN 6 THEN 6 END;
                CREATE TABLE inventory_adjustments(
                    adjustment_id INTEGER PRIMARY KEY, product_id INTEGER, description TEXT, stock_code TEXT,
                    previous_quantity INTEGER, new_quantity INTEGER, administrator_id INTEGER, administrator TEXT,
                    changed_at TEXT DEFAULT '2026-01-01T00:00:00Z', reason TEXT
                );
                CREATE TRIGGER stamp_stock_update AFTER UPDATE OF stock_quantity ON products
                WHEN OLD.stock_quantity <> NEW.stock_quantity BEGIN
                    UPDATE products SET stock_updated_at='2026-01-01T00:00:00Z' WHERE product_id=NEW.product_id;
                END;
            """)
        self.connection.executemany('INSERT INTO customers VALUES (?,?,?,?,?,?,?,?)', [
            (1,'17850',None,None,None,None,'UK',None),
            (2,'12431',None,None,None,None,None,None),
            (3,'00123',None,None,None,None,'UK',None)])
        self.connection.executemany('INSERT INTO invoices VALUES (?,?,?,?)', [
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
        self.connection.commit()
        self.connection.execute('PRAGMA query_only=ON')

    def snapshot(self): return self.connection.serialize()
    def close(self): self.connection.close()

    def execute(self, query, params=()):
        query = query if isinstance(query, str) else query.as_string()
        if not query.lstrip().upper().startswith('SELECT '):
            raise AssertionError('Fixture accepts SELECT only')
        query = query.replace('"public".', '').replace('public.', '').replace(' ILIKE ', ' LIKE ')
        query = query.replace("(to_jsonb(products)->>'stock_quantity')::bigint",
                              'stock_quantity' if self.inventory else 'NULL')
        query = query.replace("(to_jsonb(products)->>'stock_updated_at')::timestamptz",
                              'stock_updated_at' if self.inventory else 'NULL')
        query = query.replace("to_regclass('inventory_adjustments') IS NOT NULL",
                              '1' if self.inventory else '0')
        if 'FROM pg_roles r CROSS JOIN pg_attribute' in query:
            return Rows([{'stock_writes_available': self.inventory}])
        query = re.sub(r"\(to_jsonb\(products\)->>'(inventory_\w+)'\)::\w+",
                       r'\1' if self.inventory else 'NULL', query)
        # Legacy audit records have no operation or status metadata.
        query = re.sub(r"to_jsonb\(inventory_adjustments\)->>?'\w+'", 'NULL', query)
        query = re.sub(r"to_jsonb\((?:i|invoices)\)->>'payment_status'", 'NULL', query)
        query = query.replace("to_jsonb(l)->>'sale_description'", "NULL")
        query = query.replace('strpos(', 'instr(')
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
                value = next(parameters)
                values.append(float(value) if isinstance(value, Decimal) else value)
        cursor = self.connection.execute(''.join(parts), values)
        result = []
        for raw in cursor.fetchall():
            row = dict(raw)
            for key in ('unit_price','current_price','total'):
                if key in row and row[key] is not None and (key != 'total' or 'sum(' in query.lower()):
                    row[key] = Decimal(str(row[key]))
            if 'is_active' in row: row['is_active'] = bool(row['is_active'])
            result.append(row)
        return Rows(result)
