"""Order confirmations sent through the existing Gmail transport."""
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from .email_service import send_email

COURIER_NAMES = {'lumi': 'Posta Lumi', 'mali': 'Posta Mali', 'ylli': 'Posta Ylli'}


def send_order_confirmation(customer, receipt, checkout, items):
    delivery = checkout.delivery
    recipient = f'{delivery.first_name} {delivery.last_name}' if delivery else (
        f"{customer['first_name']} {customer['last_name']}"
    )
    address = ', '.join((checkout.address, checkout.city, checkout.postal_code, checkout.country))
    map_url = 'https://www.google.com/maps/search/?' + urlencode({'api': '1', 'query': address})
    payment = 'Cash' if receipt.payment_method == 'cash' else 'Card'
    summary = [
        f'Numri i porosisë: #{receipt.order_id}',
        f'ID e klientit: {receipt.customer_id}',
        f'Marrësi: {recipient}',
        f'Telefoni: {checkout.phone}',
        f'Adresa: {address}',
    ]
    if receipt.courier:
        summary.append(f'Posta e testimit: {COURIER_NAMES[receipt.courier]}')
    summary.append(f'Pagesa në dorëzim: {payment}')

    products = []
    for item in items:
        name = item['description'] or item['stock_code']
        price = Decimal(item['unit_price'])
        quantity = item['quantity']
        products.append(f'{name} × {quantity} · £{price:.2f} për copë · £{price * quantity:.2f}')

    total = f'Totali: £{receipt.total:.2f}'
    subject = f'Konfirmimi i porosisë #{receipt.order_id}'
    body = '\n'.join([subject, '', *summary, '', 'Produktet', *products, '', total])
    html = f'<h1>{escape(subject)}</h1>'
    html += ''.join(f'<p>{escape(line)}</p>' for line in summary)
    if len(map_url) <= 2048:
        body += f'\n\nHape adresën në Google Maps: {map_url}'
        html += f'<p><a href="{escape(map_url)}">Hape adresën në Google Maps</a></p>'
    html += '<h2>Produktet</h2><ul>'
    html += ''.join(f'<li>{escape(product)}</li>' for product in products)
    html += f'</ul><p><strong>{escape(total)}</strong></p>'
    return send_email(customer['email'], subject, body, html=html)
