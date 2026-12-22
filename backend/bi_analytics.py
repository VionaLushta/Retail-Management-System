"""Read-only invoice analytics against the existing PostgreSQL schema."""
from datetime import timedelta

from .bi_models import errors, forecast

# Cancellation invoices, free lines and returns are excluded from purchase demand.
PURCHASES = """
    SELECT i.invoice_id, i.invoice_date, i.customer_id, l.product_id,
           l.quantity, l.quantity * l.unit_price AS sales
    FROM public.invoices i JOIN public.invoice_items l USING (invoice_id)
    WHERE i.invoice_date >= %(start)s AND i.invoice_date < %(stop)s
      AND i.invoice_no NOT LIKE 'C%%' AND i.invoice_no NOT LIKE 'WEB-%%' AND i.invoice_no NOT LIKE 'RMS-ORDER-%%'
      AND (to_jsonb(i)->>'order_id') IS NULL AND l.quantity > 0 AND l.unit_price > 0
"""
PRODUCT = "p.product_id, p.stock_code, coalesce(nullif(p.description,''), p.stock_code) AS product"


def window(db, start, end, *, complete_only=True):
    bounds = db.execute("""SELECT min(invoice_date)::date AS first,
        max(invoice_date)::date AS last FROM public.invoices i
        WHERE invoice_no NOT LIKE 'WEB-%' AND invoice_no NOT LIKE 'RMS-ORDER-%' AND (to_jsonb(i)->>'order_id') IS NULL""").fetchone()
    if bounds['last'] is None:
        return None
    # The source ends mid-day. Exclude that day from default model evaluation.
    latest = bounds['last'] - timedelta(days=1) if complete_only else bounds['last']
    end = min(end or latest, latest)
    start = max(start or end-timedelta(days=364), bounds['first'])
    if start > end:
        return None
    if (end-start).days >= 731:
        raise ValueError('Select a date range of at most 731 days.')
    return dict(start=start, end=end, stop=end+timedelta(days=1))


def daily_sales(db, params):
    return db.execute(f"""
        WITH purchases AS ({PURCHASES}), daily AS (
            SELECT invoice_date::date AS day, sum(sales) AS sales_gbp,
                   count(DISTINCT invoice_id) AS invoices, sum(quantity) AS units
            FROM purchases GROUP BY 1
        )
        SELECT calendar.day::date AS date, coalesce(sales_gbp,0) AS sales_gbp,
               coalesce(invoices,0) AS invoices, coalesce(units,0) AS units
        FROM generate_series(%(start)s::timestamp,%(end)s::timestamp,interval '1 day') AS calendar(day)
        LEFT JOIN daily ON daily.day=calendar.day::date ORDER BY calendar.day
    """, params).fetchall()


def sales_forecast(db, params, horizon):
    daily = daily_sales(db, params)
    return {**forecast(daily, horizon), 'history': daily}


def segmentation(db, params):
    result = db.execute(f"""
        WITH purchases AS ({PURCHASES}), rfm AS (
            SELECT customer_id, %(end)s::date-max(invoice_date)::date AS recency_days,
                   count(DISTINCT invoice_id) AS frequency, sum(sales) AS monetary_gbp
            FROM purchases WHERE customer_id IS NOT NULL GROUP BY customer_id
        ), scored AS (
            SELECT *, percent_rank() OVER(ORDER BY monetary_gbp) AS spend_rank FROM rfm
        ), segments AS (
            SELECT *, CASE WHEN recency_days>90 THEN 'Inactive'
                           WHEN frequency=1 AND recency_days<=30 THEN 'New'
                           WHEN spend_rank>=0.8 THEN 'High value'
                           WHEN frequency>=3 AND recency_days<=60 THEN 'Loyal'
                           ELSE 'Other' END AS segment FROM scored
        ), summary AS (
            SELECT segment, count(*) AS customers, round(avg(recency_days),1) AS avg_recency_days,
                   round(avg(frequency),1) AS avg_frequency, sum(monetary_gbp) AS sales_gbp
            FROM segments GROUP BY segment
        ), members AS (
            SELECT customer_id::text AS customer_id, segment, recency_days, frequency, monetary_gbp
            FROM segments WHERE %(segment)s::text IS NULL OR segment=%(segment)s
            ORDER BY monetary_gbp DESC,customer_id LIMIT 100
        )
        SELECT (SELECT coalesce(jsonb_agg(summary ORDER BY customers DESC,segment),'[]') FROM summary) AS rows,
               (SELECT coalesce(jsonb_agg(members ORDER BY monetary_gbp DESC,customer_id),'[]') FROM members) AS members
    """, {'segment': None, **params}).fetchone()
    return result


