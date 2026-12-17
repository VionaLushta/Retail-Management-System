"""Read-only live order facts and stock capability detection."""
from datetime import date, datetime, timedelta, timezone

from .bi_analytics import PRODUCT
from .bi_models import forecast as forecast_series
from .bi_stock import project_demand, shortage

ORDER_FIELDS = ['order_id', 'created_at', 'status', 'items', 'total']


def capabilities(db):
    columns = {row['name']: row['readable'] for row in db.execute("""
        SELECT a.attname AS name, has_column_privilege(current_user,c.oid,a.attnum,'SELECT') AS readable
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relname='customer_orders'
          AND a.attname=ANY(%s) AND NOT a.attisdropped
    """, ([*ORDER_FIELDS,'currency'],)).fetchall()}
    return {'ready': all(columns.get(field,False) for field in ORDER_FIELDS) and columns.get('currency',True),
            'native_currency': 'currency' in columns}

def returns_available(db):
    return db.execute("""
        SELECT coalesce(bool_and(has_column_privilege(current_user,c.oid,a.attnum,'SELECT')),false)
            AND count(*)=5 AS ready
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relname='order_returns' AND NOT a.attisdropped
          AND a.attname IN ('order_id','product_id','quantity','restock','received_at')
    """).fetchone()['ready']


def available(db):
    return capabilities(db)['ready']

def period(start, end):
    end = end or datetime.now(timezone.utc).date()
    start = start or end-timedelta(days=29)
    if not date(1900,1,1) <= start <= end < date.max or (end-start).days >= 366:
        raise ValueError('Select a live period of up to 366 days.')
    return {'start': start, 'end': end, 'stop': end+timedelta(days=1)}


ORDER_WINDOW = """
  SELECT o.order_id,o.created_at,o.status,{currency} AS currency,o.total,o.items
  FROM public.customer_orders o
  WHERE o.created_at >= (%(start)s::timestamp AT TIME ZONE 'UTC')
    AND o.created_at < (%(stop)s::timestamp AT TIME ZONE 'UTC')
"""


def order_window(db, params):
    native = params.get('native_currency')
    if native is None:
        native = capabilities(db)['native_currency']
    return ORDER_WINDOW.format(currency='o.currency' if native else "'GBP'::text")


def report(db, params):
    rows = db.execute(f"""
        WITH orders AS ({order_window(db,params)}), units AS (
            SELECT o.order_id, sum(line.quantity) AS units
            FROM orders o CROSS JOIN LATERAL
                jsonb_to_recordset(o.items) AS line(quantity integer) GROUP BY o.order_id
        )
        SELECT (created_at AT TIME ZONE 'UTC')::date AS date, currency,
               count(*) FILTER (WHERE status<>'cancelled') AS invoices,
               coalesce(sum(total) FILTER (WHERE status<>'cancelled'),0) AS order_value,
               coalesce(sum(units.units) FILTER (WHERE status<>'cancelled'),0) AS units,
               count(*) FILTER (WHERE status='cancelled') AS cancelled
        FROM orders LEFT JOIN units USING(order_id) GROUP BY 1,2 ORDER BY 1,2
    """, params).fetchall()
    if not returns_available(db):
        return rows
    native = params.get('native_currency')
    if native is None:
        native = capabilities(db)['native_currency']
    currency = 'o.currency' if native else "'GBP'::text"
    returns = db.execute(f"""
        SELECT (r.received_at AT TIME ZONE 'UTC')::date AS date, {currency} AS currency,
            sum(r.quantity) AS returned_units,
            coalesce(sum(r.quantity) FILTER (WHERE r.restock),0) AS restocked_units
        FROM public.order_returns r JOIN public.customer_orders o USING(order_id)
        WHERE r.received_at>=(%(start)s::timestamp AT TIME ZONE 'UTC')
          AND r.received_at<(%(stop)s::timestamp AT TIME ZONE 'UTC')
        GROUP BY 1,2
    """, params).fetchall()
    merged = {(row['date'],row['currency']): row | {'returned_units':0,'restocked_units':0}
              for row in rows}
    for row in returns:
        key = row['date'], row['currency']
        merged.setdefault(key, {'date':key[0],'currency':key[1],'invoices':0,
                                'order_value':0,'units':0,'cancelled':0}).update(row)
    return [merged[key] for key in sorted(merged)]


