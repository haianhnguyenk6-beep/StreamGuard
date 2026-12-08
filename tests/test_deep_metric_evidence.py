"""Scientific evidence must not invent Kafka performance or container CPU usage."""
import json
import time
import storage
import stream_metrics
from unittest.mock import patch


def test_percentile_nearest_rank_and_median():
    assert stream_metrics.percentile([10,20,30,40],.95)==40
    assert stream_metrics.percentile([10,20,30,40],.5)==20
    assert stream_metrics.percentile([],.95) is None


def test_broker_metrics_cannot_be_inferred_from_sqlite(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'metrics.db')
    storage.init_db()
    buyer=storage.create_user('buyer-metric@test.example','LongPassword123','Buyer')
    seller=storage.create_user('seller-metric@test.example','LongPassword123','Seller','seller','Store')
    with storage.session() as db:
        store=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        now=time.time_ns()
        for i in range(3):
            oid='O'+str(i);tid='T'+str(i)
            ns=now+i*1_000_000_000
            db.execute('INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES (?,?,?,?,?,?,?,?)',
                       (oid,oid,buyer,store,100,'Address','cod',ns))
            db.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                          transaction_hour,frequency,customer_avg_amount,occurred_ns,status,analyzed_ns,analysis_via)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (tid,oid,buyer,store,100,1,100,10,1,100,ns,'normal',ns+5_000_000,i and 'kafka' or 'inline'))
    report=stream_metrics.summarize(include_docker=False)
    assert report['analyzed']==3
    assert report['analysis_via_kafka_count']==2
    assert report['throughput_events_per_second'] is None
    assert report['observed_completed_transaction_arrival_rate_events_per_second']==1.5
    assert report['latency_ms_median']==5.0
    assert report['docker_container_resources']['status']=='NOT_MEASURED'
    assert report['live_kafka_verified'] is False


def test_docker_resource_snapshot_reports_unavailable(monkeypatch):
    monkeypatch.setattr(stream_metrics.shutil,'which',lambda _:None)
    assert stream_metrics.docker_resource_snapshot()['status']=='NOT_AVAILABLE'


def test_docker_stats_json_line_output_is_parsed(monkeypatch):
    monkeypatch.setattr(stream_metrics.shutil,'which',lambda _: '/usr/bin/docker')
    class Proc:
        returncode=0
        stdout='{"Name":"kafka-1","CPUPerc":"1.2%","MemUsage":"250MiB / 4GiB"}\n'
        stderr=''
    monkeypatch.setattr(stream_metrics.subprocess,'run',lambda *args,**kw:Proc())
    result=stream_metrics.docker_resource_snapshot()
    assert result['status']=='SNAPSHOT_ONLY'
    assert result['containers'][0]['Name']=='kafka-1'


def test_old_database_adds_provenance_without_fabricating_old_kafka(tmp_path,monkeypatch):
    import sqlite3
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'old.db')
    old_schema=storage.SCHEMA.replace(
        " analyzed_ns INTEGER, analysis_via TEXT NOT NULL DEFAULT 'unknown'\n CHECK(analysis_via IN ('unknown','inline','kafka')));",
        ' analyzed_ns INTEGER);')
    assert 'analysis_via' not in old_schema
    with sqlite3.connect(storage.DB_PATH) as db:
        db.executescript(old_schema)
    storage.init_db()
    with storage.session() as db:
        cols=[x['name'] for x in db.execute('PRAGMA table_info(transactions)')]
        assert 'analysis_via' in cols
