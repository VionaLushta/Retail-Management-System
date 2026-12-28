from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from . import exchange_rates, eur_checkout, orders


class ExchangeRateTests(TestCase):
    def tearDown(self):
        exchange_rates.reset_cache()

    def test_ecb_gbp_quote_is_inverted_once_and_cached(self):
        xml = b'''<Envelope><Cube><Cube time="2026-12-24"><Cube currency="GBP" rate="0.83718"/></Cube></Cube></Envelope>'''
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.geturl.return_value = exchange_rates.ECB_DAILY_XML
        response.read.return_value = xml
        with patch.object(exchange_rates, 'urlopen', return_value=response) as request:
            rate, day = exchange_rates.gbp_to_eur_rate()
            again = exchange_rates.gbp_to_eur_rate()
        self.assertEqual(rate, (Decimal(1)/Decimal('0.83718')).quantize(Decimal('0.00000001')))
        self.assertEqual(day, date(2026, 12, 24))
        self.assertEqual(again, (rate, day))
        request.assert_called_once()

    def test_bad_or_redirected_ecb_data_fails_closed(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.geturl.return_value = 'https://example.invalid/rate'
        with patch.object(exchange_rates, 'urlopen', return_value=response):
            with self.assertRaises(exchange_rates.ExchangeRateUnavailable):
                exchange_rates.gbp_to_eur_rate(force_refresh=True)

    def test_product_quote_converts_live_gbp_price_with_backend_rounding(self):
        item = orders.OrderItem(product_id=7, quantity=2, unit_price=Decimal('2.50'))
        row = dict(product_id=7, stock_code='FX-7', description='Rate fixture',
                   unit_price=Decimal('2.50'), stock_quantity=8)
        with patch('backend.orders.available_products', return_value=[row]), \
                patch('backend.eur_checkout.gbp_to_eur_rate',
                      return_value=(Decimal('1.19448732'), date(2026, 12, 24))):
            rows, rate, day = eur_checkout.product_quote(Mock(), [item])
        self.assertEqual(rows[0]['original_unit_price'], Decimal('2.50'))
        self.assertEqual(rows[0]['unit_price'], Decimal('2.99'))
        self.assertEqual(rate, Decimal('1.19448732'))
        self.assertEqual(day, date(2026, 12, 24))

    def test_delivery_fee_uses_free_delivery_default_and_configured_fee(self):
        with patch.dict('os.environ', {'RETAIL_EUR_DELIVERY_FEE':'2.30'}):
            for courier in ('mali','lumi'):
                self.assertEqual(eur_checkout.delivery_fee('Prishtin' + chr(235),courier),Decimal('2.30'))
        with patch.dict('os.environ', {}, clear=True):
            for courier in ('mali','lumi'):
                self.assertEqual(eur_checkout.delivery_fee('Prishtin' + chr(235),courier),Decimal('0.00'))
