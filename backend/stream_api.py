"""BI snapshot and authorized invalidations from committed consumer transactions."""
from datetime import timedelta
import os
import asyncio
from contextlib import suppress
import time
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from pydantic import AwareDatetime
from starlette.concurrency import run_in_threadpool
from . import auth
from .https_profile import https_origin
from .stream_config import db

router=APIRouter(prefix='/api/stream',tags=['stream'])
ADMIN=Depends(auth.require_roles('super_admin'))

def snapshot(c,start,end,interval,currency,topic,kind,status,search):
    def rows(sql,*args):
        return c.execute(sql,args).fetchall()
    def one(sql,*args):
        return rows(sql,*args)[0]
    # Use rollups for whole minutes, raw facts for partial edges and the separate initial snapshot.
    series=rows("""WITH bounds AS (SELECT %s::timestamptz a,%s::timestamptz b),
      samples AS (
        SELECT bucket,kind,currency,events,net,units FROM minute_totals,bounds
          WHERE bucket>=a AND bucket+interval '1 minute'<=b
        UNION ALL
        SELECT occurred,kind,payload->>'currency',1,
          CASE kind WHEN 'payments.received' THEN (payload->>'amount')::numeric
                    WHEN 'payments.refunded' THEN -(payload->>'amount')::numeric ELSE 0 END,
          CASE WHEN kind='inventory.changed' THEN (payload->>'delta')::bigint ELSE 0 END
        FROM history,bounds WHERE occurred>=a AND occurred<b AND
          (seq=0 OR date_trunc('minute',occurred)<a OR date_trunc('minute',occurred)+interval '1 minute'>b))
      SELECT date_trunc(%s,bucket) AS at,
       sum(CASE WHEN kind='orders.created' THEN events ELSE 0 END) orders,
       sum(CASE WHEN kind='orders.confirmed' THEN events ELSE 0 END) confirmed,
       sum(CASE WHEN kind='orders.cancelled' THEN events ELSE 0 END) cancelled,
       sum(CASE WHEN kind='payments.received' AND currency=%s THEN events ELSE 0 END) payments,
       sum(CASE WHEN currency=%s THEN net ELSE 0 END) revenue,
       sum(units) inventory,
       sum(CASE WHEN kind='deliveries.completed' THEN events ELSE 0 END) delivered
       FROM samples GROUP BY 1 ORDER BY 1""",start,end,interval,currency,currency)
    processing=rows("""SELECT date_trunc(%s,processed) AS at,count(*) events,
       round(avg(latency_ms),1) latency FROM facts WHERE processed >= %s AND processed < %s
       GROUP BY 1 ORDER BY 1""",interval,start,end)
    products=rows("""WITH latest AS (
        SELECT DISTINCT ON(entity_id) entity_id,payload,occurred FROM history
        WHERE kind LIKE 'orders.%%' AND kind<>'orders.returned' AND occurred<%s
        ORDER BY entity_id,seq DESC),
      sold AS (SELECT l.entity_id,l.payload FROM latest l JOIN history h ON h.entity_id=l.entity_id
        AND h.kind='orders.created' AND h.occurred>=%s AND h.occurred<%s
        WHERE l.payload->>'status'='delivered' AND l.payload->>'currency'=%s),
      movements AS (SELECT payload,1 sign FROM sold UNION ALL SELECT h.payload,-1 FROM history h
        JOIN sold s ON split_part(h.entity_id,':',1)=s.entity_id WHERE h.kind='orders.returned' AND h.occurred<%s)
      SELECT item->>'product_id' AS name,sum(sign*(item->>'quantity')::bigint) AS value,
        sum(sum(sign*(item->>'quantity')::bigint)) OVER () AS total_units
        FROM movements CROSS JOIN LATERAL jsonb_array_elements(payload->'items') item
        GROUP BY 1 HAVING sum(sign*(item->>'quantity')::bigint)>0 ORDER BY 2 DESC,1 LIMIT 10""",end,start,end,currency,end)
    inventory=one("""WITH current AS (SELECT DISTINCT ON(entity_id) payload FROM history
      WHERE kind='inventory.changed' ORDER BY entity_id,seq DESC)
      SELECT count(*) FILTER(WHERE (payload->>'stock')::bigint BETWEEN 1 AND (payload->>'threshold')::bigint) low,
             count(*) FILTER(WHERE (payload->>'stock')::bigint=0) empty FROM current""")
    deliveries=rows("""WITH current AS (SELECT DISTINCT ON(entity_id) payload->>'status' AS name FROM history
        WHERE kind LIKE 'deliveries.%%' ORDER BY entity_id,seq DESC)
        SELECT name,count(*) value FROM current GROUP BY 1""")
    payments=rows("""WITH balances AS (
       SELECT coalesce(payload->>'order_id',entity_id) k,
        max((payload->>'amount')::numeric) FILTER(WHERE kind='payments.invoice_issued') due,
        sum(CASE kind WHEN 'payments.received' THEN (payload->>'amount')::numeric
           WHEN 'payments.refunded' THEN -(payload->>'amount')::numeric ELSE 0 END) paid,
        bool_or(kind='payments.refunded') refunded
       FROM history WHERE kind LIKE 'payments.%%' AND payload->>'currency'=%s GROUP BY 1)
       SELECT CASE WHEN paid>=due THEN 'paid' WHEN paid>0 THEN 'partial' WHEN refunded THEN 'refunded'
         WHEN EXISTS(SELECT FROM history WHERE entity_id=k AND (kind='orders.cancelled' OR
          (kind='orders.created' AND payload->>'status'='cancelled'))) THEN 'cancelled' ELSE 'pending' END AS name,
         count(*) value FROM balances WHERE due IS NOT NULL GROUP BY 1""",currency)
    queue=one("""SELECT count(*) FILTER(WHERE state IN ('pending','retry')) pending,
        count(*) FILTER(WHERE state='failed') failed,
        (SELECT count(*) FROM failures) dead,
        (SELECT max(processed) FROM facts) latest,
        (SELECT count(*) FROM facts WHERE processed>now()-interval '1 minute') throughput,
        (SELECT count(*) FROM history WHERE kind='orders.created' AND occurred>now()-interval '1 minute') opm,
        (SELECT round(avg(latency_ms),1) FROM facts WHERE processed>=%s AND processed<%s) latency,
        (SELECT count(*) FROM history WHERE seq=0) baseline FROM outbox""",start,end)
    workers=rows("SELECT worker,updated,broker,lag,updated>now()-interval '35 seconds' fresh FROM health")
    feed=rows("""WITH events AS (SELECT o.id,o.kind,o.entity_id,o.occurred,
          'retail.'||split_part(o.kind,'.',1) AS topic,f.duration_ms,
          CASE WHEN f.id IS NOT NULL THEN 'processed' ELSE o.state END AS status
          FROM outbox o LEFT JOIN facts f ON o.id=f.id WHERE o.occurred>=%s AND o.occurred<%s)
        SELECT * FROM events WHERE (%s='' OR topic=%s) AND (%s='' OR kind=%s)
        AND (%s='' OR status=%s) AND strpos(lower(concat_ws(' ',id,kind,topic,entity_id)),lower(%s))>0
        ORDER BY occurred DESC LIMIT 100""",start,end,topic,topic,kind,kind,status,status,search)
    return dict(series=series,processing=processing,products=[dict(name=p['name'],value=p['value']) for p in products],
        units=int(products[0]['total_units']) if products else 0,
        inventory=inventory,deliveries=deliveries,payments=payments,queue=queue,workers=workers,feed=feed)

