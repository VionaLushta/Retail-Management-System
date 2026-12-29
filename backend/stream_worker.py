"""python -m backend.stream_worker topics|publisher|consumer"""
import json
import signal
import sys
import time
from threading import Event as Stop
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from .stream_config import db, kafka, prefix, profile
from .stream_events import Event, TOPICS

stop = Stop()
Consumer=Producer=KafkaException=KafkaError=AdminClient=NewTopic=OffsetSpec=None

def load_kafka_clients():
    """Load the native Kafka client only when a worker actually starts."""
    global Consumer,Producer,KafkaException,KafkaError,AdminClient,NewTopic,OffsetSpec
    if Producer is not None: return
    try:
        from confluent_kafka import Consumer as kafka_consumer, Producer as kafka_producer
        from confluent_kafka import KafkaException as kafka_exception, KafkaError as kafka_error
        from confluent_kafka.admin import AdminClient as admin_client, NewTopic as new_topic, OffsetSpec as offset_spec
    except (ImportError,OSError) as exc:
        raise RuntimeError('Kafka client is unavailable in this environment') from exc
    Consumer,Producer= kafka_consumer,kafka_producer
    KafkaException,KafkaError=kafka_exception,kafka_error
    AdminClient,NewTopic,OffsetSpec=admin_client,new_topic,offset_spec

def log(action, **fields):
    print(json.dumps(dict(action=action,**fields)),flush=True)

def topics():
    load_kafka_clients()
    admin=AdminClient(kafka())
    replicas=3 if profile()=='production' else 1
    specs=[NewTopic(prefix()+name,3,replicas,config={
        'retention.ms':str(86400000*(30 if name.endswith('dead-letter') else 7)),
        'cleanup.policy':'delete','min.insync.replicas':str(min(2,replicas))}) for name in TOPICS]
    for name,future in admin.create_topics(specs,request_timeout=15).items():
        try: future.result()
        except KafkaException as exc:
            if exc.args[0].code()!=KafkaError.TOPIC_ALREADY_EXISTS: raise
        log('topic',name=name)

def producer():
    load_kafka_clients()
    return Producer({**kafka(),'enable.idempotence':True,'acks':'all','message.timeout.ms':5000})

def send(client,topic,key,value):
    result=[]
    client.produce(prefix()+topic,key=key,value=value,on_delivery=lambda error,msg:result.append(error))
    if client.flush(7) or result!=[None]: raise RuntimeError('unacknowledged')

def envelope(row):
    return Event(event_id=row['id'],event_type=row['kind'],event_version=1,timestamp=row['occurred'],
                 entity_id=row['entity_id'],entity_type=row['entity'],source='retail-studio',
                 correlation_id=row['correlation'],payload=row['payload'])

