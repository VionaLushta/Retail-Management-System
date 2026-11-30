from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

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
            delivery=dict(first_name='Test', last_name='Recipient', courier='ylli'),
        )
        self.db = Mock()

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
            self.assertEqual(params[11:], ('Test', 'Recipient', 'ylli'))
            return Mock(fetchone=lambda: stored)

        self.db.execute.side_effect = execute
        receipt, items = save_order(self.db, 12, self.payload)
        self.assertEqual((receipt.order_id, receipt.customer_id, receipt.total), ('9', '12', Decimal('7.50')))
        self.assertEqual(receipt.courier, 'ylli')
        self.assertEqual(len(items), 1)
        self.assertEqual(save_order(self.db, 12, self.payload), (receipt, None))
        self.assertEqual(self.db.execute.call_count, 4)
        with self.assertRaises(HTTPException) as failure:
            save_order(self.db, 12, self.payload.model_copy(update={'payment_method': 'cash'}))
        self.assertEqual(failure.exception.status_code, 409)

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
            body = self.payload.model_dump(mode='json', exclude={'address_details'})
            body.update(country='Kosovo', address_details={'municipality':'Prishtinë','house_number':'1'})
            self.assertEqual(client.post('/api/my/orders', json=body).status_code, 401)
            app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'super_admin'}
            try:
                self.assertEqual(client.post('/api/my/orders', json=body).status_code, 403)
            finally:
                del app.dependency_overrides[auth.get_current_user]

    def test_kosovo_checkout_rejects_international_addresses(self):
        from pydantic import ValidationError
        body = self.payload.model_dump(mode='json', exclude={'address_details'})
        body.update(country='Kosovo', address_details={'municipality':'Prishtinë','house_number':'1'})
        accepted = orders.KosovoCheckoutRequest.model_validate(body)
        self.assertEqual(accepted.phone, '+38344123456')
        for change in (
            {'country': 'Germany'}, {'phone': '+491234567890'}, {'postal_code': '1234'},
            {'address_details': {'municipality': 'Berlin', 'house_number': '1'}},
        ):
            with self.assertRaises(ValidationError):
                orders.KosovoCheckoutRequest.model_validate({**body, **change})

    def test_history_parameters_are_scoped_and_purchase_search_uses_snapshots(self):
        self.db.execute.side_effect = [Mock(fetchone=lambda: {'present': False}), Mock(fetchone=lambda: {'total': 0}), Mock(fetchall=lambda: [])]
        filters = orders.HistoryFilters(search="X%'", order_number=12, status='pending',
                                        payment_method='cash', from_date='2026-11-01')
        with patch.object(orders, 'account_connection') as connection:
            connection.return_value.__enter__.return_value = self.db
            self.assertEqual(orders.customer_history(91, filters, purchases=True)['items'], [])
        query, params = self.db.execute.call_args.args
        self.assertIn('o.user_id=%s', query)
        self.assertIn("item->>'description'", query)
        self.assertNotIn(filters.search, query)
        self.assertEqual(params[:4], (91, 12, 'pending', 'cash'))

    def test_customer_cannot_access_or_cancel_another_customers_order(self):
        self.db.execute.return_value.fetchone.return_value = None
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'customer', 'user_id': 91}
            try:
                with patch.object(orders, 'account_connection') as connection:
                    connection.return_value.__enter__.return_value = self.db
                    self.assertEqual(client.get('/api/my/orders/12').status_code, 404)
                    self.assertEqual(client.post('/api/my/orders/12/cancel').status_code, 404)
            finally:
                del app.dependency_overrides[auth.get_current_user]
        for call in self.db.execute.call_args_list:
            self.assertIn('user_id=%s', call.args[0])
            self.assertEqual(call.args[1], (12, 91))

    def test_history_accepts_filters_without_relaxing_same_origin(self):
        page = dict(items=[], total=0, page=1, page_size=12)
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'customer', 'user_id': 91}
            try:
                with patch.object(orders, 'customer_history', return_value=page) as history:
                    path = '/api/my/orders/purchases?status=shipped&from_date=2026-11-01'
                    self.assertEqual(client.get(path).json(), page)
                    self.assertEqual(history.call_args.args[0], 91)
                    self.assertEqual(history.call_args.args[1].status, 'shipped')
                    self.assertTrue(history.call_args.kwargs['purchases'])
                    self.assertEqual(client.get(path, headers={'Origin': 'https://other.example'}).status_code, 403)
            finally:
                del app.dependency_overrides[auth.get_current_user]

    def test_retired_supervisor_cannot_list_or_update_storefront_orders(self):
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'supervisor'}
            try:
                self.assertEqual(client.get('/api/staff/orders').status_code, 403)
                response = client.patch('/api/staff/orders/9/status', json={'status': 'confirmed'})
                self.assertEqual(response.status_code, 403)
                app.dependency_overrides[auth.get_current_user] = lambda: {'role': 'payment_admin'}
                self.assertEqual(client.get('/api/staff/orders').status_code, 403)
            finally:
                del app.dependency_overrides[auth.get_current_user]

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

    def test_email_has_escaped_product_text_and_a_map_link(self):
        receipt = orders.OrderReceipt(order_id='9', customer_id='12', payment_method='card',
                                      total='7.50', courier='ylli')
        items = [{'description': '<Test>', 'stock_code': 'T2', 'quantity': 3, 'unit_price': '2.50'}]
        with patch.object(order_email, 'send_email') as send:
            order_email.send_order_confirmation({'email': 'customer@example.test'}, receipt, self.payload, items)
        email, subject, body = send.call_args.args
        html = send.call_args.kwargs['html']
        self.assertEqual(email, 'customer@example.test')
        self.assertIn('#9', subject)
        self.assertIn('Posta Ylli', body)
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
            Mock(fetchone=lambda: {'present': False}),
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