BASKETS = """
    , distinct_items AS (SELECT DISTINCT invoice_id, product_id FROM purchases),
    sizes AS (SELECT invoice_id, count(*) AS size, array_agg(product_id ORDER BY product_id) AS products FROM distinct_items GROUP BY invoice_id),
    items AS (SELECT d.* FROM distinct_items d JOIN sizes s USING (invoice_id) WHERE s.size<=30),
    counts AS (SELECT product_id, count(*) AS invoices FROM items GROUP BY product_id),
    coverage AS (SELECT count(*) FILTER (WHERE size<=30) AS eligible,
                        count(*) FILTER (WHERE size>30) AS excluded FROM sizes)
"""


def basket(db, params):
    return db.execute(f"""
        WITH purchases AS ({PURCHASES}) {BASKETS}, pairs AS (
            SELECT products[a] AS a, products[b] AS b, count(*) AS together
            FROM (SELECT products FROM sizes WHERE size BETWEEN 2 AND 30) baskets
            CROSS JOIN LATERAL generate_subscripts(products,1) AS a
            CROSS JOIN LATERAL generate_series(a+1,cardinality(products)) AS b
            GROUP BY 1,2 HAVING count(*)>=3 ORDER BY together DESC,1,2 LIMIT 50
        ), enriched AS (
        SELECT a AS product_id, b AS paired_product_id,
               coalesce(p.description,p.stock_code) AS product,
               coalesce(q.description,q.stock_code) AS paired_product,
               together, round(together::numeric/nullif(eligible,0),4) AS support,
               round(together::numeric/ca.invoices,4) AS confidence_a_to_b,
               round(together::numeric/ cb.invoices,4) AS confidence_b_to_a,
               round(together::numeric*eligible/ca.invoices/cb.invoices,3) AS lift
        FROM pairs JOIN public.products p ON p.product_id=a
        JOIN public.products q ON q.product_id=b
        JOIN counts ca ON ca.product_id=a JOIN counts cb ON cb.product_id=b
        CROSS JOIN coverage
        )
        SELECT (SELECT coalesce(jsonb_agg(enriched ORDER BY together DESC,product_id,paired_product_id),'[]')
                FROM enriched) AS rows, to_jsonb(coverage) AS coverage FROM coverage
    """, params).fetchone()


def previous_recommendations(db, params, customer_id):
    return db.execute(f"""
        WITH purchases AS ({PURCHASES}) {BASKETS},
        history AS (SELECT DISTINCT product_id FROM purchases WHERE customer_id=%(customer_id)s),
        signals AS (
            SELECT a AS prior, b AS candidate, count(*) AS together
            FROM sizes
            CROSS JOIN LATERAL unnest(products) AS a JOIN history h ON h.product_id=a
            CROSS JOIN LATERAL unnest(products) AS b
            WHERE size<=30 AND NOT EXISTS (SELECT 1 FROM history WHERE product_id=b)
            GROUP BY 1,2 HAVING count(*)>=3
        )
        SELECT {PRODUCT}, p.is_active AS active, count(*) AS matching_past_products, sum(together) AS pair_count,
               round(sum(together::numeric/c.invoices),4) AS affinity_score
        FROM signals JOIN counts c ON c.product_id=prior
        JOIN public.products p ON p.product_id=candidate
        GROUP BY p.product_id ORDER BY affinity_score DESC,p.product_id LIMIT 25
    """, {**params, 'customer_id': customer_id}).fetchall()


def recommendations(db, params, customer_id, *, variant='peers'):
    return recommendation_variants(db, params, customer_id, (variant,))[variant]


