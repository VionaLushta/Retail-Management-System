from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from . import store_extras as store


class StoreTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(store, 'FILE', Path(directory.name) / 'test.sqlite3'))

    def test_recheck_discount(self):
        promo = store.Coupon(code='SAVE', percent=10, active=True)
        store.save_coupon(promo)
        factor = store.discount_factor(store.quote('SAVE'))
        self.assertEqual(store.discounted_price(Decimal('1.05'), factor), Decimal('0.95'))
        self.assertEqual(store.discounted_price(Decimal('0.01'), factor), Decimal('0.01'))
        with self.assertRaises(HTTPException):
            store.discount_factor(store.Discount(code='SAVE', percent=80))
        store.save_coupon(promo.model_copy(update={'active': False}))
        with self.assertRaises(HTTPException):
            store.quote('SAVE')

    def test_best_coupon_automatically_selects_strongest_active_coupon(self):
        store.save_coupon(store.Coupon(code='SAVE10', percent=10, active=True))
        store.save_coupon(store.Coupon(code='SAVE20', percent=20, active=True))
        store.save_coupon(store.Coupon(code='OFF', percent=90, active=False))
        self.assertEqual(store.best_coupon(), {'coupon': {'code': 'SAVE20', 'percent': 20}})
        store.save_coupon(store.Coupon(code='SAVE20', percent=20, active=False))
        store.save_coupon(store.Coupon(code='SAVE10', percent=10, active=False))
        self.assertEqual(store.best_coupon(), {'coupon': None})

    @patch.object(store, 'account_connection')
    def test_rating_requires_delivery_and_updates_in_place(self, connection):
        result = connection.return_value.__enter__.return_value.execute.return_value
        result.fetchone.return_value = None
        with self.assertRaises(HTTPException):
            store.rate(3, store.Rating(stars=4), {'user_id': 2})
        result.fetchone.return_value = (1,)
        for stars in (3, 5):
            store.rate(3, store.Rating(stars=stars), {'user_id': 2})
        self.assertEqual(store.ratings(3), {'votes': 1, 'score': 5})

    def test_admin_activity(self):
        store.record(4, 'POST /api/staff/catalog')
        self.assertEqual(store.extras()['activity'][0]['actor'], 4)
