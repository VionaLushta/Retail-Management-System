"""Offline shipping checks. Never contact a carrier or generate waybills."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

from fastapi import HTTPException
from pydantic import ValidationError

from . import dhl, orders, shipping_worker as worker


class ShippingTests(unittest.TestCase):
    def setUp(self):
        self.parcel = dhl.Parcel(weight=1, length=20, height=10, width=10,
            description='Books', planned=datetime.now(timezone.utc) + timedelta(days=1))
        self.order = dict(country='Kosovë', order_id=7, address='Street', postal_code='10000',
                          recipient_first_name='A', recipient_last_name='B', city='Prishtina',
                          phone='000000', payment_method='cash', total=12)
        self.config = dict(DHL_SHIPPER_JSON=json.dumps({'postalAddress': {'countryCode': 'KV'}}),
                           DHL_CASH_SERVICES='[]', DHL_PRODUCT='', DHL_ACCOUNT='')

    def test_before_dispatch_migration(self):
        db = MagicMock(dispatch_ready=False)
        for fields in (orders.SUMMARY_COLUMNS, orders.DETAIL_COLUMNS):
            sql = orders.order_columns(db, fields)
            self.assertNotIn('dispatch_state', sql)
            self.assertIn('NULL AS tracking_id', sql)
        with self.assertRaises(HTTPException) as error:
            orders.require_dispatch_schema(db)
        self.assertEqual(error.exception.status_code, 503)
        db.dispatch_ready = True
        self.assertEqual(orders.order_columns(db, orders.DETAIL_COLUMNS), orders.DETAIL_COLUMNS)

    def test_no_production_by_default(self):
        for mode in ('test', 'production', ''):
            with self.assertRaises(ValueError):
                worker.run_once({'DHL_MODE': mode})

    def test_configuration_is_checked_per_payment_method(self):
        settings = dict(self.config, DHL_MODE='production', DHL_KEY='private-test-value',
                        DHL_SECRET='private-test-value', DHL_ACCOUNT='test', DHL_PRODUCT='test',
                        DHL_SHIPPER_JSON=json.dumps({
                            'postalAddress': dict(countryCode='KV', postalCode='10000',
                                                  cityName='Prishtina', addressLine1='Street'),
                            'contactInformation': dict(companyName='Shop', fullName='Name', phone='000000')
                        }))
        self.assertTrue(dhl.enabled(settings, 'cash'))
        self.assertFalse(dhl.enabled(settings, 'card'))
        self.assertFalse(dhl.enabled(dict(settings, DHL_MODE='test')))
        self.assertEqual(dhl.missing_settings(settings, 'card'), ['DHL_CARD_SERVICES'])
        self.assertFalse(dhl.enabled(dict(settings, DHL_CASH_SERVICES='[null]')))
        self.assertFalse(dhl.enabled(dict(settings, DHL_SHIPPER_JSON='{}')))

    def test_missing_tracking_is_never_replaced(self):
        with self.assertRaises(ValueError):
            dhl.waybill({})

    def test_events_are_monotonic(self):
        pickup = [{'typeCode': 'PU'}]
        self.assertEqual(dhl.progress(pickup, 'processing'), 'shipped')
        self.assertIsNone(dhl.progress(pickup, 'shipped'))
        self.assertIsNone(dhl.progress([], 'processing'))
        delivered = pickup + [{'typeCode': 'OK'}]
        self.assertEqual(dhl.progress(delivered, 'processing'), 'delivered')
        self.assertEqual(dhl.progress(delivered, 'shipped'), 'delivered')
        self.assertIsNone(dhl.progress(delivered, 'delivered'))

    def test_domestic_mapping(self):
        body = dhl.shipment(self.order, self.parcel, self.config)
        self.assertEqual(body['customerDetails']['receiverDetails']['postalAddress']['countryCode'], 'KV')
        self.assertFalse(body['pickup']['isRequested'])
        self.assertEqual(body['content']['packages'][0]['dimensions']['length'], 20)
        self.assertNotIn('shipmentTrackingNumber', body)

    def test_reject_unconfigured_payment_and_international(self):
        with self.assertRaises(KeyError):
            dhl.shipment(dict(self.order, payment_method='card'), self.parcel, self.config)
        with self.assertRaises(ValueError):
            dhl.shipment(dict(self.order, country='Germany'), self.parcel, self.config)
        with self.assertRaises(ValidationError):
            dhl.Parcel(**dict(self.parcel.model_dump(), weight=0))

    def test_no_dispatch_in_sandbox(self):
        with patch.object(orders, 'account_settings', return_value={'DHL_MODE':'test'}), \
                patch.object(orders, 'account_connection') as connect, self.assertRaises(HTTPException):
            orders.dispatch(7, self.parcel)
        connect.assert_not_called()

    def test_duplicate_claim_never_posts(self):
        with patch.object(worker, 'account_connection') as connect, patch.object(dhl, 'request') as post, \
                patch.object(worker, 'LABELS'), patch.object(dhl, 'enabled', return_value=True):
            db = connect.return_value.__enter__.return_value
            db.execute.return_value.fetchone.return_value = None
            worker.create(self.config, dict(self.order, dispatch_state={'parcel': self.parcel.model_dump()}))
            post.assert_not_called()

    def test_block_manual_changes_when_managed(self):
        with patch.object(orders, 'account_connection') as connect, self.assertRaises(HTTPException) as err:
            db = connect.return_value.__enter__.return_value
            db.execute.return_value.fetchone.return_value = dict(status='processing', carrier_managed=True)
            orders.update_status(7, orders.StatusChange(status='cancelled'), MagicMock())
        self.assertEqual(err.exception.status_code, 409)
