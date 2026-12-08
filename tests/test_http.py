"""Full HTTP acceptance tests run when Flask is installed on Windows or in CI."""
import re
import time
import pytest
pytest.importorskip('flask')
from flask import session
import storage
import app as app_module


@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'DB_PATH',tmp_path/'http.db')
    monkeypatch.setenv('STREAM_MODE','inline')
    storage.init_db()
    admin=storage.create_user('admin@example.test','StrongPassword123','Admin','admin')
    seller=storage.create_user('seller@example.test','StrongPassword123','Seller','seller','Shop One')
    other=storage.create_user('other@example.test','StrongPassword123','Other Seller','seller','Shop Two')
    buyer=storage.create_user('buyer@example.test','StrongPassword123','Customer','customer')
    with storage.session() as db:
        sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(seller,)).fetchone()[0]
        sid2=db.execute('SELECT id FROM stores WHERE owner_id=?',(other,)).fetchone()[0]
        db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at) VALUES(?,?,?,?,?,?,?)''',(sid,1,'TEST001','Demo Mouse',150000,20,time.time_ns()))
        db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at) VALUES(?,?,?,?,?,?,?)''',(sid2,1,'TEST002','Other Mouse',150000,20,time.time_ns()))
    flask_app=app_module.create_app({'TESTING':True})
    return flask_app.test_client(),{'admin':admin,'seller':seller,'other':other,'buyer':buyer,'store':sid}


def sign_in(client,uid):
    with client.session_transaction() as s:s['uid']=uid;s['language']='vi';s['csrf']='token'


def post(client,path,**data):return client.post(path,data={'csrf':'token',**data},follow_redirects=False)


def test_customer_seller_admin_access(env):
    c,ids=env
    sign_in(c,ids['buyer']);assert c.get('/seller').status_code==403;assert c.get('/admin').status_code==403
    sign_in(c,ids['seller']);assert c.get('/seller').status_code==200;assert c.get('/admin').status_code==403
    sign_in(c,ids['admin']);assert c.get('/admin').status_code==200;assert c.get('/seller').status_code==403


def test_seller_cannot_change_other_store_product(env):
    c,ids=env;sign_in(c,ids['seller'])
    with storage.session() as db:pid=db.execute("SELECT id FROM products WHERE sku='TEST002'").fetchone()[0]
    assert post(c,'/seller/products/'+str(pid)+'/delete').status_code==404
    with storage.session() as db:assert db.execute('SELECT deleted FROM products WHERE id=?',(pid,)).fetchone()[0]==0


def test_admin_cannot_resolve_alerts(env):
    c,ids=env;sign_in(c,ids['admin'])
    assert c.post('/seller/alerts/1/resolve',data={'csrf':'token'}).status_code==403


def test_checkout_anomaly_does_not_cancel_order(env):
    c,ids=env;sign_in(c,ids['buyer'])
    for i in range(5):
        assert post(c,'/cart/add/1',quantity='1').status_code==302
        assert post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key=f'{i+1:032x}').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]==5
        assert db.execute('SELECT COUNT(*) FROM alerts').fetchone()[0]>=1
        assert db.execute("SELECT COUNT(*) FROM orders WHERE status='cancelled'").fetchone()[0]==0


def test_csrf_required(env):
    c,ids=env;sign_in(c,ids['seller'])
    assert c.post('/seller/products/save',data={'name':'unsafe'}).status_code==403


def test_language_change_preserves_login(env):
    c,ids=env;sign_in(c,ids['buyer'])
    assert c.get('/language/en').status_code==302
    with c.session_transaction() as s:assert s['uid']==ids['buyer'] and s['language']=='en'
    assert b'My orders' in c.get('/orders').data


def test_admin_cannot_train_models_from_ui(env):
    c,ids=env;sign_in(c,ids['admin'])
    assert c.post('/admin/models/train',data={'csrf':'token'}).status_code==404


def test_seller_cancellation_restocks_once(env):
    c,ids=env
    sign_in(c,ids['buyer'])
    assert post(c,'/cart/add/1',quantity='2').status_code==302
    assert post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='a'*32).status_code==302
    with storage.session() as db:
        oid=db.execute('SELECT id FROM orders').fetchone()[0]
        assert db.execute('SELECT stock FROM products WHERE id=1').fetchone()[0]==18
    sign_in(c,ids['seller'])
    assert post(c,'/seller/orders/'+oid+'/status',status='cancelled').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT stock FROM products WHERE id=1').fetchone()[0]==20
        assert db.execute('SELECT status FROM orders WHERE id=?',(oid,)).fetchone()[0]=='cancelled'

    post(c,'/seller/orders/'+oid+'/status',status='cancelled')
    with storage.session() as db:
        assert db.execute('SELECT stock FROM products WHERE id=1').fetchone()[0]==20


