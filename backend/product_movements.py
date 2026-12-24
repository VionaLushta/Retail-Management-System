"""Read-only product movement projections over operational orders and shipments."""
from datetime import date
from typing import Annotated, Literal

from fastapi import HTTPException, Query

from .account_database import account_connection
from .order_lifecycle import admin, export_table, router

ORDER_LINES = """
WITH lines AS (
    SELECT o.order_id, o.created_at, o.status AS order_status, o.stock_reserved,
        o.tracking_stages, o.status_history, s.status AS shipment_status,
        s.history AS shipment_history, NULLIF(concat_ws(' ', courier.first_name, courier.last_name), '') AS courier,
        company.name AS courier_company,
        concat_ws(' ', buyer.first_name, buyer.last_name) AS customer,
        item.product_id, item.units, p.stock_code AS sku, p.description,
        coalesce(r.received, 0) AS received
    FROM public.customer_orders o
    JOIN public.users buyer ON buyer.user_id=o.user_id
    CROSS JOIN LATERAL (
        SELECT product_id, sum(quantity)::bigint AS units
        FROM jsonb_to_recordset(o.items) AS x(product_id bigint, quantity integer)
        WHERE product_id IS NOT NULL AND quantity > 0
        GROUP BY product_id
    ) item
    JOIN public.products p ON p.product_id=item.product_id
    LEFT JOIN public.logistics_shipments s ON s.order_id=o.order_id
    LEFT JOIN public.users courier ON courier.user_id=s.assigned_user_id
    LEFT JOIN public.logistics_couriers company ON company.courier_id=s.courier_id
    LEFT JOIN LATERAL (
        SELECT sum(quantity) AS received FROM public.order_returns r
        WHERE r.order_id=o.order_id AND r.product_id=item.product_id
    ) r ON true
    WHERE (%s::bigint IS NULL OR item.product_id=%s)
), events AS (
"""
CURRENT = """
    SELECT
        CASE WHEN order_status='cancelled' THEN 'cancelled'
             WHEN shipment_status='returned' THEN 'awaiting_receipt'
             WHEN shipment_status IN ('failed','rescheduled') THEN shipment_status
             WHEN order_status='delivered' OR shipment_status='delivered' THEN 'delivered'
             WHEN shipment_status='out_for_delivery' THEN 'out_for_delivery'
             WHEN shipment_status IN ('picked_up','in_transit') THEN 'handed_over'
             WHEN shipment_status='registered' THEN 'assigned_to_courier'
             WHEN shipment_status IN ('ready','accepted') THEN 'ready'
             WHEN order_status='processing' THEN 'preparing'
             WHEN order_status='confirmed' THEN 'confirmed'
             WHEN stock_reserved THEN 'reserved' ELSE 'pending' END AS status,
        greatest(units-received,0) AS quantity,
        coalesce((shipment_history->-1->>'at')::timestamptz,
            (tracking_stages->>order_status)::timestamptz,created_at) AS occurred_at,
        order_id, product_id, sku, description, customer, courier, courier_company, 'order_snapshot' AS source,
        order_id::text || ':' || product_id AS event_id
    FROM lines WHERE units>received
"""
HISTORY = """
    SELECT 'order_placed' AS status, units AS quantity, created_at AS occurred_at,
        order_id, product_id, sku, description, customer, NULL::text AS courier, NULL::text AS courier_company, 'order' AS source,
        'placed:' || order_id || ':' || product_id AS event_id FROM lines
    UNION ALL
    SELECT 'order_' || (event->>'status'), units, (event->>'at')::timestamptz,
        order_id,product_id,sku,description,customer,NULL,NULL,'order',
        'order:' || order_id || ':' || product_id || ':' || seq
    FROM lines CROSS JOIN LATERAL jsonb_array_elements(status_history) WITH ORDINALITY AS h(event,seq)
    WHERE event ? 'status'
    UNION ALL
    SELECT 'shipment_' || (event->>'status'), units, (event->>'at')::timestamptz,
        order_id,product_id,sku,description,customer,NULL,NULL,'shipment',
        'shipment:' || order_id || ':' || product_id || ':' || seq
    FROM lines CROSS JOIN LATERAL jsonb_array_elements(shipment_history) WITH ORDINALITY AS h(event,seq)
    WHERE event ? 'status'
    UNION ALL
    SELECT stage.status, units, stage.at::timestamptz,
        order_id,product_id,sku,description,customer,NULL,NULL,'order_milestone',
        'milestone:' || order_id || ':' || product_id || ':' || stage.status
    FROM lines CROSS JOIN LATERAL jsonb_each_text(tracking_stages) AS stage(status,at)
    WHERE stage.status<>'pending' AND NOT EXISTS (
        SELECT 1 FROM jsonb_array_elements(status_history) h WHERE h->>'status'=stage.status)
"""
RECEIPTS = """
    UNION ALL
    SELECT CASE WHEN r.restock THEN 'restocked' ELSE 'received_not_restocked' END,
        r.quantity,r.received_at,l.order_id,l.product_id,l.sku,l.description,l.customer,NULL,NULL,'return_receipt',
        'receipt:' || l.order_id || ':' || l.product_id || ':' || r.received_at || ':' || r.quantity
    FROM lines l JOIN public.order_returns r ON r.order_id=l.order_id AND r.product_id=l.product_id
"""
COLUMNS = ('sku','description','status','quantity','order_id','customer','courier','courier_company','occurred_at','source')


