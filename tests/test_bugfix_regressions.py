"""Regression tests for defects found in full-source quality review.

No Flask/Kafka/Docker dependency: these tests must run offline.
"""
from __future__ import annotations
import json
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pytest

import acceptance
import adaptive_online
import start_all
import ml_engine
import research
import storage


def test_psi_detects_constant_baseline_shift_in_both_directions():
    ref=np.full(100,120.0)
    for fn in (research.psi,adaptive_online.psi):
        assert fn(ref,ref)==pytest.approx(0,abs=1e-8)
        assert fn(ref,np.full(100,250.0))>1
        assert fn(ref,np.full(100,60.0))>1


def test_adaptive_policies_begin_with_identical_baselines(monkeypatch):



    calls=[]
    class PredictAllNormal:
        def __init__(self,**kwargs):pass
        def fit(self,values):
            calls.append(np.asarray(values).copy())
            return self
        def predict(self,values):return np.ones(len(values),dtype=int)
    monkeypatch.setattr('sklearn.ensemble.IsolationForest',PredictAllNormal)
    x=np.random.default_rng(11).normal(size=(9000,6))
    x[:,2]=np.linspace(0,2500,9000)
    policies=research.adaptive_policy_experiment(x)
    assert [p['policy'] for p in policies]==['Fixed','Periodic','Drift-triggered']
    assert policies[1]['update_count']>=1
    assert len(calls)>=4
    assert np.array_equal(calls[0],calls[1])
    assert np.array_equal(calls[0],calls[3])


