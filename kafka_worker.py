"""Real Kafka processing. Outbox prevents silent drops; consumer is idempotent.

producer: Persisted order -> outbox -> Kafka (acks=all) -> mark published.
consumer: Kafka message -> transaction lookup -> Isolation Forest/rule -> alerts.
No fake in-browser streaming metrics are used.
"""
from python_compat import require_supported_python
require_supported_python(scientific=True)

import argparse
import json
import logging
import os
import time
from analysis_service import process_transaction
from storage import init_db, session

BROKER=os.getenv('KAFKA_BOOTSTRAP','localhost:29092')
TOPIC=os.getenv('KAFKA_TOPIC','streamguard.transactions')
LOG=logging.getLogger('streamguard.kafka')


def decode_event(raw):
    """Decode an untrusted Kafka payload without crashing the consumer loop."""
    try:
        value=json.loads(raw.decode('utf-8') if isinstance(raw,(bytes,bytearray)) else raw)
        return value if isinstance(value,dict) else None
    except (ValueError,TypeError,UnicodeDecodeError):
        return None


def connect_with_retry(factory, label, retries=25, delay=2.0):
    last_exc=None
    for attempt in range(1,retries+1):
        try:
            return factory()
        except Exception as exc:
            last_exc=exc
            LOG.warning('%s connect attempt %d/%d failed: %s',label,attempt,retries,exc)
            time.sleep(delay)
    raise RuntimeError(f'Unable to connect {label} to {BROKER}: {last_exc}')


def pending_publications(db,now_ns=None,retry_seconds=120):
    """Republish a stale acknowledged event if no analysis was committed.

    The consumer's conditional update makes at-least-once recovery safe.
    """
    now_ns=time.time_ns() if now_ns is None else now_ns
    cutoff=now_ns-retry_seconds*1_000_000_000
    return db.execute('''SELECT o.transaction_id FROM outbox o JOIN transactions t ON t.id=o.transaction_id
        WHERE t.status='pending' AND (o.published_ns IS NULL OR o.published_ns<=?)
        ORDER BY t.occurred_ns,t.id LIMIT 100''',(cutoff,)).fetchall()


def serve_producer(poll_seconds=1):
    from kafka import KafkaProducer
    init_db()
    producer=connect_with_retry(
        lambda: KafkaProducer(bootstrap_servers=[BROKER],value_serializer=lambda obj:json.dumps(obj).encode(),
                              acks='all',retries=5,request_timeout_ms=30000),
        'producer')
    LOG.info('Producer connected to %s topic=%s',BROKER,TOPIC)
    while True:
        with session() as db:
            pending=pending_publications(db)
        for row in pending:
            txid=row['transaction_id']
            try:
                result=producer.send(TOPIC,{'transaction_id':txid,'kind':'shop_order'}).get(timeout=30)
                with session() as db:
                    db.execute("UPDATE outbox SET published_ns=?,published_via='kafka',attempts=attempts+1 WHERE transaction_id=? AND (published_via IS NULL OR published_via='kafka')",
                               (time.time_ns(),txid))
                LOG.info('published %s partition=%s offset=%s',txid,result.partition,result.offset)
            except Exception as exc:
                LOG.error('publish failed tx=%s: %s',txid,exc)
                with session() as db:db.execute('UPDATE outbox SET attempts=attempts+1 WHERE transaction_id=?',(txid,))
                time.sleep(min(5,poll_seconds))
        time.sleep(poll_seconds)


def serve_consumer():
    from kafka import KafkaConsumer
    init_db()
    consumer=connect_with_retry(
        lambda: KafkaConsumer(TOPIC,bootstrap_servers=[BROKER],group_id='streamguard-research-consumer',
                              enable_auto_commit=False,auto_offset_reset='earliest',
                              value_deserializer=lambda raw:raw,consumer_timeout_ms=10000),
        'consumer')
    LOG.info('Consumer connected to %s topic=%s',BROKER,TOPIC)
    while True:
        for event in consumer:
            payload=decode_event(event.value)
            txid=payload.get('transaction_id') if payload is not None else None
            if not isinstance(txid,str) or len(txid)>60:
                LOG.error('invalid event skipped at offset=%s',event.offset)
                consumer.commit();continue
            result=process_transaction(txid,processing_via='kafka')
            if not result.get('ok'):
                for _ in range(3):
                    LOG.warning('transaction %s not yet visible; retrying lookup before commit',txid)
                    time.sleep(1.5)
                    result=process_transaction(txid,processing_via='kafka')
                    if result.get('ok'):break
            if not result.get('ok'):
                LOG.error('unknown transaction %s at offset=%s; skipping without crash after retries',txid,event.offset)
                consumer.commit();continue

            consumer.commit()
            LOG.info('analyzed %s status=%s duplicate=%s',txid,result.get('status'),result.get('duplicate',False))
        time.sleep(1)


def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['producer','consumer'])
    args=p.parse_args();logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
    if args.mode=='producer':serve_producer()
    else:serve_consumer()

if __name__=='__main__':main()
