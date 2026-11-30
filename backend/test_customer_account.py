from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from . import auth, customer_account as account
from .main import app


class CustomerAccountTests(TestCase):
    def setUp(self):
        self.saved = {}
        self.db = Mock()

    def test_assistant_reuses_owned_lookup_and_does_not_reveal_missing_orders(self):
        from decimal import Decimal
        customer = {'user_id': 5, 'role': 'customer'}
        question = account.AssistantQuestion(message='Track order #12')
        order = {'order_id': 12, 'status': 'pending', 'total': Decimal('8.29'),
                 'payment_method': 'cash', 'courier': 'mali', 'items': [
                     {'quantity': 1, 'description': 'Example pen', 'stock_code': 'TEST'}]}
        with patch.object(account, 'rate_limit'), patch.object(account, 'my_order', return_value=order) as lookup:
            result = account.shopping_assistant(question, Mock(), customer)
            lookup.assert_called_once_with(12, customer)
            self.assertIn('Example pen', result['reply'])
            self.assertEqual(result['orders'], ['12'])
            lookup.side_effect = HTTPException(404)
            self.assertEqual(account.shopping_assistant(question, Mock(), customer)['orders'], [])

    @contextmanager
    def account_storage(self, user_id, *, writable=False):
        yield self.db, self.saved.setdefault(user_id, {})

    def test_addresses_are_private_and_shipping_default_is_unique(self):
        address = account.Address(label='Home', first_name='Test', last_name='Customer',
                                  phone='+383 44 123456', address='Test Street',
                                  city='Pristina', postal_code='10000', country='Kosovo',
                                  location={'latitude': 42.66, 'longitude': 21.16},
                                  default_shipping=True)
        with patch.object(account, 'customer_data', self.account_storage):
            first = account.create_address(address, {'user_id': 1})
            second = account.create_address(address.model_copy(update={'label': 'Work'}), {'user_id': 1})
            addresses = account.preferences({'user_id': 1})['addresses']
            self.assertFalse(addresses[0]['default_shipping'])
            self.assertTrue(addresses[1]['default_shipping'])
            self.assertEqual(addresses[1]['location']['latitude'], 42.66)
            self.assertEqual(account.preferences({'user_id': 2})['addresses'], [])
            with self.assertRaises(HTTPException) as failure:
                account.edit_address(first['id'], address, {'user_id': 2})
            self.assertEqual(failure.exception.status_code, 404)
            account.delete_address(second['id'], {'user_id': 1})
            self.assertEqual(len(account.preferences({'user_id': 1})['addresses']), 1)

    def test_wishlist_is_idempotent_and_recent_view_tracking_is_opt_in(self):
        self.db.execute.return_value.fetchone.return_value = {'exists': 1}
        with patch.object(account, 'customer_data', self.account_storage):
            customer = {'user_id': 1}
            account.add_wishlist_product(42, customer)
            account.add_wishlist_product(42, customer)
            self.assertEqual(self.saved[1]['wishlist'], [42])
            account.record_product_view(42, customer)
            self.assertNotIn('recent', self.saved[1])
            self.saved[1]['profile'] = {'remember_views': True}
            account.record_product_view(42, customer)
            self.assertEqual(self.saved[1]['recent'][0]['id'], 42)
            self.assertTrue(self.saved[1]['recent'][0]['viewed_at'])
            account.clear_recent_products(customer)
            self.assertNotIn('recent', self.saved[1])
            account.remove_wishlist_product(42, customer)
            self.assertEqual(self.saved[1]['wishlist'], [])

    def test_sensitive_identity_fields_are_rejected_and_routes_require_customer(self):
        with self.assertRaises(ValidationError):
            account.ProfileUpdate(first_name='Test', last_name='User', email='other@example.test')
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234)) as client:
            self.assertEqual(client.get('/api/my/account').status_code, 401)
            app.dependency_overrides[auth.get_current_user] = lambda: {'user_id': 1, 'role': 'super_admin'}
            try:
                self.assertEqual(client.get('/api/my/account/wishlist').status_code, 403)
                self.assertEqual(client.delete(f'/api/my/account/addresses/{uuid4()}').status_code, 403)
            finally:
                app.dependency_overrides.pop(auth.get_current_user)

    def test_reviews_require_an_owned_delivered_purchase_and_reject_duplicates(self):
        payload = account.ReviewInput(rating=5, text='Good purchase')
        self.db.execute.return_value.fetchone.return_value = {'name': 'Saved product'}
        with patch.object(account, 'customer_data', self.account_storage):
            review = account.submit_review(12, 3, payload, {'user_id': 1})
            self.assertEqual(review['product_name'], 'Saved product')
            self.assertEqual(self.db.execute.call_args.args[1], (12, 1, '3'))
            self.assertIn("o.status='delivered'", self.db.execute.call_args.args[0])
            with self.assertRaises(HTTPException) as failure:
                account.submit_review(12, 3, payload, {'user_id': 1})
            self.assertEqual(failure.exception.status_code, 409)
            updated = account.edit_review(12, 3, account.ReviewInput(rating=4, text='Updated'), {'user_id': 1})
            self.assertEqual(updated['rating'], 4)
            with self.assertRaises(HTTPException) as failure:
                account.delete_review(12, 3, {'user_id': 2})
            self.assertEqual(failure.exception.status_code, 404)
            account.delete_review(12, 3, {'user_id': 1})
            self.assertEqual(account.purchase_reviews({'user_id': 1}), [])
            self.db.execute.return_value.fetchone.return_value = None
            with self.assertRaises(HTTPException) as failure:
                account.submit_review(12, 3, payload, {'user_id': 2})
            self.assertEqual(failure.exception.status_code, 404)

    def test_cannot_mark_another_customers_notification(self):
        self.db.execute.side_effect = [
            Mock(fetchone=lambda: {'present': True}), Mock(fetchone=lambda: None),
        ]
        with patch.object(account, 'customer_data', self.account_storage):
            with self.assertRaises(HTTPException) as failure:
                account.mark_notification(5, {'user_id': 2})
            self.assertEqual(failure.exception.status_code, 404)
            self.assertEqual(self.db.execute.call_args.args[1], (2, 5))
