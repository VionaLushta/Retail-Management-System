from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, call, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from . import auth, orders, order_email, order_lifecycle
from .main import app
from .orders import CheckoutRequest, OrderDetail, save_order


class OrderTests(TestCase):
    def setUp(self):
        self.payload = CheckoutRequest(
            request_id='cd00fae5-7b15-47c6-aeae-f3670f775e75',
            address='1 Test Street', city='Test City', postal_code='10000',
            country='Test Country', phone='+383 44 123456', payment_method='card',
            items=[dict(product_id=2, quantity=3, unit_price='2.50')],
            delivery=dict(first_name='Test', last_name='Recipient', courier='ylli'),
        )
        self.db = Mock()

    def test_stock_quote_projects_only_readable_product_columns_on_neon(self):
        readable = {'catalog_metadata', 'promotion_kind', 'promotion_value',
                    'promotion_starts_at', 'promotion_ends_at',
                    'inventory_discontinued', 'stock_quantity'}
        self.db.execute.side_effect = [
            Mock(fetchall=lambda: [{'attname': name} for name in readable]),
            Mock(fetchall=lambda: [dict(product_id=2, stock_code='T2', description='Fixture',
                                        unit_price=Decimal('2.50'), stock_quantity=4)]),
        ]
        with patch.object(orders.neon_runtime, 'required', return_value=True):
            rows = orders.available_products(self.db, [Mock(product_id=2)], include_stock=True)
        query = self.db.execute.call_args.args[0]
        self.assertIn('FROM (SELECT ', query)
        self.assertIn('stock_quantity FROM public.products) AS products', query)
        self.assertNotIn('FROM public.products WHERE', query)
        self.assertEqual(rows[0]['stock_quantity'], 4)

    def test_detail_response_accepts_legacy_item_without_catalog_snapshot_fields(self):
        detail = dict(order_id=9, user_id=12, total='7.50', status='pending',
                      created_at=datetime.now(timezone.utc), payment_method='card',
                      address=None, city=None, postal_code=None, country=None, phone=None,
                      items=[dict(product_id=2, quantity=3, unit_price='2.50', regular_eur='12.50')],
                      recipient_first_name=None, recipient_last_name=None, courier=None,
                      delivery_latitude=None, delivery_longitude=None)
        response = OrderDetail.model_validate(detail)
        self.assertEqual(response.items[0].quantity, 3)
        self.assertIsNone(response.items[0].stock_code)
        self.assertIsNone(response.items[0].description)

    def test_order_export_preserves_product_quantity_separator(self):
        row = dict(order_id='9',customer_name='Test Buyer',email='buyer@example.test',status='pending',
                   shipment_status=None,total='5.00',currency='EUR',payment_method='card',payment_status='outstanding',
                   assigned_courier=None,address='1 Test Street',city='Test City',postal_code='10000',country='Kosovo',
                   created_at='2026-12-23T00:00:00Z',invoice_no=None,
                   items=[{'quantity':2,'description':'Test mug','stock_code':'MUG-1'}])
        exported = order_lifecycle.export_rows([row], 'csv').body.decode()
        self.assertIn('2 × Test mug', exported)
    def test_coupon_is_applied_per_unit_before_storing_the_order(self):
        from .store_extras import Discount
        coupon = Discount(code='SAVE', percent=15)
        payload = self.payload.model_copy(update={'discount': coupon})
        def execute(sql, params):
            if 'SELECT order_id' in sql:
                return Mock(fetchone=lambda: None)
            if 'FROM public.products' in sql:
                return Mock(fetchall=lambda: [
                    dict(product_id=2, stock_code='T2', description='Fixture', unit_price=Decimal('2.50'))])
            return Mock(fetchone=lambda: dict(order_id=9, created_at=datetime(2026, 12, 27, tzinfo=timezone.utc), request_hash=params[2],
                payment_method=params[8], total=params[10]))
        self.db.execute.side_effect = execute
        with patch.object(orders.store_extras, 'quote', return_value=coupon):
            receipt, items = save_order(self.db, 12, payload)
        self.assertEqual(receipt.total, Decimal('6.39'))
        self.assertEqual(items[0]['unit_price'], '2.13')
        self.assertEqual(items[0]['discount'], coupon.model_dump())

    def test_saves_catalog_prices_and_replays_original_receipt(self):
        stored = {}
        catalog_price = Decimal('2.50')

        def execute(sql, params):
            if 'SELECT order_id' in sql:
                return Mock(fetchone=lambda: stored or None)
            if 'FROM public.products' in sql:
                return Mock(fetchall=lambda: [
                    dict(product_id=2, stock_code='T2', description='Fixture', unit_price=catalog_price),
                ])
            stored.update(order_id=9, created_at=datetime(2026, 12, 27, tzinfo=timezone.utc), request_hash=params[2], payment_method=params[8], total=params[10])
            self.assertEqual(params[9].obj[0]['unit_price'], '2.50')
            self.assertEqual(params[11:], ('Test', 'Recipient', 'ylli'))
            return Mock(fetchone=lambda: stored)

        self.db.execute.side_effect = execute
        receipt, items = save_order(self.db, 12, self.payload)
        self.assertEqual((receipt.order_id, receipt.customer_id, receipt.total), ('9', '12', Decimal('7.50')))
        self.assertEqual(receipt.courier, 'ylli')
        self.assertEqual(len(items), 1)
        catalog_price = Decimal('3.25')
        self.assertEqual(save_order(self.db, 12, self.payload), (receipt, None))
        self.assertEqual(items[0]['unit_price'], '2.50')
        self.assertEqual(self.db.execute.call_count, 4)
        with self.assertRaises(HTTPException) as failure:
            save_order(self.db, 12, self.payload.model_copy(update={'payment_method': 'cash'}))
        self.assertEqual(failure.exception.status_code, 409)

    def test_eur_address_snapshot_and_retry_preserve_original_payload(self):
        payload = CheckoutRequest.model_validate({
            **self.payload.model_dump(), 'city': 'Prishtinë', 'country': 'Kosovo',
            'currency': 'EUR', 'expected_delivery_fee': '2.30', 'exchange_rate':'1.20000000', 'exchange_rate_date':'2026-12-24',
            'items':[{'product_id':2,'quantity':3,'unit_price':'3.00'}],
            'address_details': {'municipality': 'Prishtinë', 'house_number': '7'},
            'delivery': {'first_name':'Test','last_name':'Recipient','courier':'mali'},
        })
        initial = payload.model_dump_json()
        stored = {}

        def execute(query, params):
            if 'SELECT order_id' in query:
                return Mock(fetchone=lambda: stored or None)
            self.assertEqual(params[3], '1 Test Street, House 7')
            self.assertEqual(params[7], '+38344123456')
            self.assertEqual(params[-2].obj['house_number'], '7')
            stored.update(order_id=9, created_at=datetime(2026, 12, 27, tzinfo=timezone.utc), request_hash=params[2], payment_method=params[8], total=params[10])
            return Mock(fetchone=lambda: stored)

        self.db.execute.side_effect = execute
        products = [dict(product_id=2, stock_code='T2', description='Fixture', unit_price=Decimal('3.00'), original_unit_price=Decimal('2.50'))]
        with patch('backend.eur_checkout.quote', return_value=(products, Decimal('2.30'), Decimal('1.2'), date.fromisoformat('2026-12-24'))) as quote:
            receipt, _ = save_order(self.db, 12, payload)
            self.assertEqual(receipt.total, Decimal('11.30'))
            self.assertEqual(receipt.exchange_rate, Decimal('1.2'))
            self.assertEqual(receipt.currency, 'EUR')
            self.assertEqual(payload.model_dump_json(), initial)
            self.assertEqual(save_order(self.db, 12, payload), (receipt, None))
            quote.assert_called_once()

    def test_eur_coupon_preserves_delivery_fee_and_replays_snapshot(self):
        from .store_extras import Discount
        coupon = Discount(code='SAVE', percent=15)
        payload = CheckoutRequest.model_validate({
            **self.payload.model_dump(), 'country': 'Kosovo', 'city': 'Prishtinë',
            'currency': 'EUR', 'expected_delivery_fee': '2.30', 'exchange_rate':'1.20000000', 'exchange_rate_date':'2026-12-24',
            'items':[{'product_id':2,'quantity':3,'unit_price':'3.00'}],
            'address_details': {'municipality': 'Prishtinë', 'house_number': '7'},
            'delivery': {'first_name':'Test','last_name':'Recipient','courier':'mali'},
            'discount': coupon.model_dump(),
        })
        stored = {}

        def execute(query, params):
            if 'SELECT order_id' in query:
                return Mock(fetchone=lambda: stored or None)
            self.assertEqual(params[3], '1 Test Street, House 7')
            self.assertEqual(params[9].obj[0]['unit_price'], '2.55')
            self.assertEqual(params[9].obj[0]['discount'], coupon.model_dump())
            self.assertEqual(params[-1], Decimal('2.30'))
            stored.update(order_id=9, created_at=datetime(2026, 12, 27, tzinfo=timezone.utc), request_hash=params[2], payment_method=params[8], total=params[10])
            return Mock(fetchone=lambda: stored)

        self.db.execute.side_effect = execute
        products = [dict(product_id=2, stock_code='T2', description='Fixture', unit_price=Decimal('3.00'), original_unit_price=Decimal('2.50'))]
        with patch('backend.eur_checkout.quote', return_value=(products, Decimal('2.30'), Decimal('1.2'), date.fromisoformat('2026-12-24'))) as prices, \
                patch.object(orders.store_extras, 'quote', return_value=coupon) as discount:
            receipt, items = save_order(self.db, 12, payload)
            self.assertEqual(orders.PurchasedItem.model_validate(items[0]).original_unit_price, Decimal('2.50'))
            self.assertEqual(receipt.total, Decimal('9.95'))
            self.assertEqual(receipt.currency, 'EUR')
            self.assertEqual(save_order(self.db, 12, payload), (receipt, None))
            prices.assert_called_once()
            discount.assert_called_once()

    def test_order_detail_retains_tracking_and_structured_address(self):
        self.db.dispatch_ready = True
        snapshot = {'tracking_id': 'SYNTHETIC', 'currency': 'EUR',
                    'delivery_address_details': {'municipality': 'Prishtinë', 'house_number': '7'}}
        self.db.execute.side_effect = [Mock(fetchone=lambda: {'present': True}),
                                       Mock(fetchone=lambda: snapshot)]
        with patch.object(orders, 'account_connection', return_value=nullcontext(self.db)):
            self.assertEqual(orders.read_order(9, user_id=12), snapshot)
        query, params = self.db.execute.call_args.args
        self.assertIn('tracking_id', query)
        self.assertIn('delivery_address_details', query)
        self.assertEqual(params, (9, 12))

    def test_eur_requires_matching_valid_structured_address(self):
        from .eur_checkout import normalize_delivery
        values = {**self.payload.model_dump(), 'city': 'Prishtinë', 'country': 'Kosovo',
                  'currency': 'EUR', 'expected_delivery_fee': '2.30'}
        for details in (None, {'municipality': 'Prizren', 'house_number': '7'}):
            payload = CheckoutRequest.model_validate({**values, 'address_details': details})
            with self.assertRaises(HTTPException) as error:
                normalize_delivery(payload)
            self.assertEqual(error.exception.status_code, 422)
        with self.assertRaises(ValueError):
            CheckoutRequest.model_validate({**values, 'address_details':
                {'municipality': 'Prishtinë', 'house_number': None}})

    def test_price_change_prevents_insert(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: None),
            Mock(fetchall=lambda: [dict(product_id=2, unit_price=Decimal('2.51'))]),
        ]
        with self.assertRaises(HTTPException) as failure:
            save_order(self.db, 12, self.payload)
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.db.execute.call_count, 2)

    def test_delivery_pin_is_written_with_order_and_checked_for_bounds(self):
        with self.assertRaises(ValueError):
            orders.DeliveryLocation(latitude=91, longitude=21)
        location = orders.DeliveryLocation(latitude=42.66, longitude=21.16)
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: None),
            Mock(fetchall=lambda: [dict(product_id=2, stock_code='T2', description='Fixture',
                                        unit_price=Decimal('2.50'))]),
        ]

        def insert(query, params):
            self.assertIn('delivery_latitude, delivery_longitude', query)
            self.assertEqual(params[-2:], (42.66, 21.16))
            return Mock(fetchone=lambda: dict(order_id=9, created_at=datetime(2026, 12, 27, tzinfo=timezone.utc), request_hash=params[2],
                                             payment_method=params[8], total=params[10]))

        base_results = iter(self.db.execute.side_effect)
        self.db.execute.side_effect = lambda query, params: (
            insert(query, params) if query.startswith('INSERT') else next(base_results)
        )
        receipt, _ = save_order(self.db, 12, self.payload.model_copy(update={'location': location}))
        self.assertEqual(receipt.order_id, '9')

    def test_checkout_rejects_anonymous_and_staff_requests(self):
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            body = self.payload.model_dump(mode='json')
            self.assertEqual(client.post('/api/my/orders', json=body).status_code, 401)
            app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'super_admin'}
            try:
                self.assertEqual(client.post('/api/my/orders', json=body).status_code, 403)
            finally:
                del app.dependency_overrides[auth.get_current_user]

    def test_history_reads_only_owner_snapshots_and_quote_uses_current_prices(self):
        from datetime import datetime, timezone
        from .database import get_connection
        owner = {'user_id': 12, 'role': 'customer'}
        snapshot = dict(order_id=9, user_id=12, status='pending', created_at=datetime.now(timezone.utc),
                        payment_method='card', total='7.50', address='Test street', city='Test city',
                        postal_code='10000', country='Test', phone='+383 44123456',
                        recipient_first_name=None, recipient_last_name=None, courier=None,
                        delivery_latitude=None, delivery_longitude=None)
        item = dict(product_id=2, stock_code='T2', description='Historical name', quantity=3, unit_price='2.50')

        def execute(query, params=()):
            if 'FROM pg_attribute' in query:
                return Mock(fetchone=lambda: {'present':False})
            if 'FROM public.products' in query:
                return Mock(fetchall=lambda: [dict(product_id=2, unit_price=Decimal('3.25'))])
            self.assertIn('user_id=%s', query)
            owner_id = params[1] if 'WHERE order_id=' in query else params[0]
            if 'count(' in query:
                return Mock(fetchone=lambda: {'total': int(owner_id == 12)})
            if 'ORDER BY' in query:
                return Mock(fetchall=lambda: [snapshot] if owner_id == 12 else [])
            result = dict(snapshot, items=[item])
            if 'AND request_id=%s' in query:
                result.pop('status')
            return Mock(fetchone=lambda: result if owner_id == 12 else None)

        read_only_calls = []

        @contextmanager
        def connection(*, read_only=False):
            read_only_calls.append(read_only)
            yield self.db

        self.db.execute.side_effect = execute
        with patch.object(orders, 'account_connection', connection), patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: owner, get_connection: lambda: self.db,
        }), TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            history = client.get('/api/my/orders', params={'page': 1, 'page_size': 1})
            self.assertEqual(history.status_code, 200)
            self.assertEqual(history.json()['items'][0]['status'], 'pending')
            quote = client.post('/api/my/orders/quote', json={'items': [
                {'product_id':2, 'quantity':3, 'unit_price':'2.50'},
                {'product_id':3, 'quantity':1, 'unit_price':'1.00'}]})
            self.assertEqual(quote.status_code, 200)
            self.assertEqual(quote.json(), [
                {'product_id':2, 'unit_price':'3.25', 'available':True},
                {'product_id':3, 'unit_price':None, 'available':False},
            ])
            detail = client.get('/api/my/orders/9').json()
            self.assertEqual(detail['items'], [item])
            recovered = client.get(f'/api/my/orders/requests/{self.payload.request_id}').json()
            self.assertTrue(read_only_calls[-1])
            self.assertEqual(recovered['status'], 'recorded')
            self.assertNotIn('user_id', recovered)
            self.assertNotIn('address', recovered)
            owner['user_id'] = 15
            self.assertEqual(client.get('/api/my/orders').json()['total'], 0)
            self.assertEqual(client.get('/api/my/orders/9').status_code, 404)
            self.assertEqual(client.get(f'/api/my/orders/requests/{self.payload.request_id}').status_code, 404)
            owner['role'] = 'supervisor'
            self.assertEqual(client.get('/api/my/orders').status_code, 403)

    def test_order_history_accepts_pagination_and_checks_origin(self):
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            for role, path, owner in [('customer', '/api/my/orders', (12,)),
                                      ('super_admin', '/api/staff/orders', ())]:
                with self.subTest(role=role), patch.dict(app.dependency_overrides, {
                    auth.get_current_user: lambda: {'role': role, 'user_id': 12},
                }), patch.object(orders, 'order_history', return_value={
                    'items': [], 'total': 0, 'page': 2, 'page_size': 12,
                }) as history:
                    url = path + '?page=2&page_size=12'
                    self.assertEqual(client.get(url).status_code, 200)
                    if role == 'customer':
                        history.assert_called_once_with(2, 12, *owner)
                    else:
                        history.assert_called_once_with(2, 12, status=None, sort='order_id', direction='desc')
                    self.assertEqual(client.get(url + '&page=3').status_code, 422)
                    self.assertEqual(client.get(url, headers={'Origin': 'https://example.com'}).status_code, 403)

    def test_only_super_admin_can_fetch_staff_order_detail(self):
        item = dict(product_id=2, stock_code='T2', description='Fixture', quantity=3, unit_price='2.50')
        detail = dict(order_id=9, user_id=12, total='7.50', status='pending', created_at=datetime.now(timezone.utc),
                      payment_method='card', address=None, city=None, postal_code=None, country=None,
                      phone=None, items=[item], recipient_first_name=None, recipient_last_name=None,
                      courier=None, delivery_latitude=None, delivery_longitude=None)
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            for role, status in [('customer', 403), ('supervisor', 403), ('super_admin', 200)]:
                with self.subTest(role=role), patch.dict(app.dependency_overrides, {
                    auth.get_current_user: lambda: {'role': role, 'user_id': 12},
                }), patch.object(orders, 'read_order', return_value=detail) as read:
                    response = client.get('/api/staff/orders/9')
                    self.assertEqual(response.status_code, status)
                    if status == 200:
                        self.assertEqual(response.json()['items'], [item])
                        read.assert_called_once_with(9)
                    else:
                        read.assert_not_called()

    def test_email_is_scheduled_after_commit_only_for_new_orders(self):
        events = []

        @contextmanager
        def connection():
            yield self.db
            events.append('commit')

        customer = {'user_id': 12, 'role': 'customer', 'email': 'customer@example.test'}
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card', total='7.50',
                                      created_at=datetime(2026, 12, 27, tzinfo=timezone.utc))
        items = [{'product_id': 2, 'quantity': 3, 'unit_price': '2.50'}]
        tasks = Mock()
        tasks.add_task.side_effect = lambda *args: events.append('email')
        with patch.object(orders.neon_runtime, 'required', return_value=True), \
                patch.object(orders, 'account_connection', connection), \
                patch.object(orders, 'save_order', side_effect=[(receipt, items), (receipt, None)]):
            self.assertEqual(orders.place_order(self.payload, tasks, customer), receipt)
            self.assertEqual(orders.place_order(self.payload, tasks, customer), receipt)
        self.assertEqual(events, ['commit', 'email', 'commit'])
        tasks.add_task.assert_called_once_with(orders.send_order_confirmation, {'email': customer['email']}, receipt, items)

    def test_order_receipt_respects_category_and_email_preferences(self):
        buyer = {'user_id': 12, 'role': 'customer', 'email': 'customer@example.test'}
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card', total='7.50',
                                      created_at=datetime(2026, 12, 27, tzinfo=timezone.utc))
        with patch.object(orders.neon_runtime, 'required', return_value=True), \
                patch.object(orders, 'account_connection', return_value=nullcontext(self.db)), \
                patch.object(orders, 'save_order', return_value=(receipt, [{}])):
            for preferences in ({'email': False}, {'order': False}, {'in_app': False}):
                with self.subTest(preferences=preferences):
                    self.db.execute.return_value.fetchone.return_value = {'notification_preferences': preferences}
                    tasks = Mock()
                    self.assertEqual(orders.place_order(self.payload, tasks, buyer), receipt)
                    self.assertEqual(tasks.add_task.call_count, int('in_app' in preferences))

    def test_email_uses_saved_amount_and_excludes_delivery_details(self):
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card',
                                      total='7.50', courier='ylli',
                                      created_at=datetime(2026, 12, 27, tzinfo=timezone.utc))
        items = [{'description': '<Test>', 'stock_code': 'T2', 'quantity': 3, 'unit_price': '2.50',
                  'discount': {'code': 'SAVE10', 'percent': 10}}]
        with patch.object(order_email, 'send_email') as send:
            order_email.send_order_confirmation({'email': 'customer@example.test'}, receipt, items)
        email, subject, body = send.call_args.args
        html = send.call_args.kwargs['html']
        self.assertEqual(email, 'customer@example.test')
        self.assertIn('#9', subject)
        self.assertIn('ORD-2026-000009', body)
        self.assertIn('Posta Ylli', body)
        self.assertIn('Coupon applied: SAVE10 (10% off).', body)
        self.assertIn('Coupon applied: SAVE10 (10% off).', html)
        self.assertIn('Për t’u paguar në dorëzim: £7.50 me kartë.', body)
        with patch.object(order_email, 'send_email') as send:
            cash_receipt = receipt.model_copy(update={'payment_method': 'cash'})
            order_email.send_order_confirmation({'email': 'customer@example.test'}, cash_receipt, items)
        self.assertIn('Për t’u paguar në dorëzim: £7.50 me para në dorë.', send.call_args.args[2])
        self.assertIn('£7.50', body)
        self.assertIn('Pagesa ende nuk është konfirmuar.', body)
        for private in (self.payload.address, self.payload.phone, 'Test Recipient', 'google.com'):
            self.assertNotIn(private, body + html)
        self.assertIn('&lt;Test&gt;', html)
        self.assertNotIn('<Test>', html)

    def test_invoice_email_attaches_generated_pdf_to_registered_customer(self):
        from . import operations
        invoice = {'invoice_no':'RS-42','order_id':'42','currency':'EUR','total':Decimal('8.40')}
        with patch.object(operations,'render_invoice',return_value=b'%PDF-1.4 invoice'), \
             patch.object(order_email,'send_email') as send:
            self.assertTrue(order_email.send_order_invoice('registered@example.test',invoice))
        self.assertEqual(send.call_args.args[0],'registered@example.test')
        self.assertEqual(send.call_args.kwargs['attachments'],
                         [('RS-42.pdf',b'%PDF-1.4 invoice','application/pdf')])

    def test_operational_invoice_renderer_returns_a_pdf(self):
        from .operations import render_invoice
        data={'invoice_no':'RS-42','order_id':'42','issued_at':datetime.now(timezone.utc),
              'currency':'EUR','items':[{'description':'Test product','stock_code':'T-42',
              'quantity':2,'unit_price':Decimal('4.20')}], 'delivery_fee':Decimal('0.00'),
              'total':Decimal('8.40'),'billing':{'name':'Test Customer'},
              'order_status':'confirmed','payment_status':'outstanding','paid':Decimal(0),
              'refunded':Decimal(0),'outstanding':Decimal('8.40')}
        pdf=render_invoice(data)
        self.assertTrue(pdf.startswith(b'%PDF-'))

    def test_payment_confirmation_targets_registered_customer(self):
        invoice = {'invoice_no':'RS-42','order_id':'42','currency':'EUR'}
        with patch.object(order_email,'send_email') as send:
            order_email.send_payment_confirmation('registered@example.test',invoice,Decimal('8.40'))
        self.assertEqual(send.call_args.args[0],'registered@example.test')
        self.assertIn('€8.40',send.call_args.args[2])

    def test_shipping_confirmation_includes_tracking_reference(self):
        with patch.object(order_email,'send_email') as send:
            order_email.send_shipping_confirmation('registered@example.test','42','PL-TRACK-42')
        self.assertEqual(send.call_args.args[0],'registered@example.test')
        self.assertIn('PL-TRACK-42',send.call_args.args[2])

    def test_staff_order_list_accepts_pagination_and_keeps_role_boundary(self):
        user = {'user_id': 12, 'role': 'super_admin'}
        result = {'items': [], 'total': 0, 'page': 2, 'page_size': 12}
        path = '/api/staff/orders'
        with patch.dict(app.dependency_overrides, {auth.get_current_user: lambda: user}), \
                patch.object(orders, 'order_history', return_value=result) as history, \
                TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            response = client.get(path, params={'page': 2, 'page_size': 12})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), result)
            self.assertEqual(client.get(path + '?page=1&page=2').status_code, 422)
            self.assertEqual(client.get(path, headers={'Origin': 'https://example.test'}).status_code, 403)
            user['role'] = 'customer'
            self.assertEqual(client.get(path).status_code, 403)
            history.assert_called_once_with(2, 12, status=None, sort='order_id', direction='desc')

    def test_status_transitions_send_once_after_commit(self):
        row = dict(order_id=9, user_id=12, status='pending', total=Decimal('7.50'),
                   created_at=datetime.now(timezone.utc))
        updated = dict(row, status='cancelled')
        events = []

        @contextmanager
        def connection():
            yield self.db
            events.append('commit')

        tasks = Mock()
        tasks.add_task.side_effect = lambda *args: events.append('email')
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: row),
            Mock(),
            Mock(fetchone=lambda: updated),
            Mock(fetchone=lambda: {'email': 'customer@example.test'}),
            Mock(fetchone=lambda: updated),
        ]
        payload = orders.StatusChange(status='cancelled', reason='Customer request')
        with patch.object(orders, 'account_connection', connection), patch.object(orders,'kosovo_columns',return_value=False):
            self.assertEqual(orders.update_status(9, payload, tasks, {'user_id': 7}), updated)
            self.assertEqual(orders.update_status(9, payload, tasks, {'user_id': 7}), updated)
        self.assertEqual(events, ['commit', 'email', 'commit'])
        tasks.add_task.assert_called_once_with(orders.send_order_status, 'customer@example.test', 9, 'cancelled')

    def test_confirmation_schedules_status_and_invoice_to_registered_email(self):
        row = dict(order_id=9, user_id=12, status='pending', total=Decimal('7.50'),
                   created_at=datetime.now(timezone.utc))
        updated = dict(row, status='confirmed')
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: row), Mock(), Mock(fetchone=lambda: updated),
            Mock(fetchone=lambda: {'email':'registered@example.test','notification_preferences':None}),
        ]
        tasks=Mock()
        actor={'user_id':7,'role':'super_admin'}
        with patch.object(orders,'account_connection',return_value=nullcontext(self.db)), \
             patch.object(orders,'kosovo_columns',return_value=False):
            self.assertEqual(orders.update_status(9,orders.StatusChange(status='confirmed'),tasks,actor),updated)
        self.assertEqual(tasks.add_task.call_args_list,[
            call(orders.send_order_status,'registered@example.test',9,'confirmed'),
            call(orders.send_confirmed_invoice,'registered@example.test',9,
                               {'user_id':7,'role':'super_admin'}),
        ])

    def test_cancellation_requires_a_reason(self):
        with self.assertRaises(ValueError):
            orders.StatusChange(status='cancelled')
        self.assertEqual(orders.StatusChange(status='cancelled', reason='Customer request').reason,
                         'Customer request')
