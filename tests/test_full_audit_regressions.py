"""Broader stability and scientific-evidence checks against real Flask HTTP."""
import hashlib
import json
import time

import pytest

import storage
from purchase_monitor import list_overstock_requests

@pytest.fixture
def client_env(tmp_path,monkeypatch):
    pytest.importorskip('flask')
    import app as app_module
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'audit.sqlite3')
    monkeypatch.setenv('STREAM_MODE','inline')
    storage.init_db()
    buyer=storage.create_user('audit-buyer@test.example','LongEnoughPassword123','Buyer')
    seller=storage.create_user('audit-seller@test.example','LongEnoughPassword123','Seller','seller','Audit Store')
    admin=storage.create_user('audit-admin@test.example','LongEnoughPassword123','Admin','admin')
    with storage.session() as db:
        sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        pid=db.execute('INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at) VALUES(?,?,?,?,?,?,?)',
                       (sid,1,'AUDIT-SKU','Audit Item',210000,1000,time.time_ns())).lastrowid
    app=app_module.create_app({'TESTING':True})
    return app.test_client(),dict(buyer=buyer,seller=seller,admin=admin,sid=sid,pid=pid),tmp_path


def auth(c,uid):
    with c.session_transaction() as s:
        s['uid']=uid;s['csrf']='audit_token';s['language']='vi'


def post(c,path,**data):
    return c.post(path,data={'csrf':'audit_token',**data},follow_redirects=False)


def test_inline_analysis_exception_does_not_fail_committed_checkout(client_env,monkeypatch):
    import app as app_module
    c,ids,_=client_env
    auth(c,ids['buyer'])
    assert post(c,f'/cart/add/{ids["pid"]}',quantity='2').status_code==302
    def fail(_id):raise RuntimeError('simulated scoring failure after checkout commit')
    monkeypatch.setattr(app_module,'process_transaction',fail)
    r=post(c,'/checkout',address='Audit Street Hanoi',payment='cod',checkout_key='a'*32)
    assert r.status_code==302 and r.location.endswith('/orders')
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==1
        assert db.execute('SELECT stock FROM products WHERE id=?',(ids['pid'],)).fetchone()[0]==998
        assert db.execute("SELECT status FROM transactions").fetchone()[0]=='pending'
        assert db.execute('SELECT published_ns FROM outbox').fetchone()[0] is None

    assert post(c,'/checkout',address='Audit Street Hanoi',payment='cod',checkout_key='a'*32).status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==1
        assert db.execute('SELECT stock FROM products WHERE id=?',(ids['pid'],)).fetchone()[0]==998


def test_previous_failed_scoring_is_retried_on_next_valid_checkout(client_env,monkeypatch):
    import app as app_module
    import analysis_service
    c,ids,_=client_env;auth(c,ids['buyer'])
    post(c,f'/cart/add/{ids["pid"]}',quantity='1')
    original=app_module.process_transaction
    calls=[0]
    def fail_once(txid):
        calls[0]+=1
        if calls[0]==1:raise RuntimeError('transient failure')
        return original(txid)
    monkeypatch.setattr(app_module,'process_transaction',fail_once)
    assert post(c,'/checkout',address='Audit Street Hanoi',payment='cod',checkout_key='b'*32).status_code==302
    post(c,f'/cart/add/{ids["pid"]}',quantity='1')
    assert post(c,'/checkout',address='Audit Street Hanoi',payment='cod',checkout_key='c'*32).status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==2
        assert db.execute('SELECT COUNT(*) FROM outbox WHERE published_ns IS NULL').fetchone()[0]==0
        assert db.execute("SELECT COUNT(*) FROM transactions WHERE status='pending'").fetchone()[0]==0


def test_admin_cannot_see_stale_credit_metrics_if_csv_deleted(client_env,monkeypatch):
    import app as app_module
    c,ids,tmp=client_env
    root=tmp/'project';(root/'reports'/'research'/'credit').mkdir(parents=True)
    data_dir=root/'data'/'kaggle'/'creditcard';data_dir.mkdir(parents=True)
    data_file=data_dir/'creditcard.csv';data_file.write_bytes(b'fake CSV content')
    sha=hashlib.sha256(data_file.read_bytes()).hexdigest()
    (root/'reports'/'research'/'credit'/'evidence.json').write_text(json.dumps({
        'source_sha256':sha,'raw_quality':{'truncated':False},'research':{'models':[
            {'model':'Test-Anomaly-Model','precision':0.5,'recall':0.6,'f1':0.55,'fpr':0.01}]}}))
    monkeypatch.setattr(app_module,'ROOT',root)
    auth(c,ids['admin'])
    assert b'Test-Anomaly-Model' in c.get('/admin/models').data
    data_file.unlink()
    assert b'Test-Anomaly-Model' not in c.get('/admin/models').data


