"""Regression tests for calibrated ML out-of-support detection and UI/UX bug fixes."""
from __future__ import annotations

import io
import time
import joblib
import numpy as np
import pytest

import analysis_service
import demo_data
import ml_engine
import storage


@pytest.fixture
def web_env(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    import app as app_module

    monkeypatch.setattr(storage, 'DB_PATH', tmp_path / 'fixes.sqlite3')
    monkeypatch.setattr(app_module, 'ROOT', tmp_path)
    (tmp_path / 'static' / 'img').mkdir(parents=True, exist_ok=True)
    model_file = tmp_path / 'models' / 'shop_isolation_forest.joblib'
    monkeypatch.setattr(ml_engine, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'ROOT', tmp_path)
    monkeypatch.setenv('STREAM_MODE', 'inline')
    demo_data.prepare_demo_model()

    storage.init_db()
    admin = storage.create_user('admin@fix.test', 'StrongPassword123', 'Admin User', 'admin')
    seller = storage.create_user('seller@fix.test', 'StrongPassword123', 'Seller User', 'seller', 'Fix Shop')
    other = storage.create_user('other@fix.test', 'StrongPassword123', 'Other Seller', 'seller', 'Other Shop')
    buyer = storage.create_user('buyer@fix.test', 'StrongPassword123', 'Buyer User', 'customer')
    with storage.session() as db:
        sid = db.execute('SELECT id FROM stores WHERE owner_id=?', (seller,)).fetchone()[0]
        other_sid = db.execute('SELECT id FROM stores WHERE owner_id=?', (other,)).fetchone()[0]
    flask_app = app_module.create_app({'TESTING': True})
    return flask_app.test_client(), {
        'admin': admin,
        'seller': seller,
        'other': other,
        'buyer': buyer,
        'sid': sid,
        'other_sid': other_sid,
        'tmp': tmp_path,
        'model_file': model_file,
    }


def login_as(client, uid, lang='vi'):
    with client.session_transaction() as sess:
        sess['uid'] = uid
        sess['language'] = lang
        sess['csrf'] = 'fix-csrf'


def test_ml_detects_out_of_distribution_anomalies_and_keeps_normal_purchases(tmp_path, monkeypatch):
    model_file = tmp_path / 'demo.joblib'
    monkeypatch.setattr(ml_engine, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'ROOT', tmp_path)
    demo_data.prepare_demo_model()

    normal_cases = [
        dict(quantity=1, unit_price_avg=150000, amount=150000, transaction_hour=14, frequency=1, customer_avg_amount=150000),
        dict(quantity=3, unit_price_avg=210000, amount=630000, transaction_hour=19, frequency=2, customer_avg_amount=580000),
        dict(quantity=1, unit_price_avg=50000, amount=50000, transaction_hour=10, frequency=1, customer_avg_amount=50000),
    ]
    for tx in normal_cases:
        res = ml_engine.predict(tx)
        assert res['status'] == 'normal' and res['score'] > 0

    anomaly_cases = [
        dict(quantity=166666, unit_price_avg=0, amount=0, transaction_hour=19, frequency=1, customer_avg_amount=0),
        dict(quantity=25, unit_price_avg=150000, amount=3750000, transaction_hour=14, frequency=1, customer_avg_amount=3750000),
        dict(quantity=1, unit_price_avg=0, amount=0, transaction_hour=15, frequency=1, customer_avg_amount=0),
        dict(quantity=1, unit_price_avg=25000000, amount=25000000, transaction_hour=14, frequency=1, customer_avg_amount=25000000),
        dict(quantity=4, unit_price_avg=600000, amount=2400000, transaction_hour=14, frequency=1, customer_avg_amount=140000),
    ]
    for tx in anomaly_cases:
        res = ml_engine.predict(tx)
        assert res['status'] == 'anomaly' and res['score'] < 0


def test_legacy_model_without_tail_profile_still_flags_extreme_outliers(tmp_path, monkeypatch):
    model_file = tmp_path / 'legacy.joblib'
    monkeypatch.setattr(ml_engine, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'MODEL_PATH', model_file)
    monkeypatch.setattr(demo_data, 'ROOT', tmp_path)
    demo_data.prepare_demo_model()
    payload = joblib.load(model_file)
    payload.pop('tail_profile', None)
    joblib.dump(payload, model_file)

    res = ml_engine.predict(dict(quantity=166666, unit_price_avg=0, amount=0, transaction_hour=19, frequency=1, customer_avg_amount=0))
    assert res['status'] == 'anomaly' and res['score'] < 0


def test_medium_large_quantity_below_100_rule_creates_ml_alert_on_checkout(web_env):
    c, env = web_env
    with storage.session() as db:
        pid = db.execute(
            '''INSERT INTO products(store_id,category_id,sku,name,description,price,stock,created_at)
               VALUES(?,?,?,?,?,?,?,?)''',
            (env['sid'], 1, 'SP-0001', 'Chuột gaming', 'Chuột quang', 180000, 500, time.time_ns()),
        ).lastrowid
    login_as(c, env['buyer'])
    assert c.post(f'/cart/add/{pid}', data={'csrf': 'fix-csrf', 'quantity': '30'}).status_code == 302
    assert c.post('/checkout', data={'csrf': 'fix-csrf', 'address': '123 Đường Láng, Hà Nội', 'payment': 'cod', 'checkout_key': '1' * 32}).status_code == 302
    with storage.session() as db:
        tx = db.execute('SELECT status, anomaly_score, reason FROM transactions').fetchone()
        assert tx['status'] == 'anomaly'
        assert tx['anomaly_score'] < 0
        assert 'iforest' in tx['reason']
        assert db.execute('SELECT COUNT(*) FROM alerts').fetchone()[0] == 1


def test_register_hides_store_name_for_customer_and_validates_clearly(web_env):
    c, _ = web_env
    css = (storage.ROOT / 'static' / 'style.css').read_text(encoding='utf-8')
    assert '[hidden]{display:none!important}' in css

    reg_html = c.get('/register').get_data(as_text=True)
    assert 'id="seller-field" hidden style="display:none"' in reg_html
    assert 'id="store_name_input"' in reg_html and 'disabled' in reg_html

    with c.session_transaction() as sess:
        sess['csrf'] = 'fix-csrf'
        sess['language'] = 'vi'
    r = c.post('/register', data={
        'csrf': 'fix-csrf', 'name': 'Khách Mới', 'email': 'newcustomer@fix.test',
        'password': 'StrongPassword123', 'role': 'customer', 'store_name': 'Ignored Store'
    })
    assert r.status_code == 302 and r.headers['Location'].endswith('/shop')
    with storage.session() as db:
        uid = db.execute("SELECT id FROM users WHERE email='newcustomer@fix.test'").fetchone()[0]
        assert db.execute('SELECT COUNT(*) FROM stores WHERE owner_id=?', (uid,)).fetchone()[0] == 0

    c.post('/logout', data={'csrf': 'fix-csrf'})
    with c.session_transaction() as sess:
        sess['csrf'] = 'fix-csrf'
        sess['language'] = 'vi'
    bad_seller = c.post('/register', data={
        'csrf': 'fix-csrf', 'name': 'Chủ Shop', 'email': 'newseller@fix.test',
        'password': 'StrongPassword123', 'role': 'seller', 'store_name': ''
    }, follow_redirects=True).get_data(as_text=True)
    assert 'Vui lòng nhập tên cửa hàng khi đăng ký vai trò Người bán' in bad_seller


def test_seller_product_auto_sku_label_leading_zero_upload_errors_and_hide_toggle(web_env):
    c, env = web_env
    login_as(c, env['seller'])

    form_page = c.get('/seller/products').get_data(as_text=True)
    assert 'Tên sản phẩm' in form_page
    assert 'Họ và tên' not in form_page
    assert 'Tự động tạo bởi hệ thống' in form_page
    assert '>Xóa<' not in form_page

    # Invalid inputs report exact field errors instead of generic "Dữ liệu không hợp lệ"
    err_page = c.post('/seller/products/save', data={
        'csrf': 'fix-csrf', 'name': '', 'category_id': '1', 'price': '-5',
        'stock': '999999999', 'image_url': 'http://insecure.invalid/img.png', 'description': 'Nháp'
    }, follow_redirects=True).get_data(as_text=True)
    assert 'Tên sản phẩm không hợp lệ' in err_page
    assert 'Giá bán không hợp lệ' in err_page
    assert 'Tồn kho không hợp lệ' in err_page
    assert 'Đường dẫn ảnh không hợp lệ' in err_page
    assert 'Dữ liệu không hợp lệ' not in err_page

    # Fake non-image file upload is rejected with specific error
    bad_file = c.post('/seller/products/save', data={
        'csrf': 'fix-csrf', 'name': 'Tai nghe', 'category_id': '1',
        'price': '0100000', 'stock': '1000',
        'image_file': (io.BytesIO(b'not-an-image'), 'evil.png'),
    }, content_type='multipart/form-data', follow_redirects=True).get_data(as_text=True)
    assert 'Tệp ảnh tải lên không hợp lệ' in bad_file

    # Valid PNG upload from device + leading-zero price "0100000" -> 100000 + auto-generated SKU
    png_bytes = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
        b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0'
        b'\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    ok_res = c.post('/seller/products/save', data={
        'csrf': 'fix-csrf', 'name': 'Tai nghe Studio', 'category_id': '1',
        'price': '0100000', 'stock': '00500', 'description': 'Âm thanh chuẩn',
        'image_file': (io.BytesIO(png_bytes), 'photo.png'),
    }, content_type='multipart/form-data', follow_redirects=False)
    assert ok_res.status_code == 302

    with storage.session() as db:
        prod = db.execute('SELECT * FROM products WHERE store_id=?', (env['sid'],)).fetchone()
        assert prod is not None
        assert prod['sku'].startswith('SP-')
        assert prod['price'] == 100000
        assert prod['stock'] == 500
        assert prod['image_url'].startswith('/static/img/uploads/prod_')
        assert (env['tmp'] / prod['image_url'].lstrip('/')).is_file()
        pid = prod['id']

    # Seller table shows "Ẩn" and toggling hides/shows product instead of deleting
    list_html = c.get('/seller/products').get_data(as_text=True)
    assert '>Ẩn<' in list_html and 'Đang hiển thị' in list_html
    assert c.post(f'/seller/products/{pid}/toggle', data={'csrf': 'fix-csrf'}).status_code == 302
    with storage.session() as db:
        assert db.execute('SELECT hidden, deleted FROM products WHERE id=?', (pid,)).fetchone()[:2] == (1, 0)
    hidden_html = c.get('/seller/products').get_data(as_text=True)
    assert '>Hiện<' in hidden_html and 'Đang ẩn' in hidden_html

    # Other seller cannot toggle this store's product
    login_as(c, env['other'])
    assert c.post(f'/seller/products/{pid}/toggle', data={'csrf': 'fix-csrf'}).status_code == 404


