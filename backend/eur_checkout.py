"""Backend-authoritative EUR checkout quotes using current GBP catalog prices."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os

from fastapi import HTTPException

from .kosovo import municipality, phone
from .exchange_rates import gbp_to_eur_rate


def normalize_delivery(payload):
    try:
        city=municipality(payload.city)
        normalized_phone=phone(payload.phone)
        if payload.country!='Kosovo' or len(payload.postal_code)!=5 or not payload.postal_code.isascii() \
                or not payload.postal_code.isdecimal() or payload.postal_code[0] not in '1234567':
            raise ValueError
        if payload.address_details is None or payload.address_details.municipality != city:
            raise ValueError
        # Store the complete address in the existing order snapshot for invoicing
        # and dispatch, while retaining the structured fields separately.
        suffix = ', House ' + payload.address_details.house_number
        address = payload.address if payload.address.endswith(suffix) else payload.address + suffix
        if len(address) > 200:
            raise ValueError
        return payload.address_details.model_dump(mode='json'), address, normalized_phone
    except ValueError as exc:
        raise HTTPException(422,'Enter a valid Kosovo delivery address.') from exc


def delivery_fee(municipality_name, courier):
    municipality(municipality_name)
    if courier not in ('mali', 'lumi'):
        raise HTTPException(422, 'Choose Posta Mali or Posta Lumi for EUR delivery.')
    # The existing GBP checkout has no delivery surcharge (fee=0). Preserve
    # that established storefront rule in EUR unless an operator configures a
    # real flat fee for the current supported test couriers.
    raw_fee=os.getenv('RETAIL_EUR_DELIVERY_FEE', '0.00')
    try:
        fee=Decimal(raw_fee)
        if not fee.is_finite() or not 0<=fee<=Decimal('9999999999.99') or fee!=fee.quantize(Decimal('.01')):
            raise ValueError
    except (TypeError,ValueError,ArithmeticError,InvalidOperation) as exc:
        raise HTTPException(503,'EUR delivery pricing is unavailable.') from exc
    return fee


def product_quote(db, items, *, lock=False):
    """Convert authoritative live GBP prices with the cached ECB rate."""
    from .orders import available_products

    if lock:
        db.execute('''SELECT product_id FROM public.products WHERE product_id=ANY(%s)
                      ORDER BY product_id FOR NO KEY UPDATE''', ([item.product_id for item in items],))
    rows = available_products(db, items, include_stock=True)
    by_id = {row['product_id']: row for row in rows}
    if any(item.product_id not in by_id or by_id[item.product_id]['unit_price'] <= 0
           or (by_id[item.product_id].get('stock_quantity') is not None
               and by_id[item.product_id]['stock_quantity'] < item.quantity) for item in items):
        raise HTTPException(409,'An item is unavailable or has no valid catalog price.')
    try:
        rate, rate_date = gbp_to_eur_rate()
    except Exception as exc:
        from .exchange_rates import ExchangeRateUnavailable
        if isinstance(exc, ExchangeRateUnavailable):
            raise HTTPException(503, 'GBP/EUR reference pricing is unavailable. Retry the quote.') from exc
        raise
    for item in items:
        product = by_id[item.product_id]
        original = product['unit_price']
        product['original_unit_price'] = original
        product['original_currency'] = 'GBP'
        product['selected_currency'] = 'EUR'
        product['exchange_rate'] = rate
        product['exchange_rate_date'] = rate_date
        product['unit_price'] = (original * rate).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    return [by_id[item.product_id] for item in items], rate, rate_date


def quote(db, items, *, municipality_name, courier, lock=False):
    rows, rate, rate_date = product_quote(db, items, lock=lock)
    return rows, delivery_fee(municipality_name, courier), rate, rate_date
