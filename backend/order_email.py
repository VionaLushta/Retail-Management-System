"""Order confirmations sent through the existing Gmail transport."""
from decimal import Decimal
from .email_service import send_email
from .email_templates import render_email

COURIER_NAMES = {'dhl':'DHL Express', 'posta_ks':'Posta e Kosovës', 'eds':'Express Postë e Shpejtë', 'albanian_courier':'Albanian Courier', 'lumi': 'Posta Lumi', 'mali': 'Posta Mali', 'ylli': 'Posta Ylli'}


def send_order_status(email, order_id, status):
    labels = {'confirmed': 'Konfirmuar', 'processing': 'Në përpunim', 'shipped': 'Dërguar',
              'delivered': 'Dorëzuar', 'cancelled': 'Anuluar', 'out_for_delivery': 'Ne dorezim', 'failed': 'Dorezimi nuk u krye'}
    subject = f'Porosia #{order_id} · {labels.get(status, status.replace('_',' ').capitalize())}'
    return send_email(email, subject, f'Statusi i porosisë #{order_id}: {labels.get(status, status.replace('_',' ').capitalize())}.')



def send_order_confirmation(customer, receipt, items):
    symbol = '\u20ac' if getattr(receipt,'currency',None)=='EUR' else '\u00a3'
    payment = 'me para në dorë' if receipt.payment_method == 'cash' else 'me kartë'
    summary = [
        f'Reference: {receipt.order_reference}',
        f'Numri i porosisë: #{receipt.order_id}',
        'Porosia juaj është regjistruar.',
    ]
    if receipt.courier:
        summary.append(f'Posta: {COURIER_NAMES[receipt.courier]}')
    discount = next((item.get('discount') for item in items if item.get('discount')), None)
    if discount and discount.get('code'):
        summary.append(f'Coupon applied: {discount["code"]} ({discount["percent"]}% off).')
    summary.append(f'Për t’u paguar në dorëzim: {symbol}{receipt.total:.2f} {payment}.')
    summary.append('Ky email konfirmon porosinë. Pagesa ende nuk është konfirmuar.')

    products = []
    for item in items:
        name = item['description'] or item['stock_code']
        price = Decimal(item['unit_price'])
        quantity = item['quantity']
        products.append(f'{name} × {quantity} · {symbol}{price:.2f} për copë · {symbol}{price * quantity:.2f}')

    total = f'Totali: {symbol}{receipt.total:.2f}'
    subject = f'Konfirmimi i porosisë #{receipt.order_id}'
    body = '\n'.join([subject, '', *summary, '', 'Produktet', *products, '', total])
    html = render_email(subject, summary, items=products, total=total)
    return send_email(customer['email'], subject, body, html=html)


def send_order_invoice(email, invoice):
    """Send the persisted operational invoice as a PDF after staff confirmation."""
    from .operations import render_invoice

    invoice_no = invoice['invoice_no']
    subject = f'Fatura {invoice_no} · Porosia #{invoice["order_id"]}'
    body = (f'Fatura {invoice_no} për porosinë #{invoice["order_id"]} është bashkëngjitur.\n'
            'Ky është dokument jo-fiskal.')
    return send_email(email, subject, body,
                      html=render_email(subject, (body.splitlines())),
                      attachments=[(f'{invoice_no}.pdf', render_invoice(invoice), 'application/pdf')])


def send_confirmed_invoice(email, order_id, actor):
    """Load the committed invoice after its confirmation trigger has run."""
    from .account_database import account_connection
    from .operations import invoice_data

    with account_connection() as db:
        invoice = invoice_data(db, order_id, actor)
    return send_order_invoice(email, invoice)


def send_payment_confirmation(email, invoice, amount):
    symbol = '\u20ac' if invoice['currency'] == 'EUR' else '\u00a3'
    subject = f'Konfirmimi i pagesës · Porosia #{invoice["order_id"]}'
    body = (f'Pagesa prej {symbol}{Decimal(amount):.2f} për porosinë '
            f'#{invoice["order_id"]} është regjistruar. Fatura {invoice["invoice_no"]}.')
    return send_email(email, subject, body, html=render_email(subject, (body,)))


def send_shipping_confirmation(email, order_id, tracking_reference):
    subject = f'Porosia #{order_id} · Dërguar'
    body = (f'Porosia #{order_id} është dërguar. '
            f'Referenca e gjurmimit: {tracking_reference}.')
    return send_email(email, subject, body)