def test_completion_date_persisted_and_revenue_visible(env):
    c,ids=env;sign_in(c,ids['buyer'])
    post(c,'/cart/add/1',quantity='1')
    post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='b'*32)
    with storage.session() as db:oid=db.execute('SELECT id FROM orders').fetchone()[0]
    sign_in(c,ids['seller'])
    for status in ('confirmed','shipping','completed'):
        assert post(c,'/seller/orders/'+oid+'/status',status=status).status_code==302
    with storage.session() as db:
        order=db.execute('SELECT status,completed_at_ns FROM orders WHERE id=?',(oid,)).fetchone()
        assert order['status']=='completed' and isinstance(order['completed_at_ns'],int)
    assert c.get('/seller/revenue').status_code==200


def test_seller_can_view_normal_transaction_but_not_other_store(env):
    c,ids=env;sign_in(c,ids['buyer'])
    post(c,'/cart/add/1',quantity='1')
    post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='c'*32)
    with storage.session() as db:txid=db.execute('SELECT id FROM transactions').fetchone()[0]
    sign_in(c,ids['seller'])
    assert c.get('/seller/transactions/'+txid).status_code==200
    sign_in(c,ids['other'])
    assert c.get('/seller/transactions/'+txid).status_code==404


def test_failed_login_never_redirects_to_external_referer(env):
    c,_=env
    response=c.post('/login',data={'csrf':'token','email':'no-user@example.test','password':'bad'},
                    headers={'Referer':'https://attacker.example/redirect'},follow_redirects=False)

    assert response.status_code in (302,403)
    assert not response.headers.get('Location','').startswith('https://attacker.example')


def test_seller_alert_detail_displays_transaction_id_not_alert_id(env):
    c,ids=env;sign_in(c,ids['buyer'])
    for index in range(5):
        post(c,'/cart/add/1',quantity='1')
        post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key=f'{index+100:032x}')
    with storage.session() as db:
        alert=db.execute('SELECT id,transaction_id FROM alerts ORDER BY id DESC LIMIT 1').fetchone()
        assert alert is not None
    sign_in(c,ids['seller'])
    r=c.get('/seller/alerts/'+str(alert['id']))
    assert r.status_code==200 and alert['transaction_id'].encode() in r.data


def test_seller_alerts_are_filtered_before_the_500_row_limit(env):
    c,ids=env
    with storage.session() as db:
        sid=ids['store'];uid=ids['buyer'];t=time.time_ns()
        for i in range(510):
            oid=f'generated-order-{i}';tid=f'generated-tx-{i}'
            db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                          VALUES(?,?,?,?,?,?,?,?)''',(oid,str(i),uid,sid,200,'Street','cod',t+i*1000))
            db.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                          transaction_hour,frequency,customer_avg_amount,occurred_ns,status)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                       (tid,oid,uid,sid,200,1,200,10,1,200,t+i*1000,'anomaly' if i==0 else 'normal'))
            if i==0:
                db.execute('INSERT INTO alerts(transaction_id,store_id,created_ns) VALUES(?,?,?)',(tid,sid,t))
    sign_in(c,ids['seller'])
    response=c.get('/seller/alerts')
    assert response.status_code==200 and b'generated-tx-0' in response.data


def test_language_change_rejects_external_referer(env):
    c,ids=env;sign_in(c,ids['buyer'])
    response=c.get('/language/en',headers={'Referer':'https://attacker.example/'})
    assert response.status_code==302
    assert not response.headers.get('Location','').startswith('https://attacker.example')


def test_customer_can_buy_large_quantity_above_100_when_in_stock(env):
    c,ids=env
    with storage.session() as db:
        pid=db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at)
                          VALUES(?,?,?,?,?,?,?)''',(ids['store'],1,'BULK-1','Bulk Keyboard',250000,2500,time.time_ns())).lastrowid
    sign_in(c,ids['buyer'])
    assert post(c,f'/cart/add/{pid}',quantity='500').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT quantity FROM cart WHERE user_id=? AND product_id=?',(ids['buyer'],pid)).fetchone()[0]==500
    assert post(c,f'/cart/update/{pid}',quantity='1200').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT quantity FROM cart WHERE user_id=? AND product_id=?',(ids['buyer'],pid)).fetchone()[0]==1200
    assert post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='d'*32).status_code==302
    with storage.session() as db:
        assert db.execute('SELECT stock FROM products WHERE id=?',(pid,)).fetchone()[0]==1300
        assert db.execute('SELECT quantity FROM transactions ORDER BY occurred_ns DESC LIMIT 1').fetchone()[0]==1200

    assert post(c,f'/cart/add/{pid}',quantity='10').status_code==302
    assert post(c,f'/cart/update/{pid}',quantity='0').status_code==302
    with storage.session() as db:
        assert db.execute('SELECT COUNT(*) FROM cart WHERE user_id=? AND product_id=?',(ids['buyer'],pid)).fetchone()[0]==0