@router.get('/inventory-movements', dependencies=[admin])
def product_movements(
    product_id: Annotated[int | None, Query(gt=0,le=9223372036854775807)] = None,
    search: Annotated[str, Query(max_length=120)] = '', status: Annotated[str, Query(max_length=48)] = '',
    start: date | None = None, end: date | None = None,
    view: Literal['current','history'] = 'current',
    page: Annotated[int, Query(ge=1,le=100000)] = 1,
    export: Literal['csv','xlsx'] | None = None,
):
    if start and end and start > end:
        raise HTTPException(422,'Through date must be on or after From date.')
    pattern = '%' + search.strip().replace('!','!!').replace('%','!%').replace('_','!_') + '%'
    where = []
    params = [product_id, product_id]
    if search.strip():
        where.append("""(sku ILIKE %s ESCAPE '!' OR description ILIKE %s ESCAPE '!'
                     OR order_id::text ILIKE %s ESCAPE '!' OR customer ILIKE %s ESCAPE '!')""")
        params.extend([pattern]*4)
    for condition,value in (
        ('status=%s',status), ("occurred_at >= (%s::date::timestamp AT TIME ZONE 'UTC')",start),
        ("occurred_at < ((%s::date+1)::timestamp AT TIME ZONE 'UTC')",end),
    ):
        if value:
            where.append(condition)
            params.append(value)
    cte = ORDER_LINES + (HISTORY if view=='history' else CURRENT) + RECEIPTS + ') '
    source = ' FROM events' + (' WHERE ' + ' AND '.join(where) if where else '')
    limit = 5000 if export else 12
    with account_connection() as db:
        counts = db.execute(cte + 'SELECT status,count(*) AS records,sum(quantity)::bigint AS units' +
                            source + ' GROUP BY status',params).fetchall()
        total = sum(row['records'] for row in counts)
        if export and total > limit:
            raise HTTPException(422,'Narrow the filters before exporting more than 5,000 movements.')
        rows = db.execute(cte + 'SELECT status,quantity,occurred_at,order_id::text,product_id::text,sku,description,'
                          'customer,courier,courier_company,source,event_id,(SELECT CASE WHEN count(*)=1 THEN min(c.customer_id)::text END '
                          'FROM public.customers c JOIN public.customer_orders o ON o.user_id=c.user_id '
                          'WHERE o.order_id=events.order_id) AS customer_id' + source +
                          ' ORDER BY occurred_at DESC NULLS LAST,event_id DESC LIMIT %s OFFSET %s',
                          (*params,limit,0 if export else (page-1)*limit)).fetchall()
        balance = None if export else db.execute("""
            SELECT coalesce(sum(stock_quantity),0)::bigint AS available,
                   coalesce(sum(inventory_order_reserved),0)::bigint AS order_reserved,
                   coalesce(sum(inventory_manual_reserved),0)::bigint AS manual_reserved,
                   coalesce(sum(inventory_order_reserved),0)::bigint AS reserved,
                   coalesce(sum(stock_quantity+inventory_order_reserved+inventory_manual_reserved),0)::bigint AS physical_total,
                   coalesce(sum(inventory_incoming),0)::bigint AS incoming
            FROM public.products WHERE (%s::bigint IS NULL OR product_id=%s)
        """,(product_id,product_id)).fetchone()
    if export:
        return export_table(rows,export,COLUMNS,'product-movements','Product movements')
    return {'items': rows,'total':total,'page':page,'page_size':limit,'balance':balance,'counts':counts}
