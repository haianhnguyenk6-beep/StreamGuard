"""Regression tests for real large purchases, including legacy false negatives."""
import pytest
import storage
import analysis_service as analysis


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, 'DB_PATH', tmp_path/'quantity.sqlite3')
    monkeypatch.setattr(storage, 'HIGH_QUANTITY_THRESHOLD', 100)
    monkeypatch.setattr(analysis, 'HIGH_QUANTITY_THRESHOLD', 100)
    storage.init_db()
    with storage.session() as db:
        db.execute("INSERT INTO users(id,email,password_hash,name,role,created_at) VALUES(1,'buyer@test.invalid','x','Buyer','customer',1)")
        db.execute("INSERT INTO users(id,email,password_hash,name,role,created_at) VALUES(2,'seller@test.invalid','x','Seller','seller',1)")
        db.execute("INSERT INTO stores(id,owner_id,name,created_at) VALUES(1,2,'Store',1)")
        db.execute("INSERT INTO products(id,store_id,category_id,sku,name,price,stock,created_at) VALUES(1,1,1,'DEMO','Demo',0,200000,1)")
    return storage.DB_PATH


def add_transaction(txid, quantity, status='pending', reason=''):
    with storage.session() as db:
        db.execute("""INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                      VALUES(?,?,1,1,0,'Test address','cod',1)""",(txid,txid))
        db.execute("""INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                    transaction_hour,frequency,customer_avg_amount,occurred_ns,status,reason,anomaly_score,model_source,analyzed_ns,analysis_via)
                    VALUES(?,?,1,1,0,?,0,19,1,0,1,?,?,.09204,'isolation_forest_demo',2,'inline')""",
                   (txid,txid,quantity,status,reason))


@pytest.mark.parametrize('via',['inline','kafka'])
@pytest.mark.parametrize('quantity',[100,166666])
def test_high_quantity_overrides_normal_model(db_path,monkeypatch,via,quantity):
    add_transaction('TX-NEW',quantity)
    monkeypatch.setattr(analysis,'predict',lambda tx:dict(status='normal',score=.09204,model_source='isolation_forest_demo'))
    assert analysis.process_transaction('TX-NEW',processing_via=via)['status']=='anomaly'
    analysis.process_transaction('TX-NEW',processing_via=via)
    with storage.session() as db:
        tx=db.execute("SELECT * FROM transactions WHERE id='TX-NEW'").fetchone()
        assert tx['reason']=='high_quantity_rule' and tx['anomaly_score']==.09204
        assert tx['analysis_via']==via
        assert db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0]==1
        assert db.execute("SELECT status FROM orders").fetchone()[0]=='pending'


def test_repair_existing_normal_preserves_model_and_is_idempotent(db_path):
    add_transaction('TX-OLD',166666,'normal')
    add_transaction('TX-SMALL',99,'normal')
    add_transaction('TX-PENDING',166666)
    storage.init_db()
    storage.init_db()
    with storage.session() as db:
        old=db.execute("SELECT * FROM transactions WHERE id='TX-OLD'").fetchone()
        assert old['status']=='anomaly' and old['reason']=='high_quantity_rule'
        assert old['anomaly_score']==.09204 and old['model_source']=='isolation_forest_demo'
        assert old['analyzed_ns']==2 and old['analysis_via']=='inline'
        assert db.execute("SELECT status FROM transactions WHERE id='TX-SMALL'").fetchone()[0]=='normal'
        assert db.execute("SELECT status FROM transactions WHERE id='TX-PENDING'").fetchone()[0]=='pending'
        assert db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]==1
        assert db.execute("SELECT event FROM alert_history").fetchone()[0]=='quantity_rule_reconciled'
        assert db.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0]==1
        assert db.execute("SELECT stock FROM products").fetchone()[0]==200000
        assert db.execute("SELECT COUNT(*) FROM orders WHERE status='pending'").fetchone()[0]==3


def test_repair_does_not_reopen_resolved_alert(db_path):
    add_transaction('TX-OLD',166666,'unscored','untrained')
    with storage.session() as db:
        db.execute("INSERT INTO alerts(transaction_id,store_id,state,created_ns,resolved_ns,resolved_by) VALUES('TX-OLD',1,'resolved',1,2,2)")
    storage.init_db()
    with storage.session() as db:
        tx=db.execute("SELECT * FROM transactions").fetchone()
        assert tx['status']=='anomaly' and tx['reason']=='untrained; high_quantity_rule'
        assert db.execute("SELECT state FROM alerts").fetchone()[0]=='resolved'
