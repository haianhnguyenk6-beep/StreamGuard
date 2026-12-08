"""Follow-up audit: concurrency, seller alert paging, evidence integrity and startup state."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import time

import numpy as np
import pytest
import storage
from transaction_service import list_transactions


def test_initial_admin_race_is_serialized(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, 'DB_PATH', tmp_path/'parallel_admin.sqlite3')
    storage.init_db()

    def attempt(i):
        try:
            return storage.create_first_admin(f'parallel-{i}@example.test',
                                              'SafeLongPassword123', f'Admin {i}')
        except storage.AdminAlreadyExists:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes=list(pool.map(attempt, range(5)))
    assert sum(i is not None for i in outcomes)==1
    with storage.session() as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]==1


def test_failed_first_admin_insert_not_leave_half_account(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, 'DB_PATH', tmp_path/'first_admin.sqlite3')
    storage.init_db()
    with pytest.raises(ValueError):
        storage.create_first_admin('x@example.test','short','Bad admin')
    with storage.session() as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]==0


def test_unresolved_seller_alerts_visible_over_500_and_paginated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, 'DB_PATH', tmp_path/'alerts.sqlite3')
    storage.init_db()
    owner=storage.create_user('owner@example.test','StrongPassword123','Owner','seller','My Store')
    other=storage.create_user('other@example.test','StrongPassword123','Other','seller','Other Store')
    buyer=storage.create_user('buyer@example.test','StrongPassword123','Buyer')
    with storage.session() as db:
        sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(owner,)).fetchone()[0]
        other_sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(other,)).fetchone()[0]
        now=time.time_ns()
        for i in range(520):
            target_sid=other_sid if i==519 else sid
            oid=f'order-{i}'; tid=f'tx-{i}'
            db.execute('INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES(?,?,?,?,?,?,?,?)',
                       (oid,str(i),buyer,target_sid,100,'Street','cod',now+i*1000))
            db.execute('INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,transaction_hour,frequency,customer_avg_amount,occurred_ns,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       (tid,oid,buyer,target_sid,100,1,100,10,1,100,now+i*1000,'anomaly'))
            db.execute('INSERT INTO alerts(transaction_id,store_id,state,created_ns) VALUES(?,?,?,?)',
                       (tid,target_sid,'new' if i<125 else 'resolved',now+i*1000))
        page1=list_transactions(db,'seller',store_id=sid,alerts_only=True,limit=101)
        page2=list_transactions(db,'seller',store_id=sid,alerts_only=True,limit=101,offset=100)
        assert len(page1)==101
        assert len(page2)==101
        assert all(x['alert_state']=='new' for x in page1)
        assert any(x['alert_state']=='new' for x in page2)
        assert 'tx-0' in {x['id'] for x in page2}
        assert 'tx-519' not in {x['id'] for x in page1+page2}


def test_seller_alerts_page_links_and_role_boundary(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    import app as app_module
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'seller_ui.sqlite3')
    storage.init_db()
    seller=storage.create_user('seller@test.example','LongPassword123','Seller','seller','Test store')
    customer=storage.create_user('buyer@test.example','LongPassword123','Buyer')
    with storage.session() as db:
        sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        for i in range(135):
            oid=f'o{i}';tid=f't{i}'
            db.execute('INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES(?,?,?,?,?,?,?,?)',
                       (oid,str(i),customer,sid,100,'Street','cod',1000000+i))
            db.execute('INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,transaction_hour,frequency,customer_avg_amount,occurred_ns,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       (tid,oid,customer,sid,100,1,100,10,1,100,1000000+i,'anomaly'))
            db.execute('INSERT INTO alerts(transaction_id,store_id,state,created_ns) VALUES(?,?,?,?)',
                       (tid,sid,'new',1000000+i))
    client=app_module.create_app({'TESTING':True}).test_client()
    with client.session_transaction() as sess:
        sess['uid']=seller;sess['language']='vi';sess['csrf']='token'
    r=client.get('/seller/alerts')
    assert r.status_code==200 and b'alert_page=2' in r.data
    assert len(r.data)<180000
    r2=client.get('/seller/alerts?alert_page=2')
    assert r2.status_code==200 and b'alert_page=1' in r2.data
    with client.session_transaction() as sess:sess['uid']=customer
    assert client.get('/seller/alerts').status_code==403


def test_adaptive_policy_no_positive_labels_uses_missing_not_zero():
    from research import adaptive_policy_experiment
    rng=np.random.default_rng(1234)
    x=rng.normal(size=(510,6))
    labels=np.zeros(510,dtype=int)
    policy=adaptive_policy_experiment(x,labels)
    assert policy and all(p['mean_f1'] is None for p in policy)
    assert all(w['f1'] is None and w['positive_count']==0 for p in policy for w in p['windows'])


def test_new_addons_session_resets_old_pass_indicators(tmp_path, monkeypatch):
    import start_addons
    monkeypatch.setattr(start_addons,'STATUS',tmp_path/'EXTRAS_STATUS.json')
    monkeypatch.setattr(start_addons,'LOG_DIR',tmp_path)
    start_addons.save(ai='PASS_MODEL_FIT',kafka='WORKERS_STARTED_NOT_YET_E2E_VALIDATED',demo_model='READY_SYNTHETIC_BASELINE')
    start_addons.save(ai='CHECKING',kafka='PENDING',research='PENDING')
    status=json.loads((tmp_path/'EXTRAS_STATUS.json').read_text('utf-8'))
    assert status=={'ai':'CHECKING','kafka':'PENDING','research':'PENDING'}
