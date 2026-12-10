"""Requirements regression: startup preparation and real adaptive model update."""
import joblib
import numpy as np
import pytest
import storage
import report_worker
import prepare_datasets
import adaptive_online


def test_prepare_only_never_runs_benchmark(monkeypatch):
    monkeypatch.setattr(prepare_datasets,'locate_archives',
                        lambda:dict.fromkeys(('retail','credit','cosmetics'),'VERIFIED_EXISTING'))
    calls=[]
    def imported():
        calls.append('import')
        return {str(i):'IMPORTED' for i in range(7)}
    monkeypatch.setattr(report_worker,'import_local_archives',imported)
    def forbidden(*args,**kwargs):
        pytest.fail('Website startup must not run offline benchmark or acceptance')
    monkeypatch.setattr(report_worker,'run_all',forbidden)
    monkeypatch.setattr(report_worker,'generate',forbidden)
    report_worker.main(['--prepare-only'])
    assert calls==['import']


def test_prepare_only_rejects_incomplete_import(monkeypatch):
    monkeypatch.setattr(prepare_datasets,'locate_archives',
                        lambda:dict.fromkeys(('retail','credit','cosmetics'),'VERIFIED_EXISTING'))
    monkeypatch.setattr(report_worker,'import_local_archives',lambda:{'one':'IMPORTED'})
    with pytest.raises(SystemExit) as exc:
        report_worker.main(['--prepare-only'])
    assert exc.value.code==2


def test_real_adaptive_retrain_and_audit(monkeypatch,tmp_path):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'adaptive.sqlite3')
    monkeypatch.setenv('STREAMGUARD_ADAPTIVE','1')
    monkeypatch.setattr(adaptive_online,'PSI_THRESHOLD',.25)
    model_path=tmp_path/'model.joblib'
    monkeypatch.setattr(adaptive_online,'MODEL_PATH',model_path)
    joblib.dump({'reference_amounts':[10.]*80,'origin':'synthetic_demo',
                 'features':adaptive_online.FEATURES,'currency':'VND'},model_path)
    storage.init_db()
    with storage.session() as db:
        db.execute("INSERT INTO users(id,email,password_hash,name,role,created_at) VALUES(1,'b@test.invalid','x','Buyer','customer',1)")
        db.execute("INSERT INTO users(id,email,password_hash,name,role,created_at) VALUES(2,'s@test.invalid','x','Seller','seller',1)")
        db.execute("INSERT INTO stores(id,owner_id,name,created_at) VALUES(1,2,'Store',1)")
        for i in range(81):
            oid=f'O-{i}'
            db.execute("INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns) VALUES(?,?,1,1,100,'Test address','cod',?)",(oid,oid,i))
            db.execute("""INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,transaction_hour,frequency,customer_avg_amount,occurred_ns,status,model_source)
                          VALUES(?,?,1,1,100,?,100,12,1,100,?,?,'isolation_forest_demo')""",
                       (f'T-{i}',oid,1 if i<80 else 166666,i,'normal' if i<80 else 'anomaly'))
    result=adaptive_online.maybe_retrain()
    assert result['status']=='updated' and result['rows']==80
    saved=joblib.load(model_path)
    assert saved['origin']=='adaptive_synthetic_demo'
    assert saved['trained_rows']==80
    assert np.isfinite(saved['model'].decision_function(saved['scaler'].transform([[1,100,100,12,1,100]]))).all()
    with storage.session() as db:
        row=db.execute('SELECT normal_records,psi_amount FROM model_updates').fetchone()
        assert row['normal_records']==80 and row['psi_amount']>=.25
        assert db.execute("SELECT status FROM transactions WHERE id='T-80'").fetchone()[0]=='anomaly'
