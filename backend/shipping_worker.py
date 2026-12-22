"""Run separately from the web server. Production requires explicit opt-in."""
import argparse
import base64
import json
import time
from pathlib import Path

from . import dhl
from .account_database import account_connection, account_settings
from .order_email import send_order_status

LABELS = Path(__file__).resolve().parents[1] / 'local-artifacts' / 'dhl'


def create(config, row):
    if not dhl.enabled(config, row['payment_method']):
        raise ValueError('DHL payment method is not configured.')
    oid = row['order_id']
    payload = dhl.shipment(row, dhl.Parcel(**row['dispatch_state']['parcel']), config)
    LABELS.mkdir(parents=True, exist_ok=True)
    # Commit the claim BEFORE the HTTP request. Never repeat an ambiguous POST.
    with account_connection() as db:
        claimed = db.execute("""UPDATE public.customer_orders
            SET dispatch_state=dispatch_state || '{"phase":"sending"}'::jsonb
            WHERE order_id=%s AND status='processing' AND tracking_id IS NULL
              AND dispatch_state->>'phase'='queued' RETURNING order_id""", (oid,)).fetchone()
    if not claimed:
        return
    response = dhl.request(config, '/shipments', payload)
    code = dhl.waybill(response)
    with account_connection() as db:
        db.execute("""UPDATE public.customer_orders SET tracking_id=%s,
            dispatch_state='{"phase":"tracking"}'::jsonb
            WHERE order_id=%s AND dispatch_state->>'phase'='sending'""", (code, oid))
    for index, doc in enumerate(response.get('documents', [])):
        if doc.get('typeCode') == 'label':
            (LABELS / f'{oid}-{index}.pdf').write_bytes(base64.b64decode(doc['content'], validate=True))


def poll(config, row):
    status = dhl.track(config, row['tracking_id'], row['status'])
    if not status:
        return False
    with account_connection() as db:
        changed = db.execute("""UPDATE public.customer_orders SET status=%s,
            dispatch_state='{"phase":"notify"}'::jsonb
            WHERE order_id=%s AND status=%s AND tracking_id=%s
            AND dispatch_state->>'phase' IN ('tracking','notify')""",
            (status, row['order_id'], row['status'], row['tracking_id'])).rowcount
    if changed:
        notify(dict(row, status=status))
    return bool(changed)


def notify(row):
    with account_connection() as db:
        claimed = db.execute("""UPDATE public.customer_orders
            SET dispatch_state='{"phase":"emailing"}'::jsonb
            WHERE order_id=%s AND status=%s AND dispatch_state->>'phase'='notify'
            RETURNING order_id""", (row['order_id'], row['status'])).fetchone()
    if claimed:
        sent = send_order_status(row['email'], row['order_id'], row['status'], row['tracking_id'])
        with account_connection() as db:
            db.execute("""UPDATE public.customer_orders SET dispatch_state=jsonb_build_object('phase',%s::text)
                WHERE order_id=%s AND dispatch_state->>'phase'='emailing'""",
                ('tracking' if sent else 'notify', row['order_id']))
        return sent


def run_once(config):
    if not dhl.enabled(config):
        raise ValueError('Production configuration required.')
    with account_connection() as db:
        rows = db.execute("""SELECT o.order_id,o.status,o.tracking_id,o.dispatch_state,o.country,
            o.address,o.city,o.postal_code,o.phone,o.recipient_first_name,o.recipient_last_name,
            o.payment_method,o.total,u.email FROM public.customer_orders o
            JOIN public.users u ON u.user_id=o.user_id
            WHERE o.courier='dhl' AND o.dispatch_state IS NOT NULL
            AND (o.status<>'delivered' OR o.dispatch_state->>'phase' IN ('notify','emailing'))
            ORDER BY o.order_id""").fetchall()
    for row in rows:
        phase = row['dispatch_state']['phase']
        try:
            if phase == 'queued':
                create(config, row)
            elif phase == 'tracking':
                poll(config, row)
            elif phase == 'notify':
                if notify(row) is False and row['status'] == 'shipped':
                    poll(config, row)
            else:
                print('Review interrupted operation', row['order_id'], phase, flush=True)
        except Exception as exc:
            print('Review order', row['order_id'], phase, type(exc).__name__, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--production', action='store_true')
    group.add_argument('--check', action='store_true', help='Offline configuration check')
    group.add_argument('--sandbox', type=Path)
    args = parser.parse_args()
    if args.check:
        settings = account_settings()
        print('Production enabled:', dhl.enabled(settings))
        for method in ('cash', 'card'):
            missing = dhl.missing_settings(settings, method)
            print(method, 'missing or invalid:', ', '.join(missing) or 'none')
    elif args.sandbox:
        settings = account_settings()
        if settings.get('DHL_MODE') != 'test':
            parser.error('Set DHL_MODE=test and use test credentials.')
        response = dhl.request(settings, '/shipments', json.loads(args.sandbox.read_text(encoding='utf8')))
        dhl.waybill(response)
        print('Sandbox accepted the request. No order updated.')
    else:
        while True:
            run_once(account_settings())
            time.sleep(300)
