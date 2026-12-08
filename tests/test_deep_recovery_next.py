"""Regression coverage for the third deep review; no live Kafka claims."""
from concurrent.futures import ThreadPoolExecutor
import time
import numpy as np
import pandas as pd
import pytest
import storage
from analysis_service import pending_inline_ids
from kafka_worker import pending_publications
from transaction_service import list_transactions
from verify_stream import verify
import ml_engine
import start_all
from test_pipeline import fill_transaction


@pytest.fixture
def db(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'review.sqlite3')
    storage.init_db()
    return tmp_path


def test_acknowledged_but_unanalyzed_event_recoverable(db):
    fill_transaction(db,'kafka',analyzed=False)
    with storage.session() as conn:
        stamp=conn.execute('SELECT published_ns FROM outbox').fetchone()[0]
        assert pending_inline_ids(conn)==['TX-1']
        assert not pending_publications(conn,stamp+119_000_000_000)
        assert [r[0] for r in pending_publications(conn,stamp+120_000_000_000)]==['TX-1']
        conn.execute("UPDATE transactions SET status='normal' WHERE id='TX-1'")
        assert not pending_inline_ids(conn)
        assert not pending_publications(conn,stamp+121_000_000_000)


def test_rule_only_anomaly_is_not_model_score(db):
    fill_transaction(db,'kafka')
    with storage.session() as conn:
        conn.execute("UPDATE transactions SET status='anomaly',model_source='not_trained',reason='velocity' WHERE id='TX-1'")
    report=verify('TX-1')
    assert report['verified'] and not report['model_scored']
    with storage.session() as conn:
        conn.execute("UPDATE transactions SET anomaly_score=-0.1,model_source='isolation_forest_demo' WHERE id='TX-1'")
    assert verify('TX-1')['model_scored']


@pytest.mark.parametrize('value',['9223372036854775808','9'*5000,'bad','-1'])
def test_invalid_store_filter_returns_empty_without_overflow(db,value):
    fill_transaction(db)
    with storage.session() as conn:
        assert list_transactions(conn,'admin',filter_store=value)==[]
        assert len(list_transactions(conn,'admin'))==1


def test_incomplete_virtualenv_preserved(tmp_path,monkeypatch):
    monkeypatch.setattr(start_all,'ROOT',tmp_path)
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path/'reports')
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'reports'/'status.json')
    venv=tmp_path/'.venv';venv.mkdir();(venv/'keep.txt').write_text('old data')
    selected,py=start_all._usable_venv((3,13))
    assert selected != venv and not py.exists()
    assert (venv/'keep.txt').read_text()=='old data'


def test_concurrent_legacy_migration(db):
    with storage.session() as conn:
        conn.execute('ALTER TABLE orders DROP COLUMN completed_at_ns')

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _:storage.init_db(),range(5)))
    with storage.session() as conn:
        assert 'completed_at_ns' in [r['name'] for r in conn.execute('PRAGMA table_info(orders)')]


def test_existing_model_validation_distinguishes_provenance(tmp_path,monkeypatch):
    path=tmp_path/'model.joblib';monkeypatch.setattr(ml_engine,'MODEL_PATH',path)
    src=tmp_path/'local.csv'
    rng=np.random.default_rng(21)
    pd.DataFrame(rng.uniform(1,1000,(90,6)),columns=ml_engine.FEATURES).to_csv(src,index=False)
    ml_engine.train_site_model(src)
    assert ml_engine.model_readiness()=='READY_EXISTING_LOCAL_MODEL_PROVENANCE_NOT_VERIFIED'
    path.write_bytes(b'invalid artifact')
    with pytest.raises(Exception):ml_engine.model_readiness()


def test_no_positive_label_comparison_uses_na(tmp_path):
    rng=np.random.default_rng(22)
    df=pd.DataFrame(rng.uniform(1,1000,(90,6)),columns=ml_engine.FEATURES)
    df['label']=0;src=tmp_path/'data.csv';df.to_csv(src,index=False)
    result=ml_engine.compare_models(src,tmp_path/'results')
    assert all(r['recall'] is None and r['f1'] is None for r in result)


def test_http_invalid_input_does_not_500(db):
    pytest.importorskip('flask')
    import app
    client=app.create_app({'TESTING':True}).test_client()
    with client.session_transaction() as sess:sess['csrf']='ascii-token'
    assert client.post('/login',data={'csrf':'ký tự sai'}).status_code==403
    assert client.get('/product/9223372036854775808').status_code==404
    assert client.post('/login',data={'csrf':'ascii-token'},headers={'Referer':'http://['}).status_code==302
