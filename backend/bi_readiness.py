"""On-demand readiness checks for live BI, without storing candidate models."""
from datetime import datetime, timedelta, timezone

from . import bi_live


def check(db):
    profile = bi_live.capabilities(db)
    stock = db.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_attribute WHERE attrelid='public.products'::regclass
            AND attname='stock_quantity' AND NOT attisdropped
            AND has_column_privilege(current_user,attrelid,attnum,'SELECT')
        ) AS available
    """).fetchone()['available']
    result = {'orders_available': profile['ready'], 'stock_available': stock,
              'returns_available': bi_live.returns_available(db), 'checks': None, 'evaluations': [],
              'checked_at': datetime.now(timezone.utc)}
    if not profile['ready']:
        return result

    today = result['checked_at'].date()
    end = today-timedelta(days=1)
    params = {**bi_live.period(end-timedelta(days=364),end),
              'native_currency':profile['native_currency']}
    result['checks'] = db.execute(f"""
        WITH orders AS ({bi_live.order_window(db,params)})
        SELECT count(*) AS orders, count(*) FILTER (WHERE status='cancelled') AS cancelled,
            count(*) FILTER (WHERE jsonb_typeof(items) IS DISTINCT FROM 'array'
                               OR items='[]'::jsonb) AS invalid_item_arrays,
            count(*) FILTER (WHERE total IS NULL OR total<=0) AS invalid_totals,
            count(*) FILTER (WHERE status IS NULL OR status NOT IN
                ('pending','confirmed','processing','shipped','delivered','cancelled')) AS invalid_status
        FROM orders
    """, {**params, 'stop':today+timedelta(days=1)}).fetchone()
    if any(result['checks'][field] for field in ('invalid_item_arrays','invalid_totals','invalid_status')):
        return result

    daily = bi_live.order_series(db,params)
    for horizon in (7,30,90):
        evaluation = bi_live.evaluate_orders(daily,horizon)
        metrics = evaluation['evaluation']
        result['evaluations'].append({
            'horizon':horizon,'calendar_days':len(daily),'minimum_days':56+horizon,
            'ready':bool(metrics and metrics['selection_folds'] and metrics['model']['wape_pct'] is not None),
            'model':evaluation.get('model'),'evaluation':metrics,
        })
    return result
