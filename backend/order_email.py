"""Order confirmations sent through the existing Gmail transport."""
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from .email_service import send_email

COURIER_NAMES = {'dhl': 'DHL Express', 'posta_ks': 'Posta e Kosovës',
                 'eds': 'Express Postë e Shpejtë', 'albanian_courier': 'Albanian Courier'}


def send_order_status(email, order_id, status, tracking_id=None):
    if status in ('shipped', 'delivered'):
        shipped = status == 'shipped'
        state = 'është nisur' if shipped else 'është dorëzuar'
        subject = f'Porosia #{order_id} {state}'
        message = (f'Korrieri është nisur për t’ju sjellë porosinë #{order_id}.'
                   if shipped else f'Korrieri e ka dorëzuar porosinë tuaj #{order_id}.')
        if tracking_id:
            message += f'\nDHL Express tracking ID: {tracking_id}'
        return send_email(email, subject, f'Përshëndetje,\n\n{message}\n\nFaleminderit që bletë tek ne!')
    labels = {'confirmed': 'Konfirmuar', 'processing': 'Në përpunim', 'cancelled': 'Anuluar'}
    subject = f'Porosia #{order_id} · {labels[status]}'
    return send_email(email, subject, f'Statusi i porosisë #{order_id}: {labels[status]}.')


def send_order_confirmation(customer, receipt, checkout, items):
    delivery = checkout.delivery
    recipient = f'{delivery.first_name} {delivery.last_name}' if delivery else (
        f"{customer['first_name']} {customer['last_name']}"
    )
    address = ', '.join((checkout.address, checkout.city, checkout.postal_code, checkout.country))
    location = checkout.location
    query = f'{location.latitude},{location.longitude}' if location else address
    map_url = 'https://www.google.com/maps/search/?' + urlencode({'api': '1', 'query': query})
    payment = 'me para në dorë' if receipt.payment_method == 'cash' else 'me kartë'
    summary = [
        f'Numri i porosisë: #{receipt.order_id}',
        f'ID e klientit: {receipt.customer_id}',
        f'Marrësi: {recipient}',
        f'Telefoni: {checkout.phone}',
        f'Adresa: {address}',
    ]
    if receipt.courier:
        summary.append(f'Posta: {COURIER_NAMES[receipt.courier]}')
    summary.append(f'Për t’u paguar në dorëzim: £{receipt.total:.2f} {payment}.')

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
