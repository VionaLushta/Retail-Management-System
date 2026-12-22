from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation

from . import auth, orders, order_email
from .main import app
from .orders import CheckoutRequest, save_order


class OrderTests(TestCase):
    def setUp(self):
        self.payload = CheckoutRequest(
            request_id='cd00fae5-7b15-47c6-aeae-f3670f775e75',
            address='1 Test Street', city='Test City', postal_code='10000',
            country='Test Country', phone='+383 44 123456', payment_method='card',
            items=[dict(product_id=2, quantity=3, unit_price='2.50')],
            delivery=dict(first_name='Test', last_name='Recipient', courier='dhl'),
        )
        self.db = Mock()

    def test_customer_can_only_cancel_own_pending_order(self):
        with patch.object(orders, 'account_connection') as connection:
            connection.return_value.__enter__.return_value = self.db
            self.db.execute.return_value.fetchone.return_value = None
            with self.assertRaises(HTTPException) as exc:
                orders.cancel_order(8, Mock(), {'user_id': 42})
            self.assertEqual(exc.exception.status_code, 409)
            sql, args = self.db.execute.call_args.args
            self.assertEqual(args, (8, 42))
            self.assertIn("AND user_id=%s AND status='pending'", sql)

    def test_saves_catalog_prices_and_replays_original_receipt(self):
        stored = {}

        def execute(sql, params):
            if 'SELECT order_id' in sql:
                return Mock(fetchone=lambda: stored or None)
            if 'FROM public.products' in sql:
                return Mock(fetchall=lambda: [
                    dict(product_id=2, stock_code='T2', description='Fixture', unit_price=Decimal('2.50')),
                ])
            stored.update(order_id=9, request_hash=params[2], payment_method=params[8], total=params[10])
            self.assertEqual(params[9].obj[0]['unit_price'], '2.50')
            self.assertEqual(params[11:], ('Test', 'Recipient', 'dhl'))
            return Mock(fetchone=lambda: stored)

        self.db.execute.side_effect = execute
        receipt, items = save_order(self.db, 12, self.payload)
        self.assertEqual((receipt.order_id, receipt.customer_id, receipt.total), ('9', '12', Decimal('7.50')))
        self.assertEqual(receipt.courier, 'dhl')
        self.assertEqual(len(items), 1)
        self.assertEqual(save_order(self.db, 12, self.payload), (receipt, None))
        self.assertEqual(self.db.execute.call_count, 4)
        with self.assertRaises(HTTPException) as failure:
            save_order(self.db, 12, self.payload.model_copy(update={'payment_method': 'cash'}))
        self.assertEqual(failure.exception.status_code, 409)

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
            return Mock(fetchone=lambda: dict(order_id=9, request_hash=params[2],
                payment_method=params[8], total=params[10]))
        self.db.execute.side_effect = execute
        with patch.object(orders.store_extras, 'quote', return_value=coupon):
            receipt, items = save_order(self.db, 12, payload)
        self.assertEqual(receipt.total, Decimal('6.39'))
        self.assertEqual(items[0]['unit_price'], '2.13')
        self.assertEqual(items[0]['discount'], coupon.model_dump())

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
            return Mock(fetchone=lambda: dict(order_id=9, request_hash=params[2],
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
                        history.assert_called_once_with(2, 12, *owner, search=None)
                    else:
                        history.assert_called_once_with(2, 12, status=None, sort='order_id', direction='desc', search=None)
                    self.assertEqual(client.get(url + '&page=3').status_code, 422)
                    self.assertEqual(client.get(url, headers={'Origin': 'https://example.com'}).status_code, 403)

    def test_customer_order_search_keeps_owner_scope_and_escapes_patterns(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = {'total': 0}
        db.execute.return_value.fetchall.return_value = []
        with patch.object(orders, 'account_connection') as connection:
            connection.return_value.__enter__.return_value = db
            result = orders.order_history(1, 6, 12, search='  123%  ')
        self.assertEqual(result['items'], [])
        query, params = db.execute.call_args.args
        self.assertIn('WHERE user_id=%s AND (', query)
        self.assertNotIn('CAST(user_id AS text)', query)
        self.assertEqual(params, (12, '%123!%%', '%123!%%', 6, 0))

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
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card', total='7.50')
        items = [{'product_id': 2, 'quantity': 3, 'unit_price': '2.50'}]
        tasks = Mock()
        tasks.add_task.side_effect = lambda *args: events.append('email')
        with patch.object(orders.neon_runtime, 'required', return_value=True), \
                patch.object(orders, 'account_connection', connection), \
                patch.object(orders, 'save_order', side_effect=[(receipt, items), (receipt, None)]):
            self.assertEqual(orders.place_order(self.payload, tasks, customer), receipt)
            self.assertEqual(orders.place_order(self.payload, tasks, customer), receipt)
        self.assertEqual(events, ['commit', 'email', 'commit'])
        tasks.add_task.assert_called_once_with(orders.send_order_confirmation, customer, receipt, self.payload, items)

    def test_checkout_returns_conflict_if_reservation_fails_and_does_not_notify(self):
        class OutOfStock(CheckViolation):
            @property
            def diag(self):
                return Mock(constraint_name='customer_orders_stock_available')

        customer = {'user_id': 12, 'role': 'customer', 'email': 'customer@example.test'}
        tasks = Mock()
        with patch.object(orders.neon_runtime, 'required', return_value=True), \
                patch.object(orders, 'account_connection'), \
                patch.object(orders, 'save_order', side_effect=OutOfStock()), \
                self.assertRaises(HTTPException) as failure:
            orders.place_order(self.payload, tasks, customer)
        self.assertEqual(failure.exception.status_code, 409)
        tasks.add_task.assert_not_called()

    def test_email_has_escaped_product_text_and_a_map_link(self):
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card',
                                      total='7.50', courier='dhl')
        items = [{'description': '<Test>', 'stock_code': 'T2', 'quantity': 3, 'unit_price': '2.50'}]
        with patch.object(order_email, 'send_email') as send:
            order_email.send_order_confirmation({'email': 'customer@example.test'}, receipt, self.payload, items)
        email, subject, body = send.call_args.args
        html = send.call_args.kwargs['html']
        self.assertEqual(email, 'customer@example.test')
        self.assertIn('#9', subject)
        self.assertIn('DHL Express', body)
        self.assertIn('Për t’u paguar në dorëzim: £7.50 me kartë.', body)
        with patch.object(order_email, 'send_email') as send:
            cash_receipt = receipt.model_copy(update={'payment_method': 'cash'})
            order_email.send_order_confirmation({'email': 'customer@example.test'}, cash_receipt, self.payload, items)
        self.assertIn('Për t’u paguar në dorëzim: £7.50 me para në dorë.', send.call_args.args[2])
        self.assertIn('£7.50', body)
        self.assertIn('Test Recipient', body)
        self.assertIn('href="https://www.google.com/maps/search/?api=1&amp;query=1+Test+Street', html)
        self.assertIn('&lt;Test&gt;', html)
        self.assertNotIn('<Test>', html)

    def test_courier_emails(self):
        for status, state in [('shipped', 'është nisur'), ('delivered', 'është dorëzuar')]:
            with self.subTest(status=status), patch.object(order_email, 'send_email') as send:
                order_email.send_order_status('customer@example.test', 9, status)
                send.assert_called_once()
                recipient, subject, body = send.call_args.args
                self.assertEqual(recipient, 'customer@example.test')
                self.assertEqual(subject, f'Porosia #9 {state}')
                self.assertIn('Korrieri', body)
                self.assertIn('#9', body)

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
            Mock(fetchone=lambda: updated),
            Mock(fetchone=lambda: {'email': 'customer@example.test'}),
            Mock(fetchone=lambda: updated),
        ]
        payload = orders.StatusChange(status='cancelled')
        with patch.object(orders, 'account_connection', connection):
            self.assertEqual(orders.update_status(9, payload, tasks), updated)
            self.assertEqual(orders.update_status(9, payload, tasks), updated)
        self.assertEqual(events, ['commit', 'email', 'commit'])
        tasks.add_task.assert_called_once_with(orders.send_order_status, 'customer@example.test', 9, 'cancelled')