def recommendation_variants(db, params, customer_id, variants):
    from .bi_recommend import rank_products

    interactions = db.execute(f"""
        WITH purchases AS ({PURCHASES}), customer_items AS (
            SELECT customer_id,array_agg(DISTINCT product_id) AS products
            FROM purchases WHERE customer_id IS NOT NULL GROUP BY customer_id
        )
        SELECT * FROM customer_items
    """, params).fetchall()
    ranked = rank_products(interactions, customer_id, variants)
    ids = list({row['product_id'] for rows in ranked.values() for row in rows})
    details = {row['product_id']: row for row in db.execute(f"""
        SELECT {PRODUCT},p.is_active AS active FROM public.products p WHERE p.product_id=ANY(%s)
    """, (ids,)).fetchall()}
    return {name: [details[row['product_id']] | row for row in rows if row['product_id'] in details]
            for name, rows in ranked.items()}

def inventory(db, params, horizon):
    days = (params['stop']-params['start']).days
    if days < 28:
        return {'rows': [], 'evaluation': None}
    windows = (28, 14, 56)
    # Select on older blocks, then score exactly once on the final horizon.
    folds = [fold for fold in (1, 2)
             if days >= max(windows)+(fold+1)*horizon]
    columns = []
    for fold in (0, *folds):
        end = fold*horizon
        columns.append(f"""coalesce(sum(quantity) FILTER
            (WHERE invoice_date >= %(stop)s::date-{end+horizon}
               AND invoice_date < %(stop)s::date-{end}),0) AS actual_{fold}""")
        for length in windows:
            columns.append(f"""coalesce(sum(quantity) FILTER
                (WHERE invoice_date >= %(stop)s::date-{end+horizon+length}
                   AND invoice_date < %(stop)s::date-{end+horizon}),0) AS train_{fold}_{length}""")
    for length in windows:
        columns.append(f"""coalesce(sum(quantity) FILTER
            (WHERE invoice_date >= %(stop)s::date-{length}),0) AS recent_{length}""")
    rows = db.execute(f"""
        WITH purchases AS ({PURCHASES}), demand AS (
            SELECT product_id, {', '.join(columns)}
            FROM purchases WHERE invoice_date >= %(stop)s::date-%(lookback)s GROUP BY product_id
        )
        SELECT {PRODUCT}, p.is_active, (to_jsonb(p)->>'stock_quantity')::bigint AS stock, demand.*
        FROM demand JOIN public.products p USING (product_id)
    """, {**params, 'lookback': max(windows)+(max(folds, default=0)+1)*horizon}).fetchall()
    selected = min(windows, key=lambda length: sum(
        abs(row[f'actual_{fold}']-row[f'train_{fold}_{length}']*horizon/length)
        for row in rows for fold in folds))
    evaluation = None
    if rows and days >= 28+horizon:
        # Match the previous evaluation population: SKUs observed in the holdout or its 28-day lead-in.
        cohort = [row for row in rows if row['actual_0'] or row['train_0_28']]
        if cohort:
            actual = [row['actual_0'] for row in cohort]
            candidates = {str(length): errors(actual, [row[f'train_0_{length}']*horizon/length for row in cohort])
                          for length in windows if days >= length+horizon}
            evaluation = {**candidates[str(selected)], 'previous': candidates['28'],
                          'candidates': candidates, 'products': len(cohort), 'selection_folds': len(folds),
                          'start': params['stop']-timedelta(days=horizon), 'end': params['end']}
    output = []
    for row in rows:
        if not row[f'recent_{selected}']:
            continue
        demand = round(row[f'recent_{selected}']*horizon/selected, 2)
        output.append({key: row[key] for key in ('product_id','stock_code','product','stock')}
                      | {'predicted_units': demand, 'shortage_units':
                         None if row['stock'] is None else max(0, round(demand-row['stock'], 2))})
    output.sort(key=lambda row: (-(row['shortage_units'] or 0), -row['predicted_units'], row['product_id']))
    return {'rows': output[:100], 'evaluation': evaluation, 'model': f'{selected}-day rolling demand',
            'explanation': f'Average daily purchase units over {selected} days, scaled to the forecast horizon. '
                           f'Window selection used {len(folds)} earlier holdouts. Current stock is a separate snapshot.'}

