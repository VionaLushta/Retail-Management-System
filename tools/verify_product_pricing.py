"""Verify product pricing over real SQL on a disposable PostgreSQL cluster."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import Request
from fastapi.testclient import TestClient

from backend import auth, product_pricing, routes
from backend.database import get_connection
from backend.main import app
from backend.orders import available_products
from tools.verify_persistent_security import main


def verify(connect):
    migration = Path(__file__).resolve().parents[1] / 'database/migrations/013_product_pricing.sql'
    with connect() as db:
        db.execute("""
            CREATE ROLE retail_account_writer NOLOGIN;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY);
            CREATE TABLE public.products(product_id bigint PRIMARY KEY, stock_code text, description text,
                unit_price numeric(12,2), is_active boolean, stock_quantity bigint);
            CREATE TABLE public.invoice_items(product_id bigint REFERENCES products, unit_price numeric(12,2));
            INSERT INTO users VALUES (1),(2);
            INSERT INTO products VALUES (10,'AAA','Example',20,true,10),(11,'BBB','Example two',5,true,1);
            INSERT INTO invoice_items VALUES (10,18.50);
            GRANT SELECT ON products TO retail_account_writer;
        """)
        db.commit()
        db.execute(migration.with_name('008_product_catalog_management.sql').read_text())
        db.execute(migration.read_text())

    @contextmanager
    def writer():
        with connect() as db:
            db.execute('SET LOCAL ROLE retail_account_writer')
            yield db

    def reader():
        with connect() as db:
            yield db

    def user(request: Request):
        return {'user_id': 2, 'role': 'customer'} if request.headers.get('x-test-role') == 'customer' else {'user_id': 1, 'role': 'super_admin'}

    path = '/api/products/10/pricing'
    with patch.object(product_pricing, 'account_connection', writer), patch.dict(app.dependency_overrides, {
        auth.get_current_user: user, get_connection: reader,
    }), TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 52003)) as client:
        def put(revision, kind, value, **window):
            return client.put(path, json={'expected_revision': str(revision), 'regular_price': '20',
                'promotion': {'kind': kind, 'value': value, **window}, 'reason': 'Synthetic test'})
        def price():
            response = client.get('/api/public/products/10')
            assert response.status_code == 200, response.text
            return Decimal(response.json()['current_price'])
        assert client.get(path, headers={'x-test-role':'customer'}).status_code == 403
        assert put(0, 'percent', '20').status_code == 200
        assert price() == Decimal('16')
        with writer() as db:
            purchasable = available_products(db, [SimpleNamespace(product_id=10)], include_stock=True)
            assert purchasable[0]['unit_price'] == Decimal('16')
        assert put(0, 'fixed', '3').status_code == 412
        assert put(1, 'fixed', '3').status_code == 200
        assert price() == Decimal('17')
        expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        assert put(2, 'price', '12', ends_at=expired).status_code == 200
        assert price() == Decimal('20')
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        assert put(3, 'percent', '10', starts_at=future).status_code == 200
        assert price() == Decimal('20')
        assert put(4, 'fixed', '20').status_code == 422
        print('PASS: authorized write, quote parity, expiration, scheduling and stale revisions')
        bulk = {'products': [{'product_id': 10, 'expected_revision': '4'},
                             {'product_id': 11, 'expected_revision': '1'}],
                'percent': '10', 'reason': 'Synthetic bulk discount'}
        assert client.post('/api/products/pricing/bulk', json=bulk).status_code == 412
        assert price() == Decimal('20')
        bulk['products'][1]['expected_revision'] = '0'
        assert client.post('/api/products/pricing/bulk', json=bulk).json() == {'updated': 2}
        assert price() == Decimal('18')
        assert len(client.get(path).json()['history']) == 5
        saved = client.put(path, json={'expected_revision': '5', 'regular_price': '20',
            'details': {'stock_code': 'AAA-NEW', 'description': 'Updated description'},
            'metadata': {'name': 'New name', 'category': 'Home', 'visibility': 'active',
                         'scheduled_price': '22', 'price_starts_at': future}, 'reason': 'Schedule'})
        assert saved.status_code == 200, saved.text
        assert price() == Decimal('20')
        assert client.get('/api/public/products/10').json()['stock_code'] == 'AAA-NEW'
        assert client.get('/api/products', params={'category':'Home','min_price':'19'}).json()['total'] == 1
        archive = {'products':[{'product_id':10,'expected_revision':'6'}], 'action':'archived','reason':'Archive'}
        assert client.post('/api/products/pricing/bulk', json=archive).status_code == 200
        assert client.get('/api/public/products/10').status_code == 404
        assert client.get('/api/products', params={'catalog_status':'archived'}).json()['total'] == 1
        archive['action'] = 'active'
        archive['products'][0]['expected_revision'] = '7'
        assert client.post('/api/products/pricing/bulk', json=archive).status_code == 200
        assert price() == Decimal('20')
        category = {'selection_category':'Home','percent':'25','reason':'Category promotion'}
        assert client.post('/api/products/pricing/bulk', json=category).json() == {'updated': 1}
        assert price() == Decimal('15')
        disabled = client.put(path, json={'expected_revision': '9', 'regular_price': '20',
            'promotion': {'kind':'percent','value':'25'},
            'metadata': {'visibility':'active','promotion_enabled':False}, 'reason':'Disable discount'})
        assert disabled.status_code == 200, disabled.text
        assert price() == Decimal('20')
        with writer() as db:
            try:
                db.execute("UPDATE product_pricing_audit SET reason='tampered'")
            except Exception as exc:
                assert exc.sqlstate == '42501'
                db.rollback()
            else:
                raise AssertionError('Audit update was allowed')
        with connect() as db:
            assert db.execute('SELECT unit_price FROM invoice_items').fetchone()['unit_price'] == Decimal('18.50')
            db.execute('UPDATE products SET is_active=false WHERE product_id=10')
        assert client.get('/api/public/products/10').status_code == 404
        print('PASS: atomic bulk rollback, audit history, deactivation and invoice preservation')


if __name__ == '__main__':
    main(verify)