@router.get('/analytics',dependencies=[ADMIN])
def analytics(start:AwareDatetime,end:AwareDatetime,interval:Literal['minute','hour','day','week','month']='hour',
              currency:Literal['GBP','EUR']='EUR',topic:str=Query('',max_length=64),kind:str=Query('',max_length=64),
              status:str=Query('',max_length=24),search:str=Query('',max_length=80)):
    if not timedelta(0)<end-start<=timedelta(days=366) or (interval=='minute' and end-start>timedelta(days=2)):
        raise HTTPException(422,'Choose a shorter window or larger interval.')
    if not os.getenv('RETAIL_STREAM_READER_DSN'):
        raise HTTPException(503,'Streaming unavailable')
    try:
        with db('reader') as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            return snapshot(c,start,end,interval,currency,topic,kind,status,search)
    except (psycopg.OperationalError, psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege, ValueError):
        raise HTTPException(503, 'Streaming unavailable') from None

def allowed(user,row):
    role=user['role']
    uid=int(user['user_id'])
    topic=row['topic'].split('.')[-1]
    if topic=='notifications': return row['recipient']==uid or role=='super_admin'
    if role=='customer': return row['recipient']==uid and topic in ('orders','payments','deliveries')
    if role=='courier': return topic=='deliveries' and row['courier']==uid and row['driver']==uid
    return role=='super_admin' or topic in {
        'supervisor':('products','inventory'),
        'payment_admin':('payments',),
        'logistics_manager':('deliveries','orders')
    }.get(role,())

