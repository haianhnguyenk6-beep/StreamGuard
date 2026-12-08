import os
import time
import sqlite3
import numpy as np
import pytest
import storage
import analysis_service
from security import generate_password_hash,check_password_hash
from translations import VI,EN,get
from ml_engine import FEATURES


@pytest.fixture
def emptydb(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'db.sqlite3')
    storage.init_db()
    return tmp_path/'db.sqlite3'


def test_languages_cover_same_keys():
    assert VI.keys()==EN.keys()
    assert get('vi','alerts')!=''
    assert get('en','alerts')=='Anomaly alerts'


def test_password_hash_salted_and_valid():
    a=generate_password_hash('secret-passphrase-123')
    b=generate_password_hash('secret-passphrase-123')
    assert a!=b
    assert check_password_hash(a,'secret-passphrase-123')
    assert not check_password_hash(a,'wrong')
    assert 'secret-passphrase' not in a


def test_password_rejects_short():
    with pytest.raises(ValueError):generate_password_hash('abc')


def test_user_roles_and_seller_store(emptydb):
    seller=storage.create_user('seller@demo.test','Long-strong-pass-2026','Seller','seller','My shop')
    customer=storage.create_user('buyer@demo.test','Long-strong-pass-2026','Buyer','customer')
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM stores WHERE owner_id=?',(customer,)).fetchone()[0]==0
        assert db.execute("SELECT role FROM users WHERE id=?",(seller,)).fetchone()[0]=='seller'


def test_duplicate_email_rejected(emptydb):
    storage.create_user('same@demo.test','Long-strong-pass-2026','One')
    with pytest.raises(sqlite3.IntegrityError):storage.create_user('same@demo.test','Long-strong-pass-2026','Two')


def test_seller_requires_store_name(emptydb):
    with pytest.raises(ValueError):storage.create_user('x@demo.test','Long-strong-pass-2026','X','seller')
    with storage.session() as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE email='x@demo.test'").fetchone()[0]==0


def populate_test_transactions(base,count=5):
    seller=storage.create_user('seller1@demo.test','Long-strong-pass-2026','Seller','seller','Store')
    buyer=storage.create_user('buyer1@demo.test','Long-strong-pass-2026','Buyer')
    with storage.session() as db:sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
    ids=[]
    for i in range(count):
        ts=base+i*1_000_000_000;oid=f'order-{i}';tid=f'tx-{i}'
        with storage.session() as db:
            db.execute('INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES(?,?,?,?,?,?,?,?)',
                       (oid,str(i),buyer,sid,150000,'123 Street','cod',ts))
            db.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                      transaction_hour,frequency,customer_avg_amount,occurred_ns) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                       (tid,oid,buyer,sid,150000,1,150000,10,i+1,150000,ts))
            db.execute('INSERT INTO outbox(transaction_id) VALUES(?)',(tid,))
        ids.append(tid)
    return ids,sid


def test_5th_transaction_is_flagged_even_without_ml(emptydb,monkeypatch):
    monkeypatch.setattr(analysis_service,'predict',lambda row:{'status':'unscored','score':None,'model_source':'not_trained'})
    ids,sid=populate_test_transactions(1_800_000_000_000_000_000)
    for txid in ids:assert analysis_service.process_transaction(txid)['ok']
    with storage.session() as db:
        records=db.execute('SELECT id,status,frequency FROM transactions ORDER BY occurred_ns').fetchall()
        assert [r['status'] for r in records]==['unscored']*4+['anomaly']
        assert db.execute('SELECT COUNT(*) FROM alerts WHERE store_id=?',(sid,)).fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0]==5


def test_idempotent_analysis_does_not_duplicate_alert(emptydb,monkeypatch):
    monkeypatch.setattr(analysis_service,'predict',lambda row:{'status':'anomaly','score':-0.2,'model_source':'isolation_forest'})
    ids,_=populate_test_transactions(1_800_000_000_000_000_000,1)
    a=analysis_service.process_transaction(ids[0]);b=analysis_service.process_transaction(ids[0])
    assert a['status']=='anomaly';assert b['duplicate']
    with storage.session() as db:assert db.execute('SELECT COUNT(*) FROM alerts').fetchone()[0]==1


def test_invalid_model_falls_back_unscored(emptydb,monkeypatch):
    monkeypatch.setattr(analysis_service,'predict',lambda row: (_ for _ in ()).throw(RuntimeError('broken model')))
    ids,_=populate_test_transactions(1_800_000_000_000_000_000,1)
    assert analysis_service.process_transaction(ids[0])['status']=='unscored'
    with storage.session() as db:
        assert db.execute("SELECT model_source FROM transactions WHERE id=?",(ids[0],)).fetchone()[0]=='model_error:RuntimeError'


def test_no_fraud_conclusions_in_anomaly_pipeline():
    import inspect
    src=inspect.getsource(analysis_service.process_transaction)
    assert 'DELETE FROM orders' not in src
    assert 'UPDATE orders' not in src
    assert 'fraud_probability' not in src
