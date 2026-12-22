"""MyDHL Express. Only a staff packing approval can enqueue a production order."""
import base64
import http.client
import json
import re
from datetime import datetime, timezone

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Parcel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)
    weight: float = Field(gt=0)
    length: int = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    description: str = Field(min_length=1, max_length=70)
    planned: AwareDatetime


def missing_settings(config, payment=None):
    """Report field names only. Never print credentials or shipping addresses."""
    missing = [key for key in ('DHL_KEY', 'DHL_SECRET', 'DHL_ACCOUNT', 'DHL_PRODUCT')
               if not (config.get(key) or '').strip()]
    try:
        sender = json.loads(config.get('DHL_SHIPPER_JSON') or '')
        address = sender['postalAddress']
        contact = sender['contactInformation']
        required = [address[k] for k in ('postalCode', 'cityName', 'addressLine1')]
        required += [contact[k] for k in ('companyName', 'fullName', 'phone')]
        if address['countryCode'] != 'KV' or not all(isinstance(v, str) and v.strip() for v in required):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        missing.append('DHL_SHIPPER_JSON')
    for method in ([payment] if payment else ['cash', 'card']):
        key = 'DHL_' + method.upper() + '_SERVICES'
        try:
            services = json.loads(config.get(key) or '')
            if not isinstance(services, list) or not all(
                    isinstance(item, dict) and isinstance(item.get('serviceCode'), str)
                    and item['serviceCode'].strip() for item in services):
                raise ValueError
        except (ValueError, TypeError):
            missing.append(key)
    return missing


def enabled(config, payment=None):
    methods = [payment] if payment else ['cash', 'card']
    return config.get('DHL_MODE') == 'production' and any(
        not missing_settings(config, method) for method in methods)


def shipment(order, parcel, config):
    if order['country'].strip().casefold() not in ('kosovë', 'kosova', 'kosovo', 'kv', 'xk'):
        raise ValueError('Only domestic Kosovo shipments are supported.')
    sender = json.loads(config['DHL_SHIPPER_JSON'])
    if sender['postalAddress']['countryCode'] != 'KV':
        raise ValueError('Only domestic Kosovo shipments are supported.')
    if parcel.planned <= datetime.now(timezone.utc):
        raise ValueError('Choose a future shipping time.')
    name = order['recipient_first_name'] + ' ' + order['recipient_last_name']
    receiver = {
        'postalAddress': dict(addressLine1=order['address'], postalCode=order['postal_code'],
                              cityName=order['city'], countryCode='KV'),
        'contactInformation': dict(fullName=name, companyName=name, phone=order['phone']),
    }
    offset = parcel.planned.strftime('%z')
    data = {
        'plannedShippingDateAndTime': parcel.planned.strftime('%Y-%m-%dT%H:%M:%S GMT') +
                                      offset[:3] + ':' + offset[3:],
        'pickup': {'isRequested': False},
        'outputImageProperties': {'encodingFormat': 'pdf', 'imageOptions': [
            {'typeCode': 'label'}]},
        'productCode': config['DHL_PRODUCT'],
        'accounts': [{'typeCode': 'shipper', 'number': config['DHL_ACCOUNT']}],
        'customerDetails': {'shipperDetails': sender, 'receiverDetails': receiver},
        'customerReferences': [{'typeCode': 'CU', 'value': f"WEB-{order['order_id']}"}],
        'content': {'isCustomsDeclarable': False, 'unitOfMeasurement': 'metric',
                    'description': parcel.description,
                    'packages': [{'weight': parcel.weight,
                                  'dimensions': parcel.model_dump(include={'length','width','height'})}]},
    }
    # Require an explicit contract decision for cash or card on delivery.
    services = json.loads(config['DHL_' + order['payment_method'].upper() + '_SERVICES'])
    if not isinstance(services, list):
        raise ValueError('Missing payment agreement.')
    if services:
        data['valueAddedServices'] = [
            {key: float(order['total']) if value == '$TOTAL' else value for key, value in item.items()}
            for item in services
        ]
    return data


def request(config, path, body=None):
    mode = config['DHL_MODE']
    prefix = {'test': '/mydhlapi/test', 'production': '/mydhlapi'}[mode]
    token = base64.b64encode((config['DHL_KEY'] + ':' + config['DHL_SECRET']).encode()).decode()
    headers = {'Authorization': 'Basic ' + token, 'Content-Type': 'application/json',
               'Accept': 'application/json'}
    conn = http.client.HTTPSConnection('express.api.dhl.com', timeout=20)
    try:
        conn.request('GET' if body is None else 'POST', prefix + path,
                     None if body is None else json.dumps(body, allow_nan=False), headers)
        response = conn.getresponse()
        if response.status not in (200, 201):
            raise RuntimeError(f'DHL HTTP {response.status}')
        return json.load(response)
    finally:
        conn.close()


def waybill(response):
    code = response.get('shipmentTrackingNumber')
    if not isinstance(code, str) or not re.fullmatch('[0-9]{10}', code):
        raise ValueError('Missing DHL Express waybill.')
    return code


def progress(events, current):
    codes = {event.get('typeCode') for event in events}
    if 'OK' in codes and current in ('processing', 'shipped'):
        return 'delivered'
    if 'PU' in codes and current == 'processing':
        return 'shipped'
    return None


def track(config, code, current):
    if not re.fullmatch('[0-9]{10}', code):
        raise ValueError('Invalid waybill.')
    result = request(config, f'/shipments/{code}/tracking')
    for item in result['shipments']:
        if item.get('shipmentTrackingNumber') == code:
            return progress(item.get('events', []), current)
    raise ValueError('No matching shipment.')