def test_completed_at_field_migrated_without_losing_orders(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'old.sqlite3')
    previous_schema=storage.SCHEMA.replace(' completed_at_ns INTEGER,\n','')
    assert previous_schema!=storage.SCHEMA
    with monkeypatch.context() as m:
        m.setattr(storage,'SCHEMA',previous_schema)
        storage.init_db()
        sid=storage.create_user('s@t.test','safe-secret-123','Seller','seller','Demo Store')
        buyer=storage.create_user('b@t.test','safe-secret-123','Customer')
        with storage.session() as db:
            shop=db.execute('SELECT id FROM stores WHERE owner_id=?',(sid,)).fetchone()[0]
            db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                         VALUES(?,?,?,?,?,?,?,?)''',('old-order','old-key',buyer,shop,123,'Address','cod',456))
    storage.init_db()
    with storage.session() as db:
        columns={r['name'] for r in db.execute('PRAGMA table_info(orders)')}
        row=db.execute("SELECT id,completed_at_ns,total FROM orders WHERE id='old-order'").fetchone()
        assert 'completed_at_ns' in columns
        assert row['id']=='old-order' and row['total']==123 and row['completed_at_ns'] is None
    storage.init_db()


def test_skipped_http_tests_never_count_as_full_pass(monkeypatch,tmp_path):
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    def mock_run(args, **kw):
        xml=Path(next(v.split("=",1)[1] for v in args if v.startswith("--junitxml=")))
        xml.write_text('<testsuites><testsuite tests="48" failures="0" errors="0" skipped="1"/></testsuites>')
        return SimpleNamespace(stdout='47 passed, 1 skipped in 2.6s',stderr='',returncode=0)
    monkeypatch.setattr(acceptance.subprocess,'run',mock_run)
    result=acceptance.audit_tests()
    assert result['skipped']==1
    assert result['status']=='PASS_WITH_SKIPS'
    report={'tests':result,'research':{'status':'FULL_LOCAL_FILES_PROCESSED'}}
    assert acceptance.verdict(report)=='INCOMPLETE_HTTP_TESTS'
    def mock_pass(args, **kw):
        xml=Path(next(v.split("=",1)[1] for v in args if v.startswith("--junitxml=")))
        xml.write_text('<testsuites><testsuite tests="55" failures="0" errors="0" skipped="0"/></testsuites>')
        return SimpleNamespace(stdout='55 passed in 2.6s',stderr='',returncode=0)
    monkeypatch.setattr(acceptance.subprocess,'run',mock_pass)
    assert acceptance.audit_tests()['status']=='PASS'


def test_gui_refuses_other_site_health_response(monkeypatch):
    class Reply:
        status=200
        def __init__(self,payload):self.payload=payload
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setattr(start_all.urllib.request,'urlopen',lambda *a,**k:Reply({'ok':True,'service':'another-application'}))

    monkeypatch.setattr(start_all.json,'load',lambda response:response.payload)
    assert start_all.healthy() is False
    monkeypatch.setattr(start_all.urllib.request,'urlopen',lambda *a,**k:Reply({'ok':True,'service':'streamguard','instance_id':__import__('instance_identity').get_instance_id(start_all.ROOT),'runtime_python':'3.13'}))
    assert start_all.healthy() is True


def test_site_model_training_is_atomic_on_write_failure(tmp_path,monkeypatch):
    source=tmp_path/'valid.csv';model_path=tmp_path/'site.joblib'
    rng=np.random.default_rng(12)
    frame=pd.DataFrame(rng.uniform(1,100,size=(65,len(ml_engine.FEATURES))),columns=ml_engine.FEATURES)
    frame.to_csv(source,index=False)
    info=ml_engine.train_site_model(source,model_path)
    assert info['trained_rows']==65
    old=model_path.read_bytes()
    def fail_dump(*args,**kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(joblib,'dump',fail_dump)
    with pytest.raises(OSError,match='disk full'):
        ml_engine.train_site_model(source,model_path)
    assert model_path.read_bytes()==old
    assert not (tmp_path/'site.joblib.partial').exists()


def test_malformed_password_hash_fails_closed():
    from security import check_password_hash
    for malformed in ('pbkdf2_sha256$310000$*INVALID-BASE64*$/????',
                      'pbkdf2_sha256$310000$abcd$%invalid',
                      'unknown$310000$AA==$AA==',None):
        assert check_password_hash(malformed,'strong-password-123') is False


def test_flask_health_audit_checks_app_identity(monkeypatch,tmp_path):
    import io
    from instance_identity import get_instance_id
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    class Reply(io.BytesIO):
        status=200
        def __enter__(self):return self
        def __exit__(self,*args):self.close()
    def wrong_service(*args,**kw):return Reply(b'{"ok":true,"service":"unrelated-app"}')
    monkeypatch.setattr(acceptance.urllib.request,'urlopen',wrong_service)
    assert acceptance.audit_flask()['status']=='NOT_VERIFIED'
    monkeypatch.setattr(acceptance.urllib.request,'urlopen',lambda *a,**k: Reply(b'{"ok":true,"service":"streamguard","mode":"inline"}'))
    assert acceptance.audit_flask()['status']=='NOT_VERIFIED'
    import json
    good={'ok':True,'service':'streamguard','mode':'inline','instance_id':get_instance_id(tmp_path),'runtime_python':'3.13'}
    monkeypatch.setattr(acceptance.urllib.request,'urlopen',lambda *a,**k: Reply(json.dumps(good).encode()))
    assert acceptance.audit_flask()['status']=='HTTP_HEALTH_PASS'


def test_order_service_restocks_once_and_respects_seller_ownership(tmp_path,monkeypatch):
    from order_service import change_status, OrderNotFound, InvalidOrderTransition
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'state.sqlite3')
    storage.init_db()
    seller_a=storage.create_user('sa@x.test','strong-password-123','A','seller','Shop A')
    seller_b=storage.create_user('sb@x.test','strong-password-123','B','seller','Shop B')
    customer=storage.create_user('c@x.test','strong-password-123','C','customer')
    with storage.session() as db:
        sid_a=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller_a,)).fetchone()[0]
        sid_b=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller_b,)).fetchone()[0]
        pid=db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at)
                          VALUES(?,?,?,?,?,?,?)''',(sid_a,1,'SKU','Test item',500,8,123)).lastrowid
        db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
            VALUES(?,?,?,?,?,?,?,?)''',('a-order','unique-key',customer,sid_a,1000,'Address','cod',123))
        db.execute('INSERT INTO order_items(order_id,product_id,product_name,price,quantity) VALUES(?,?,?,?,?)',
                   ('a-order',pid,'Test item',500,2))
    with storage.session() as db:
        with pytest.raises(OrderNotFound):change_status(db,'a-order',sid_b,'cancelled')
    with storage.session() as db:
        result=change_status(db,'a-order',sid_a,'cancelled')
        assert result['status']=='cancelled'
    with storage.session() as db:
        assert db.execute('SELECT stock FROM products WHERE id=?',(pid,)).fetchone()[0]==10
        with pytest.raises(InvalidOrderTransition):change_status(db,'a-order',sid_a,'cancelled')
        assert db.execute('SELECT stock FROM products WHERE id=?',(pid,)).fetchone()[0]==10


    with storage.session() as db:
        db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
            VALUES(?,?,?,?,?,?,?,?)''',('b-order','another-key',customer,sid_a,1000,'Address','cod',123))
        assert change_status(db,'b-order',sid_a,'confirmed')['status']=='confirmed'
        assert change_status(db,'b-order',sid_a,'shipping')['status']=='shipping'
        res=change_status(db,'b-order',sid_a,'completed',now_ns=1_800_000_000_000_000_000)
        assert res['completed_at_ns']==1_800_000_000_000_000_000
    with storage.session() as db:
        row=db.execute("SELECT completed_at_ns FROM orders WHERE id='b-order'").fetchone()
        assert row['completed_at_ns']==res['completed_at_ns']