def test_many_resolved_attempts_do_not_hide_old_unresolved_event(client_env):
    c,ids,_=client_env;now=time.time_ns()
    with storage.session() as db:
        for i in range(140):
            db.execute('''INSERT INTO purchase_attempts(customer_id,store_id,product_id,requested_quantity,
                          available_stock,source,state,created_ns) VALUES(?,?,?,?,?,?,?,?)''',
                       (ids['buyer'],ids['sid'],ids['pid'],2000+i,1000,'cart_add','resolved',now+i))
        db.execute('''INSERT INTO purchase_attempts(customer_id,store_id,product_id,requested_quantity,
                          available_stock,source,state,created_ns) VALUES(?,?,?,?,?,?,?,?)''',
                   (ids['buyer'],ids['sid'],ids['pid'],1777,1000,'cart_add','new',now-1000))
        row=list_overstock_requests(db,store_id=ids['sid'],limit=20)
        assert row[0]['state']=='new' and row[0]['requested_quantity']==1777
    auth(c,ids['seller'])
    first=c.get('/seller/alerts')
    assert first.status_code==200 and b'1777' in first.data and b'attempt_page=2' in first.data
    second=c.get('/seller/alerts?attempt_page=2')
    assert second.status_code==200 and b'attempt_page=1' in second.data


def test_streamguard_health_identifier_matches_same_checkout_directory(client_env):
    import app as app_module
    c,_,_=client_env
    response=c.get('/api/health')
    assert response.status_code==200
    assert response.json['service']=='streamguard'
    assert response.json['instance_id']==__import__('instance_identity').get_instance_id(app_module.ROOT)


def test_first_run_demo_seller_is_accessible_with_chosen_password(tmp_path,monkeypatch):
    pytest.importorskip('flask')
    import app as app_module
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'setup.db')
    monkeypatch.setenv('STREAM_MODE','inline')
    c=app_module.create_app({'TESTING':True}).test_client()
    assert c.get('/setup').status_code==200
    with c.session_transaction() as s:
        csrf=s['csrf']
    response=c.post('/setup',data={
        'csrf':csrf,'name':'Admin Demo','email':'demo-admin@example.test',
        'password':'VeryStrongAdmin123','seed_demo':'1',
        'demo_seller_password':'KnownDemoSeller123',
    })
    assert response.status_code==302 and '/login' in response.location
    with storage.session() as db:
        seller=db.execute("SELECT password_hash FROM users WHERE email='seller-demo@localhost.test'").fetchone()
        assert seller is not None
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0]==8
        assert db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]==1
    from security import check_password_hash
    assert check_password_hash(seller['password_hash'],'KnownDemoSeller123')
    response=c.post('/login',data={'csrf':csrf,'email':'seller-demo@localhost.test',
                                  'password':'KnownDemoSeller123'})
    assert response.status_code==302 and response.location.endswith('/seller')


def test_invalid_demo_password_does_not_prematurely_lock_admin_setup(tmp_path,monkeypatch):
    pytest.importorskip('flask')
    import app as app_module
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'setup-invalid.db')
    c=app_module.create_app({'TESTING':True}).test_client()
    c.get('/setup')
    with c.session_transaction() as s:csrf=s['csrf']
    response=c.post('/setup',data={
        'csrf':csrf,'name':'Admin Demo','email':'demo-admin@example.test',
        'password':'ValidAdminPassword123','seed_demo':'1','demo_seller_password':'short',
    })
    assert response.status_code==302 and response.location.endswith('/setup')
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0


def test_seed_demo_rolls_back_seller_account_on_product_insert_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'failed-seed.db')
    storage.init_db()
    with storage.session() as db:
        db.execute("""CREATE TRIGGER fail_catalog BEFORE INSERT ON products
                     BEGIN SELECT RAISE(ABORT,'catalog unavailable'); END""")
    with pytest.raises(__import__('sqlite3').DatabaseError):
        storage.seed_demo('ValidDemoSeller123')
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM stores').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM products').fetchone()[0]==0


def test_instance_identity_is_persistent_per_project_and_separates_copies(tmp_path):
    from instance_identity import get_instance_id
    first=tmp_path/'installation_one';second=tmp_path/'installation_two'
    token=get_instance_id(first)
    assert get_instance_id(first)==token and len(token)==32
    assert get_instance_id(second)!=token

    assert (first/'data'/'instance.id').read_text().strip()==token
