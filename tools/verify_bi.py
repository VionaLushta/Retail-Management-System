"""Run the analytics verification separately from fixture-only tests."""
import argparse
from contextlib import contextmanager
from datetime import timedelta
from time import perf_counter

from backend import bi_analytics as analytics
from backend.database import read_only_connection


def verify():
    checks = (
        *((f'Forecast {h} days', lambda db, p, h=h: analytics.sales_forecast(db, p, h))
          for h in (7, 30, 90)),
        ('RFM', analytics.segmentation),
        ('Recommendations', lambda db, p: analytics.recommendations(db, p, db.execute("""
             SELECT customer_id FROM public.invoices WHERE customer_id IS NOT NULL
             GROUP BY 1 HAVING count(*) BETWEEN 8 AND 12 ORDER BY count(*) DESC,1 LIMIT 1
         """).fetchone()['customer_id'])),
        ('Basket', analytics.basket),
        *((f'Inventory {h} days', lambda db, p, h=h: analytics.inventory(db, p, h))
          for h in (7, 30, 90)),
        ('ABC', analytics.abc),
        ('Anomalies', analytics.anomalies),
        ('Reports', analytics.daily_sales),
    )
    for label, check in checks:
        started = perf_counter()
        with contextmanager(read_only_connection)() as db:
            result = check(db, analytics.window(db, None, None))
        rows = result['rows'] if isinstance(result, dict) else result
        assert isinstance(rows, list) and rows, label
        if label == "RFM":
            assert len({row["segment"] for row in rows}) == len(rows)
            assert all(row["frequency"] >= 1 for row in result["members"])
        elif label == "Basket":
            assert all(0 < row["support"] <= 1 and row["together"] >= 3 for row in rows)
        elif label == "Recommendations":
            assert len({row["product_id"] for row in rows}) == len(rows)
        elif label.startswith("Inventory"):
            assert all(row["stock"] is not None or row["shortage_units"] is None for row in rows)
        elif label == "ABC":
            assert all(a["cumulative_pct"] <= b["cumulative_pct"] for a, b in zip(rows, rows[1:]))
        elif label == "Anomalies":
            assert all(row["score"] >= 3.5 and row["reasons"] for row in rows)
        print(f'{label}: {len(rows)} rows, {perf_counter()-started:.2f}s', flush=True)
        if isinstance(result, dict):
            for key in ('model', 'evaluation', 'coverage'):
                if key in result:
                    print(f'  {key}: {result[key]}', flush=True)


def verify_ranking(*, days_before=0):
    """Evaluate top 25 candidates against novel purchases in the next 30 days."""
    with contextmanager(read_only_connection)() as db:
        window = analytics.window(db, None, None)
        window['stop'] -= timedelta(days=days_before)
        window['end'] -= timedelta(days=days_before)
        split = window['stop']-timedelta(days=30)
        training = {'start': split-timedelta(days=120), 'end': split-timedelta(days=1), 'stop': split}
        holdout = {**window, 'start': split}
        sample = db.execute(f"""
            WITH purchases AS ({analytics.PURCHASES})
            SELECT customer_id, array_agg(DISTINCT product_id) AS seen
            FROM purchases WHERE customer_id IS NOT NULL GROUP BY customer_id
            HAVING count(DISTINCT invoice_id)>=3 ORDER BY md5(customer_id::text) LIMIT 20
        """, training).fetchall()
        actuals = db.execute(f"""
            WITH purchases AS ({analytics.PURCHASES})
            SELECT customer_id, array_agg(DISTINCT product_id) AS bought
            FROM purchases WHERE customer_id=ANY(%(ids)s) GROUP BY customer_id
        """, {**holdout, 'ids': [row['customer_id'] for row in sample]}).fetchall()
    future = {row['customer_id']: set(row['bought']) for row in actuals}
    scores = {name: [] for name in ('previous','hybrid','popularity','items','peers')}
    for row in sample:
        customer = row['customer_id']
        novel = future.get(customer, set()) - set(row['seen'])
        if not novel:
            continue
        with contextmanager(read_only_connection)() as db:
            ranked = analytics.recommendation_variants(db, training, customer, ('hybrid','popularity','items','peers'))
            ranked['previous'] = analytics.previous_recommendations(db, training, customer)
            for name, values in scores.items():
                recommendations = ranked[name]
                hits = sum(item['product_id'] in novel for item in recommendations)
                values.append((hits/25, hits/len(novel)))
    print(f'Recommendation holdout: {split} to {window["end"]}; '
          f'{len(scores["hybrid"])} eligible of {len(sample)} training-selected customers.')
    for name, values in scores.items():
        if values:
            print(f'  {name}: macro precision@25 {sum(p for p,r in values)/len(values):.2%}; '
                  f'macro recall@25 {sum(r for p,r in values)/len(values):.2%}', flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--ranking', action='store_true', help='Also evaluate a historical recommendation holdout.')
    args = parser.parse_args()
    if not args.live:
        parser.error('Pass --live to query the configured read-only PostgreSQL database.')
    verify()
    if args.ranking:
        verify_ranking(days_before=30)
        verify_ranking()
