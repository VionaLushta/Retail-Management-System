"""Native catalog quotes for EUR checkout. No exchange rate is inferred."""
from decimal import Decimal
import os

from fastapi import HTTPException

from .kosovo import municipality, phone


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


def quote(db, items, *, lock=False):
    raw_fee=os.getenv('RETAIL_EUR_DELIVERY_FEE')
    try:
        fee=Decimal(raw_fee)
        if not fee.is_finite() or not 0<=fee<=Decimal('9999999999.99') or fee!=fee.quantize(Decimal('.01')):
            raise ValueError
    except (TypeError,ValueError,ArithmeticError) as exc:
        raise HTTPException(503,'EUR delivery pricing is unavailable.') from exc
    locking = ' ORDER BY product_id FOR NO KEY UPDATE' if lock else ''
    rows=db.execute("""
        SELECT product_id,stock_code,description,unit_price_eur AS regular_eur,
               round(unit_price_eur*(100-coalesce(
                 CASE WHEN promotion_kind='percent'
                    AND (promotion_starts_at IS NULL OR promotion_starts_at<=statement_timestamp())
                    AND (promotion_ends_at IS NULL OR promotion_ends_at>statement_timestamp())
                    AND coalesce((catalog_metadata->>'promotion_enabled')::boolean,true)
                 THEN promotion_value END,0))/100,2) AS unit_price
        FROM public.products
        WHERE product_id=ANY(%s) AND is_active AND NOT inventory_discontinued
          AND unit_price_eur IS NOT NULL AND stock_code NOT IN ('D','POST')
    """ + locking,([item.product_id for item in items],)).fetchall()
    by_id={row['product_id']:row for row in rows}
    if any(item.product_id not in by_id or by_id[item.product_id]['unit_price']<=0 for item in items):
        raise HTTPException(409,'An item has no valid native EUR price.')
    return rows,fee
