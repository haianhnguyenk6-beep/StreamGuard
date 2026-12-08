"""Regression tests for high-quantity purchases and over-stock monitoring."""
import time
import pytest
import storage
import analysis_service
from purchase_monitor import record_overstock_request, list_overstock_requests


@pytest.fixture
def http_env(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    from app import create_app
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'large_quantity.sqlite3')
    monkeypatch.setenv('STREAM_MODE','inline')
    storage.init_db()
    seller=storage.create_user('seller@example.test','StrongPassword123','Seller','seller','Seller Store')
    other=storage.create_user('other@example.test','StrongPassword123','Other','seller','Other Store')
    buyer=storage.create_user('buyer@example.test','StrongPassword123','Buyer')
    admin=storage.create_user('admin@example.test','StrongPassword123','Admin','admin')
    with storage.session() as db:
        sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        other_sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(other,)).fetchone()[0]
        pid=db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at)
                       VALUES(?,?,?,?,?,?,?)''',(sid,1,'LARGE01','Large product',250000,250,time.time_ns())).lastrowid
        other_pid=db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at)
                       VALUES(?,?,?,?,?,?,?)''',(other_sid,1,'LARGE02','Other product',100000,10,time.time_ns())).lastrowid
    client=create_app({'TESTING':True}).test_client()
    return client,dict(seller=seller,other=other,buyer=buyer,admin=admin,sid=sid,pid=pid,other_pid=other_pid)


def sign_in(c,uid):
    with c.session_transaction() as s:
        s['uid']=uid;s['language']='vi';s['csrf']='test-token'


def post(c,path,**data):
    return c.post(path,data={'csrf':'test-token',**data},follow_redirects=False)


def test_allow_large_quantity_if_available_even_without_trained_ai(http_env,monkeypatch):
    c,x=http_env
    monkeypatch.setattr(analysis_service,'predict',lambda tx:{'status':'unscored','score':None,'model_source':'not_trained'})
    sign_in(c,x['buyer'])
    assert post(c,f"/cart/add/{x['pid']}",quantity='150').status_code==302
    assert post(c,'/checkout',address='Test street, Hanoi',payment='cod',checkout_key='a'*32).status_code==302
    with storage.session() as db:
        order=db.execute('SELECT status,total FROM orders').fetchone()
        tx=db.execute('SELECT quantity,status,reason,model_source FROM transactions').fetchone()
        assert order['status']=='pending' and order['total']==150*250000
        assert tx['quantity']==150 and tx['status']=='anomaly'
        assert 'high_quantity_rule' in tx['reason']
        assert db.execute('SELECT COUNT(*) FROM alerts').fetchone()[0]==1
        assert db.execute('SELECT stock FROM products WHERE id=?',(x['pid'],)).fetchone()[0]==100
        assert db.execute('SELECT COUNT(*) FROM purchase_attempts').fetchone()[0]==0
    sign_in(c,x['seller'])
    assert c.get('/seller/alerts').status_code==200
    assert b'High' not in c.get('/seller/alerts').data


def test_overstock_add_logs_attempt_but_does_not_create_order(http_env):
    c,x=http_env;sign_in(c,x['buyer'])
    result=post(c,f"/cart/add/{x['pid']}",quantity='600')
    assert result.status_code==302
    assert c.get('/product/'+str(x['pid'])).status_code==200
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM cart').fetchone()[0]==0
        assert db.execute('SELECT stock FROM products WHERE id=?',(x['pid'],)).fetchone()[0]==250
        a=db.execute('SELECT * FROM purchase_attempts').fetchone()
        assert a['requested_quantity']==600 and a['available_stock']==250 and a['source']=='cart_add'
    sign_in(c,x['seller'])
    page=c.get('/seller/alerts')
    assert page.status_code==200 and b'600' in page.data
    sign_in(c,x['other'])
    page=c.get('/seller/alerts')
    assert page.status_code==200 and b'600' not in page.data
    sign_in(c,x['admin'])
    page=c.get('/admin/transactions')
    assert page.status_code==200 and b'600' in page.data


def test_overstock_update_keeps_previous_cart_quantity(http_env):
    c,x=http_env;sign_in(c,x['buyer'])
    assert post(c,f"/cart/add/{x['pid']}",quantity='5').status_code==302
    assert post(c,f"/cart/update/{x['pid']}",quantity='999').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT quantity FROM cart').fetchone()[0]==5
        a=db.execute('SELECT requested_quantity,source FROM purchase_attempts').fetchone()
        assert a['requested_quantity']==999 and a['source']=='cart_update'


def test_stock_changed_before_checkout_is_monitored_idempotently(http_env):
    c,x=http_env;sign_in(c,x['buyer'])
    assert post(c,f"/cart/add/{x['pid']}",quantity='30').status_code==302
    with storage.session() as db:
        db.execute('UPDATE products SET stock=3 WHERE id=?',(x['pid'],))
    key='c'*32
    for i in range(2):
        assert post(c,'/checkout',address='Hanoi 123',payment='cod',checkout_key=key).status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM purchase_attempts').fetchone()[0]==1
        a=db.execute('SELECT * FROM purchase_attempts').fetchone()
        assert a['source']=='checkout' and a['available_stock']==3 and a['requested_quantity']==30
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]==0
        assert db.execute('SELECT stock FROM products WHERE id=?',(x['pid'],)).fetchone()[0]==3
        assert db.execute('SELECT quantity FROM cart').fetchone()[0]==30


def test_seller_only_can_resolve_own_store_attempt(http_env):
    c,x=http_env;sign_in(c,x['buyer'])
    post(c,f"/cart/add/{x['pid']}",quantity='999')
    with storage.session() as db:
        attempt_id=db.execute('SELECT id FROM purchase_attempts').fetchone()[0]
    uri=f'/seller/purchase-attempts/{attempt_id}/resolve'
    sign_in(c,x['admin']);assert post(c,uri).status_code==403
    sign_in(c,x['other']);assert post(c,uri).status_code==404
    sign_in(c,x['seller']);assert post(c,uri).status_code==302
    assert post(c,uri).status_code==404
    with storage.session() as db:
        a=db.execute('SELECT state,resolved_by FROM purchase_attempts').fetchone()
        assert a['state']=='resolved' and a['resolved_by']==x['seller']
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==0


def test_cannot_bypass_csrf_on_attempt_resolution(http_env):
    c,x=http_env;sign_in(c,x['seller'])
    assert c.post('/seller/purchase-attempts/1/resolve').status_code==403


def test_attempt_deduplicates_rapid_retries(http_env):
    c,x=http_env;sign_in(c,x['buyer'])
    for i in range(3):
        assert post(c,f"/cart/add/{x['pid']}",quantity='700').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM purchase_attempts').fetchone()[0]==1


def test_product_form_allows_monitoring_over_available_stock(http_env):
    c,x=http_env
    page=c.get('/product/'+str(x['pid']))
    assert page.status_code==200
    assert b'max="1000000"' in page.data
    sign_in(c,x['buyer'])
    assert b'max="1000000"' in c.get('/product/'+str(x['pid'])).data