def test_sql_alert_filter_before_limit_and_store_scope(tmp_path,monkeypatch):
    from transaction_service import list_transactions
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'transactions.sqlite3')
    storage.init_db()
    seller=storage.create_user('seller@x.test','strong-password-123','Seller','seller','First Store')
    other=storage.create_user('other@x.test','strong-password-123','Other','seller','Other Store')
    buyer=storage.create_user('buyer@x.test','strong-password-123','Buyer')
    with storage.session() as db:
        s1=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        s2=db.execute('SELECT id FROM stores WHERE owner_id=?',(other,)).fetchone()[0]
        for i in range(510):
            oid=f'order-{i}';tid=f'transaction-{i}'
            sid=s1 if i<509 else s2
            db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                 VALUES(?,?,?,?,?,?,?,?)''',(oid,str(i),buyer,sid,100,'Address','cod',1000+i))
            db.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                 transaction_hour,frequency,customer_avg_amount,occurred_ns,status)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                 (tid,oid,buyer,sid,100,1,100,8,1,100,1000+i,'anomaly' if i==0 else 'normal'))
            if i==0:
                db.execute('INSERT INTO alerts(transaction_id,store_id,created_ns) VALUES(?,?,?)',
                           (tid,s1,1000))
    with storage.session() as db:
        alerted=list_transactions(db,'seller',store_id=s1,alerts_only=True)
        assert len(alerted)==1 and alerted[0]['id']=='transaction-0'
        own=list_transactions(db,'seller',store_id=s1)
        assert all(r['store_id']==s1 for r in own)
        assert len(own)==500
        assert not list_transactions(db,'seller',store_id=s2,alerts_only=True)
        assert len(list_transactions(db,'admin',alerts_only=True))==1
        assert list_transactions(db,'seller',store_id=s1,date_from='2026-99-99')


def test_kafka_bad_json_and_invalid_bytes_do_not_crash_decoder():
    from kafka_worker import decode_event
    assert decode_event(b'{"transaction_id":"TX-abc"}')=={'transaction_id':'TX-abc'}
    assert decode_event(b'not valid json') is None
    assert decode_event(b'\xff') is None
    assert decode_event(b'[1,2,3]') is None
    assert decode_event(None) is None


def test_probe_windows_discovers_pymanager_pythoncore_layout(tmp_path,monkeypatch):
    import python_compat as pc
    target=tmp_path/'Python'/'pythoncore-3.14-64'/'python.exe'
    target.parent.mkdir(parents=True)
    target.write_bytes(b'')
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    monkeypatch.setenv('ProgramFiles','')
    class OK:
        returncode=0
        stdout='3.14\n'
    res=pc.probe_windows((3,14),which=lambda _:None,run=lambda argv,**kw:OK())
    assert res==(str(target),)


def test_start_addons_smoke_checks_pytest_and_trains_demo_model(monkeypatch):
    import start_addons
    from python_compat import import_smoke_code

    calls = []
    monkeypatch.setattr(start_addons, 'run', lambda cmd, timeout: calls.append((cmd, timeout)) or True)
    assert start_addons.installed()
    assert len(calls) == 1
    assert calls[0][0][1:] == ['-c', import_smoke_code()]
    assert 'pytest' in calls[0][0][-1]
    root = Path(__file__).resolve().parents[1]
    src = (root / 'start_addons.py').read_text('utf-8')
    assert 'prepare_demo_model' in src and 'model_readiness()' in src
    assert 'READY_SYNTHETIC_BASELINE' in (root / 'ml_engine.py').read_text('utf-8')