def publish_one(conn,client):
    with conn.transaction():
        row=conn.execute("""SELECT * FROM outbox o WHERE state IN ('pending','retry') AND due<=now()
            AND NOT EXISTS (SELECT FROM outbox p WHERE p.entity=o.entity AND p.entity_id=o.entity_id
              AND p.seq<o.seq AND p.state IN ('pending','retry'))
            ORDER BY seq LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
        if not row: return False
        try:
            event=envelope(row)
            send(client,event.topic,event.key,event.model_dump_json(exclude_none=True))
        except ValidationError:
            conn.execute("UPDATE outbox SET state='failed', attempts=attempts+1 WHERE seq=%s",(row['seq'],))
            log('validation_failed',seq=row['seq'])
        except Exception:
            conn.execute("""UPDATE outbox SET state='retry',attempts=attempts+1,
               due=clock_timestamp()+make_interval(secs=>least(300,power(2,least(attempts,9)))) WHERE seq=%s""",(row['seq'],))
            log('retry',seq=row['seq'])
        else:
            conn.execute("""UPDATE outbox SET state='published',attempts=attempts+1,
                            published=clock_timestamp() WHERE seq=%s""",(row['seq'],))
        return True

def process(conn,msg,client):
    started=time.perf_counter()
    topic,part,pos=msg.topic(),msg.partition(),msg.offset()
    try:
        event=Event.model_validate_json(msg.value() or b'')
        if prefix()+event.topic!=topic or msg.key()!=event.key.encode(): raise ValueError()
        row=conn.execute('SELECT * FROM outbox WHERE id=%s',(event.event_id,)).fetchone()
        if not row or envelope(row)!=event: raise ValueError()
    except ValueError:
        report=dict(topic=topic,partition=part,offset=pos,reason='invalid_contract_or_origin')
        send(client,'retail.dead-letter',f'{topic}:{part}:{pos}',json.dumps(report))
        conn.execute('INSERT INTO failures(topic,part,pos) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(topic,part,pos))
        log('dead_letter',**report)
        return
    with conn.transaction():
        inserted=conn.execute("""INSERT INTO facts(id,seq,kind,topic,entity_id,occurred,payload,duration_ms,
            latency_ms,partition_no,kafka_offset) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,
            extract(epoch FROM clock_timestamp()-%s::timestamptz)*1000,%s,%s)
            ON CONFLICT(id) DO NOTHING RETURNING seq""",
            (event.event_id,row['seq'],event.event_type,event.topic,event.entity_id,event.timestamp,
             Jsonb(row['payload']),round((time.perf_counter()-started)*1000,3),event.timestamp,part,pos)).fetchone()
        if inserted:
            sign={'payments.received':1,'payments.refunded':-1}.get(event.event_type,0)
            net=sign*(event.payload.amount or 0)
            units=event.payload.delta if event.event_type=='inventory.changed' else 0
            conn.execute("""INSERT INTO minute_totals AS m VALUES(date_trunc('minute',%s::timestamptz),%s,%s,1,%s,%s)
                ON CONFLICT(bucket,kind,currency) DO UPDATE SET events=m.events+1,
                net=m.net+excluded.net,units=m.units+excluded.units""",
                (event.timestamp,event.event_type,event.payload.currency or '',net,units))
            conn.execute("SELECT pg_notify('retail_processed',%s)",(str(row['seq']),))
    # Derived receipt can repeat after a crash. It never feeds back into the source group.
    send(client,'retail.analytics',event.key,json.dumps(dict(event_id=str(event.event_id),
         event_type='analytics.processed',event_version=1,entity_type=event.entity_type,
         entity_id=event.entity_id,correlation_id=str(event.correlation_id),source='retail-consumer',
         timestamp=conn.execute('SELECT processed FROM facts WHERE id=%s',(event.event_id,)).fetchone()['processed'].isoformat(),
         payload={'source_topic':event.topic})))

def heartbeat(conn,role,client,consumer,admin):
    lag=None
    try:
        online=bool(client.list_topics(timeout=2).brokers)
        if consumer and consumer.assignment():
            partitions=consumer.committed(consumer.assignment(),timeout=2)
            if len(partitions)==len(TOPICS[:-2])*3:
                # Bound the entire watermark check instead of waiting per partition.
                low=admin.list_offsets({p:OffsetSpec.earliest() for p in partitions},request_timeout=2)
                high=admin.list_offsets({p:OffsetSpec.latest() for p in partitions},request_timeout=2)
                lag=0
                for tp in partitions:
                    lo=low[tp].result().offset
                    hi=high[tp].result().offset
                    if tp.error or lo<0 or hi<lo:
                        raise ValueError('Offset information unavailable')
                    lag+=max(0,hi-max(lo,tp.offset))
    except Exception:
        online=False
        lag=None
    conn.execute("""INSERT INTO health VALUES(%s,clock_timestamp(),%s,%s)
        ON CONFLICT(worker) DO UPDATE SET updated=excluded.updated,broker=excluded.broker,lag=excluded.lag""",
        (role,online,lag))
    return online

def run(role):
    client=producer()
    consumer=None
    admin=AdminClient(kafka()) if role=='consumer' else None
    try:
        if role=='consumer':
            consumer=Consumer({**kafka(),'group.id':prefix()+'retail.analytics.v1','enable.auto.commit':False,
                'enable.auto.offset.store':False,'auto.offset.reset':'earliest'})
            consumer.subscribe([prefix()+name for name in TOPICS[:-2]])
        with db(role,autocommit=True) as conn:
            check=0
            failed_checks=0
            while not stop.is_set():
                if time.monotonic()>=check:
                    online=heartbeat(conn,role,client,consumer,admin)
                    # A paused broker can leave offset queries stuck even after delivery resumes.
                    # Rejoin through the existing retry loop using the last committed offsets.
                    failed_checks=0 if online else failed_checks+1
                    if consumer is not None and failed_checks>=2:
                        raise RuntimeError('Consumer heartbeat unavailable')
                    check=time.monotonic()+10
                if consumer is None:
                    if not publish_one(conn,client): stop.wait(.75)
                else:
                    msg=consumer.poll(.6)
                    if msg is None: continue
                    if msg.error(): raise KafkaException(msg.error())
                    process(conn,msg,client)
                    committed=consumer.commit(message=msg,asynchronous=False)
                    if any(tp.error for tp in committed): raise RuntimeError('commit')
    finally:
        if consumer: consumer.close()
        client.flush(5)

def main(role):
    if role=='topics': return topics()
    if role not in ('publisher','consumer'): raise SystemExit('Choose topics, publisher or consumer')
    signal.signal(signal.SIGINT,lambda *_:stop.set())
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    delay=1
    while not stop.is_set():
        start=time.monotonic()
        try: run(role)
        except Exception as exc:
            log('worker_retry',worker=role,error=type(exc).__name__)
            if time.monotonic()-start>30: delay=1
            stop.wait(delay)
            delay=min(delay*2,30)

if __name__=='__main__':
    main(sys.argv[1])
