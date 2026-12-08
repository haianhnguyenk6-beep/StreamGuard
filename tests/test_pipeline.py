"""Additional anti-overclaiming checks for offline, streaming, drift and evidence."""
import json
import time
import numpy as np
import pytest
import storage
import adaptive_online
from verify_stream import verify
from demo_data import prepare_demo_model
from ml_engine import predict, MODEL_PATH


@pytest.fixture
def db(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'shop.sqlite3')
    storage.init_db()
    return tmp_path


def fill_transaction(db,via=None,analyzed=True):
    buyer=storage.create_user('buyer@example.test','StrongSecurePassword!','Buyer','customer')
    seller=storage.create_user('seller@example.test','StrongSecurePassword!','Seller','seller','Store')
    with storage.session() as conn:
        store=conn.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        ns=time.time_ns()
        conn.execute('INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES(?,?,?,?,?,?,?,?)',
                     ('ORD-1','checkout-1',buyer,store,100000,'Address 123','cod',ns))
        conn.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                 transaction_hour,frequency,customer_avg_amount,occurred_ns,status,analyzed_ns,analysis_via)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                 ('TX-1','ORD-1',buyer,store,100000,1,100000,10,1,100000,ns,'normal' if analyzed else 'pending',
                  ns+5_000_000 if analyzed else None,via if via in ('inline','kafka') and analyzed else 'unknown'))
        conn.execute('INSERT INTO outbox(transaction_id,published_ns,published_via) VALUES(?,?,?)',
                     ('TX-1',ns+2_000_000 if via else None,via))


def test_inline_transaction_never_passes_kafka_probe(db):
    fill_transaction(db,'inline')
    assert verify('TX-1')['verified'] is False


def test_unconsumed_kafka_event_does_not_pass_probe(db):
    fill_transaction(db,'kafka',analyzed=False)
    assert verify('TX-1')['verified'] is False


def test_kafka_marked_and_analyzed_event_can_pass_probe(db):
    fill_transaction(db,'kafka')
    report=verify('TX-1')
    assert report['verified'] is True
    assert report['end_to_end_ms']==5.0


def test_psi_shift_and_no_shift():
    baseline=np.arange(80,dtype=float)
    assert adaptive_online.psi(baseline,baseline)<.01
    assert adaptive_online.psi(baseline,baseline+1000)>1


def test_automatic_retraining_requires_existing_model(db,tmp_path,monkeypatch):
    monkeypatch.setattr(adaptive_online,'MODEL_PATH',tmp_path/'missing.joblib')
    assert adaptive_online.maybe_retrain()['status']=='disabled_or_untrained'


def test_synthetic_baseline_is_named_and_not_fraud_probability(tmp_path,monkeypatch):
    import demo_data
    import ml_engine
    path=tmp_path/'model.joblib'
    monkeypatch.setattr(demo_data,'MODEL_PATH',path)
    monkeypatch.setattr(ml_engine,'MODEL_PATH',path)
    monkeypatch.setattr(demo_data,'ROOT',tmp_path)
    report=demo_data.prepare_demo_model()
    assert report['training']=='SYNTHETIC DEMO BASELINE ONLY'
    assert path.exists()
    value=predict(dict(quantity=1,unit_price_avg=150000,amount=150000,transaction_hour=15,
                       frequency=1,customer_avg_amount=150000))
    assert value['model_source']=='isolation_forest_demo'
    assert 'fraud_probability' not in value


def test_adaptive_drift_retrain_records_history(db,tmp_path,monkeypatch):
    import joblib
    from sklearn.ensemble import IsolationForest
    from sklearn.preprocessing import StandardScaler
    from ml_engine import FEATURES
    rng=np.random.default_rng(42)
    training=np.column_stack((rng.integers(1,3,100),rng.normal(100000,5000,100),
                 rng.normal(130000,5000,100),rng.integers(9,21,100),rng.integers(1,3,100),
                 rng.normal(130000,5000,100)))
    scaler=StandardScaler().fit(training)
    fitted=IsolationForest(n_estimators=20,random_state=42,contamination=.03).fit(scaler.transform(training))
    output=tmp_path/'adaptive.joblib'
    joblib.dump({'model':fitted,'scaler':scaler,'features':FEATURES,'trained_rows':100,
                 'currency':'VND','reference_amounts':training[:,2].tolist(),'origin':'synthetic_demo'},output)
    monkeypatch.setattr(adaptive_online,'MODEL_PATH',output)
    monkeypatch.setenv('STREAMGUARD_ADAPTIVE','1')
    buyer=storage.create_user('buyer-adapt@example.test','StrongSecurePassword!','Buyer')
    seller=storage.create_user('seller-adapt@example.test','StrongSecurePassword!','Seller','seller','Store')
    with storage.session() as conn:
        store=conn.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        for i in range(80):
            stamp=1_800_000_000_000_000_000+i*1_000_000_000
            order=f'O-{i}';tx=f'T-{i}'
            conn.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                            VALUES(?,?,?,?,?,?,?,?)''',(order,str(i),buyer,store,1000000,'Street 123','cod',stamp))
            conn.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                  transaction_hour,frequency,customer_avg_amount,occurred_ns,status,model_source)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(tx,order,buyer,store,1000000,1,1000000,10,1,1000000,stamp,'normal','isolation_forest_demo'))
    output_status=adaptive_online.maybe_retrain()
    assert output_status['status']=='updated'
    with storage.session() as conn:
        rec=conn.execute('SELECT * FROM model_updates').fetchall()
    assert len(rec)==1 and rec[0]['normal_records']==80
    assert joblib.load(output)['origin']=='adaptive_synthetic_demo'
    import ml_engine
    monkeypatch.setattr(ml_engine,'MODEL_PATH',output)
    assert ml_engine.predict(dict(quantity=1,unit_price_avg=1000000,amount=1000000,
                  transaction_hour=10,frequency=1,customer_avg_amount=1000000))['model_source']=='isolation_forest_demo'


def test_forged_kafka_published_flag_cannot_prove_inline_processing(db):
    fill_transaction(db, 'kafka', analyzed=True)
    with storage.session() as conn:
        conn.execute("UPDATE transactions SET analysis_via='inline' WHERE id='TX-1'")
    report=verify('TX-1')
    assert not report['verified']
    assert report['transaction']['published_via']=='kafka'
    assert report['transaction']['analysis_via']=='inline'


def test_unmarked_legacy_kafka_analysis_is_not_certified(db):
    fill_transaction(db,'kafka',analyzed=True)
    with storage.session() as conn:
        conn.execute("UPDATE transactions SET analysis_via='unknown' WHERE id='TX-1'")
    assert not verify('TX-1')['verified']


def test_actual_processing_path_is_persisted_for_inline_and_kafka(db,monkeypatch):
    import analysis_service
    from ml_engine import predict
    fill_transaction(db,analyzed=False)
    monkeypatch.setattr(analysis_service,'predict',lambda _: {'status':'normal','score':.01,'model_source':'test'})
    result=analysis_service.process_transaction('TX-1',processing_via='kafka')
    assert result['analysis_via']=='kafka'
    assert analysis_service.process_transaction('TX-1',processing_via='inline')['analysis_via']=='kafka'
    with storage.session() as conn:
        assert conn.execute("SELECT analysis_via FROM transactions WHERE id='TX-1'").fetchone()[0]=='kafka'