def order_series(db, params):
    observed = db.execute(f"""
        WITH orders AS ({order_window(db,params)})
        SELECT (created_at AT TIME ZONE 'UTC')::date AS date, count(*) AS orders
        FROM orders WHERE status<>'cancelled' GROUP BY 1 ORDER BY 1
    """, params).fetchall()
    if not observed:
        return []
    orders = {row['date']: row['orders'] for row in observed}
    first = observed[0]['date']
    return [{'date': first+timedelta(days=i), 'sales_gbp': orders.get(first+timedelta(days=i),0)}
            for i in range((params['stop']-first).days)]


def forecast(db, params, horizon):
    return evaluate_orders(order_series(db,params),horizon)


def evaluate_orders(daily,horizon):
    result = forecast_series(daily,horizon)
    result['observation_days'] = len(daily)
    for row in result['rows']:
        row['predicted_orders'] = row.pop('predicted_gbp')
    if not result['rows']:
        result['explanation'] = f'{len(daily)} calendar days available. The forecast requires {56+horizon} days.'
    return result


def inventory(db, params, horizon):
    demand = db.execute(f"""
        WITH orders AS ({order_window(db,params)}), daily AS (
            SELECT item.product_id, (created_at AT TIME ZONE 'UTC')::date AS day, sum(item.quantity) AS units
            FROM orders o CROSS JOIN LATERAL
                jsonb_to_recordset(o.items) AS item(product_id bigint,quantity integer)
            WHERE o.status<>'cancelled' AND item.quantity>0 GROUP BY 1,2
        ), by_product AS (
            SELECT product_id,min(day) AS first_day,jsonb_object_agg(day,units) AS observed
            FROM daily GROUP BY product_id
        )
        SELECT {PRODUCT}, (to_jsonb(p)->>'stock_quantity')::bigint AS stock,
               (to_jsonb(p)->>'inventory_incoming')::bigint AS incoming,
               (to_jsonb(p)->>'inventory_order_reserved')::bigint AS reserved_orders,
               (to_jsonb(p)->>'inventory_manual_reserved')::bigint AS reserved_manual,
               (to_jsonb(p)->>'inventory_expected_date')::date AS expected,
               (to_jsonb(p)->>'stock_updated_at')::timestamptz AS stock_updated_at,
               first_day,observed
        FROM public.products p LEFT JOIN by_product USING(product_id)
        WHERE p.is_active AND NOT coalesce((to_jsonb(p)->>'inventory_discontinued')::boolean,false)
    """, params).fetchall()
    snapshot = datetime.now(timezone.utc).date()
    for row in demand:
        first = row.pop('first_day')
        observed = row.pop('observed')
        if first is None:
            row.update(predicted_units=None, shortage_units=None, shortage_date=None,
                       shortage_with_incoming=None, model=None, observation_days=0,
                       action='No observed order demand in this window.')
            continue
        days = (params['stop']-first).days
        series = [observed.get((first+timedelta(days=i)).isoformat(),0) for i in range(days)]
        # Align weekday predictions to the stock snapshot, even for a retrospective training window.
        offset = (snapshot-params['stop']).days % 7 if len(series)>=28 else 0
        projection, model = project_demand(series,horizon+offset)
        projection = projection[offset:]
        primary = shortage(projection,row['stock'],snapshot)
        with_arrival = shortage(projection,row['stock'],snapshot,row['incoming'],row['expected'])
        row.update(primary, predicted_units=round(sum(projection),2), model=model, observation_days=days,
                   shortage_with_incoming=with_arrival['shortage_units'] if row['incoming'] else None)
    demand.sort(key=lambda row: (row['shortage_date'] or date.max,-(row['shortage_units'] or 0),
                                 -(row['predicted_units'] or 0),row['product_id']))
    return {'rows': demand[:100], 'evaluation': None, 'snapshot_date': snapshot,
            'explanation': 'Projected demand uses completed UTC order days. Shortages start from the current available stock snapshot. '
                           'Scheduled receipts are shown as a separate scenario. Live shortage accuracy has not been measured.'}