def test_product_and_order_detail_display_all_ten_required_fields_and_dashboards_navigate(web_env):
    c, env = web_env
    with storage.session() as db:
        pid = db.execute(
            '''INSERT INTO products(store_id,category_id,sku,name,description,price,stock,image_url,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)''',
            (env['sid'], 1, 'SP-9001', 'Bàn phím cơ Pro', 'Switch gõ êm', 500000, 100, '/static/img/SG-102.png', time.time_ns()),
        ).lastrowid

    required_labels = (
        'Mã sản phẩm', 'Tên sản phẩm', 'Danh mục', 'Mô tả sản phẩm', 'Hình ảnh sản phẩm',
        'Giá bán hiện tại', 'Giá tại thời điểm đặt hàng', 'Số lượng khách đã đặt',
        'Thành tiền', 'Tồn kho hiện tại',
    )

    prod_html = c.get(f'/product/{pid}').get_data(as_text=True)
    for label in required_labels:
        assert label in prod_html
    assert 'SP-9001' in prod_html and 'Switch gõ êm' in prod_html

    # Customer places an order at 500,000 VND x 2 = 1,000,000 VND, then seller changes current price to 650,000 VND
    login_as(c, env['buyer'])
    assert c.post(f'/cart/add/{pid}', data={'csrf': 'fix-csrf', 'quantity': '2'}).status_code == 302
    assert c.post('/checkout', data={'csrf': 'fix-csrf', 'address': '99 Nguyễn Trãi, Hà Nội', 'payment': 'cod', 'checkout_key': '2' * 32}).status_code == 302
    with storage.session() as db:
        oid = db.execute('SELECT id FROM orders').fetchone()[0]
        db.execute('UPDATE products SET price=650000 WHERE id=?', (pid,))

    order_html = c.get(f'/orders/{oid}').get_data(as_text=True)
    for label in required_labels:
        assert label in order_html
    assert '650.000 ₫' in order_html  # Giá bán hiện tại
    assert '500.000 ₫' in order_html  # Giá tại thời điểm đặt hàng
    assert '1.000.000 ₫' in order_html  # Thành tiền
    assert '98' in order_html  # Tồn kho hiện tại

    # Linked product view with order_id also shows historical order price + current price
    linked_prod_html = c.get(f'/product/{pid}?order_id={oid}').get_data(as_text=True)
    assert '650.000 ₫' in linked_prod_html and '500.000 ₫' in linked_prod_html and '1.000.000 ₫' in linked_prod_html

    # Verify Seller and Admin dashboard cards all have interactive navigation links that resolve to 200
    import re
    login_as(c, env['seller'])
    seller_dash = c.get('/seller').get_data(as_text=True)
    seller_links = re.findall(r'<a class="stat-card stat-link" href="([^"]+)"', seller_dash)
    assert len(seller_links) >= 6
    for href in seller_links:
        assert c.get(href.split('#', 1)[0]).status_code == 200

    login_as(c, env['admin'])
    admin_dash = c.get('/admin').get_data(as_text=True)
    admin_links = re.findall(r'<a class="stat-card stat-link" href="([^"]+)"', admin_dash)
    assert len(admin_links) >= 7
    for href in admin_links:
        assert c.get(href.split('#', 1)[0]).status_code == 200