def abc(db, params):
    return db.execute(f"""
        WITH purchases AS ({PURCHASES}), totals AS (
            SELECT product_id,sum(sales) AS sales_gbp FROM purchases GROUP BY product_id
        ), ranked AS (
            SELECT *, sum(sales_gbp) OVER() AS total,
                   sum(sales_gbp) OVER(ORDER BY sales_gbp DESC,product_id) AS cumulative
            FROM totals
        ), classified AS (
            SELECT product_id, sales_gbp, round(100*cumulative/total,2) AS cumulative_pct,
                   CASE WHEN (cumulative-sales_gbp)/total<0.8 THEN 'A'
                        WHEN (cumulative-sales_gbp)/total<0.95 THEN 'B' ELSE 'C' END AS class
            FROM ranked
        ), summary AS (
            SELECT class, count(*) AS products, sum(sales_gbp) AS sales_gbp
            FROM classified GROUP BY class
        ), results AS (
            SELECT {PRODUCT}, sales_gbp, cumulative_pct, class
            FROM classified JOIN public.products p USING(product_id)
            WHERE %(abc_class)s::text IS NULL OR class=%(abc_class)s
            ORDER BY sales_gbp DESC,p.product_id LIMIT 100
        )
        SELECT (SELECT coalesce(jsonb_agg(summary ORDER BY class),'[]') FROM summary) AS classes,
               (SELECT coalesce(jsonb_agg(results ORDER BY sales_gbp DESC,product_id),'[]') FROM results) AS rows
    """, {'abc_class': None, **params}).fetchone()


def anomalies(db, params):
    # Calibrate on days strictly before the scored window. Log transform reduces skew.
    days = (params['end']-params['start']).days+1
    review_start = params['end']-timedelta(days=min(30, days//2)-1)
    return db.execute(f"""
        WITH purchases AS ({PURCHASES}), invoices AS (
            SELECT invoice_id, min(invoice_date) AS invoice_date, sum(sales) AS sales_gbp,
                   sum(quantity) AS units, count(DISTINCT product_id) AS products
            FROM purchases GROUP BY invoice_id
        ), metrics AS (
            SELECT *, ln(1+sales_gbp) AS spend_log, ln(1+units::numeric) AS units_log,
                   ln(1+products::numeric) AS products_log FROM invoices
        ), baseline AS (
            SELECT count(*) AS sample,
                   percentile_cont(.5) WITHIN GROUP (ORDER BY spend_log) AS spend_med,
                   percentile_cont(.5) WITHIN GROUP (ORDER BY units_log) AS units_med,
                   percentile_cont(.5) WITHIN GROUP (ORDER BY products_log) AS products_med
            FROM metrics WHERE invoice_date<%(review_start)s
        ), deviation AS (
            SELECT percentile_cont(.5) WITHIN GROUP (ORDER BY abs(spend_log-spend_med)) AS spend_mad,
                   percentile_cont(.5) WITHIN GROUP (ORDER BY abs(units_log-units_med)) AS units_mad,
                   percentile_cont(.5) WITHIN GROUP (ORDER BY abs(products_log-products_med)) AS products_mad
            FROM metrics CROSS JOIN baseline WHERE invoice_date<%(review_start)s
        ), scores AS (
            SELECT invoice_id, invoice_date, sales_gbp, units, products,
                   0.6745*(spend_log-spend_med)/nullif(spend_mad,0) AS spend_score,
                   0.6745*(units_log-units_med)/nullif(units_mad,0) AS units_score,
                   0.6745*(products_log-products_med)/nullif(products_mad,0) AS products_score
            FROM metrics CROSS JOIN baseline CROSS JOIN deviation
            WHERE sample>=30 AND invoice_date>=%(review_start)s
        )
        SELECT s.invoice_id,i.invoice_no,s.invoice_date,s.sales_gbp,s.units,s.products,
               round(greatest(spend_score,units_score,products_score)::numeric,2) AS score,
               concat_ws(', ', CASE WHEN spend_score>=3.5 THEN 'High value' END,
                                CASE WHEN units_score>=3.5 THEN 'High unit count' END,
                                CASE WHEN products_score>=3.5 THEN 'High product variety' END) AS reasons
        FROM scores s JOIN public.invoices i USING (invoice_id)
        WHERE greatest(spend_score,units_score,products_score)>=3.5
        ORDER BY score DESC,s.invoice_id LIMIT 100
    """, {**params, 'review_start': review_start}).fetchall()