def test_multi_store_single_checkout_does_not_inflate_velocity_to_5(env):
    c,ids=env
    seller_uids=[
        storage.create_user(f's{i}@example.test','StrongPassword123','S'+str(i),'seller',f'Multi Shop {i}')
        for i in range(5)
    ]
    pids=[]
    with storage.session() as db:
        for i,uid in enumerate(seller_uids):
            sid=db.execute('SELECT id FROM stores WHERE owner_id=?',(uid,)).fetchone()[0]
            pid=db.execute('''INSERT INTO products(store_id,category_id,sku,name,price,stock,created_at)
                              VALUES(?,?,?,?,?,?,?)''',(sid,1,f'MSKU-{i}',f'Item {i}',100000,50,time.time_ns())).lastrowid
            pids.append(pid)
    sign_in(c,ids['buyer'])
    for pid in pids:
        assert post(c,f'/cart/add/{pid}',quantity='1').status_code==302
    assert post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='e'*32).status_code==302
    with storage.session() as db:
        rows=db.execute('SELECT frequency,reason FROM transactions').fetchall()
        assert len(rows)==5
        assert all(r['frequency']==1 for r in rows)
        assert all('velocity' not in (r['reason'] or '') for r in rows)


def test_admin_orders_shows_both_store_and_customer_and_tx_detail_links_order(env):
    c,ids=env;sign_in(c,ids['buyer'])
    post(c,'/cart/add/1',quantity='1')
    post(c,'/checkout',address='123 Street, Hanoi',payment='cod',checkout_key='f'*32)
    with storage.session() as db:
        oid=db.execute('SELECT id FROM orders').fetchone()[0]
        txid=db.execute('SELECT id FROM transactions').fetchone()[0]
    sign_in(c,ids['admin'])
    orders_res=c.get('/admin/orders')
    assert orders_res.status_code==200
    assert b'Shop One' in orders_res.data and b'Customer' in orders_res.data
    tx_res=c.get('/admin/transactions/'+txid)
    assert tx_res.status_code==200 and f'/admin/orders/{oid}'.encode() in tx_res.data

    assert post(c,'/admin/products/1/toggle').status_code==302
    assert c.get('/product/1').status_code==200
    sign_in(c,ids['buyer'])
    assert c.get('/product/1').status_code==404


def test_404_and_csrf_403_display_distinct_messages(env):
    c,ids=env;sign_in(c,ids['buyer'])
    r404=c.get('/this-route-does-not-exist')
    assert r404.status_code==404
    assert 'Không tìm thấy trang yêu cầu'.encode('utf-8') in r404.data
    r403=c.post('/cart/add/1',data={'quantity':'1'})
    assert r403.status_code==403
    assert 'Phiên biểu mẫu đã hết hạn'.encode('utf-8') in r403.data


def test_admin_login_requires_admin_role(env):
    c,ids=env
    assert c.get('/admin').headers['Location'].endswith('/admin/login')
    page=c.get('/admin/login')
    assert page.status_code==200 and 'Đăng nhập Admin'.encode() in page.data
    with c.session_transaction() as s:s['csrf']='token'
    response=post(c,'/admin/login',email='buyer@example.test',password='StrongPassword123')
    assert response.headers['Location'].endswith('/admin/login')
    with c.session_transaction() as s:assert 'uid' not in s
    response=post(c,'/admin/login',email='admin@example.test',password='StrongPassword123')
    assert response.headers['Location'].endswith('/admin')
    with c.session_transaction() as s:assert s['uid']==ids['admin']