def listen():
    c=db('reader',autocommit=True)
    c.execute('LISTEN retail_processed')
    return c

def workers_online(c):
    return c.execute("""SELECT count(*)=2 AS online FROM health
        WHERE worker IN ('publisher','consumer') AND broker
          AND updated>now()-interval '35 seconds'""").fetchone()['online']


def receive(c,user):
    notes=list(c.notifies(timeout=1,stop_after=100))
    ids=[int(n.payload) for n in notes if n.payload.isdigit() and len(n.payload)<19]
    if not ids: return []
    rows=c.execute("""SELECT f.id,f.topic,o.recipient,o.courier,
      CASE WHEN f.topic='retail.deliveries' THEN current_driver(f.entity_id) END driver
      FROM facts f JOIN outbox o USING(id) WHERE f.seq=ANY(%s)""",(ids,)).fetchall()
    return [dict(id=str(r['id']),topic=r['topic']) for r in rows if allowed(user,r)]

@router.websocket('/ws')
async def updates(ws:WebSocket):
    origin=https_origin() or 'http://'+ws.headers.get('host','')
    if (not ws.client or ws.client.host not in ('127.0.0.1','::1') or ws.headers.get('origin')!=origin
        or ws.query_params or not os.getenv('RETAIL_STREAM_READER_DSN')):
        return await ws.close(code=1008)
    conn=None
    incoming=None
    try:
        user=await run_in_threadpool(auth.get_current_user,ws)
        conn=await run_in_threadpool(listen)
        await ws.accept()
        incoming=asyncio.create_task(ws.receive())
        await ws.send_json({'type':'sync','online':await run_in_threadpool(workers_online,conn)})
        last=time.monotonic()
        while True:
            events=await run_in_threadpool(receive,conn,user)
            if incoming.done():
                if incoming.result()['type']!='websocket.disconnect':
                    await ws.close(code=1008)
                return
            if events or time.monotonic()-last>15:
                current=await run_in_threadpool(auth.get_current_user,ws)
                if (user['user_id'],user['role'])!=(current['user_id'],current['role']):
                    return await ws.close(code=1008)
                await ws.send_json({'type':'changes' if events else 'heartbeat','events':events,
                                    'online':await run_in_threadpool(workers_online,conn)})
                last=time.monotonic()
    except HTTPException as error:
        await ws.close(code=1008 if error.status_code in (401,403) else 1011)
    except WebSocketDisconnect:
        pass
    except Exception:
        try: await ws.close(code=1011)
        except Exception: pass
    finally:
        if conn: conn.close()
        if incoming:
            incoming.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect):
                await incoming
