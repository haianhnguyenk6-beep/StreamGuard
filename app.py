"""StreamGuard – independent Flask implementation of the supplied SRS.

Three separately authorized roles. Seller-only resolution of anomaly alerts.
No anomalous order is auto-cancelled, and anomaly scores are NOT fraud probabilities.
"""
from __future__ import annotations

from python_compat import require_supported_python
require_supported_python(scientific=False)
import functools
import ipaddress
import json
import os
import re
import secrets
import sys
import socket
import time
import uuid
from collections import defaultdict,deque
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, flash, g, redirect, render_template, request, session as browser_session, url_for, jsonify
from security import check_password_hash, generate_password_hash
from instance_identity import get_instance_id

from analysis_service import process_transaction, pending_inline_ids, THRESHOLD, WINDOW, HIGH_QUANTITY_THRESHOLD
from purchase_monitor import record_overstock_request, list_overstock_requests, resolve_overstock_request
from order_service import change_status, OrderNotFound, InvalidOrderTransition, TRANSITIONS
from transaction_service import list_transactions
from storage import ROOT, connect, init_db, seed_demo, create_first_admin, has_admin, AdminAlreadyExists, session as db_session
from translations import get as tr

def _pid_alive(pid):
    if not isinstance(pid,int) or pid<=0:return False
    if os.name=='nt':
        try:
            import ctypes
            k32=ctypes.windll.kernel32
            h=k32.OpenProcess(0x1000,False,pid)
            if not h:return False
            try:
                code=ctypes.c_ulong()
                return bool(k32.GetExitCodeProcess(h,ctypes.byref(code))) and code.value==259
            finally:k32.CloseHandle(h)
        except OSError:return False
    try:
        os.kill(pid,0);return True
    except OSError:return False


def stream_mode():
    configured=os.environ.get('STREAM_MODE','auto')
    if configured!='auto':return configured
    marker=ROOT/'reports'/'desktop'/'kafka_workers_ready.json'
    if not marker.is_file():return 'inline'
    try:
        info=json.loads(marker.read_text(encoding='utf-8'))
        if not isinstance(info,dict):return 'inline'
        for key in ('producer_pid','consumer_pid'):
            if not _pid_alive(info.get(key)):
                return 'inline'
    except (ValueError,OSError):return 'inline'
    try:


        with socket.create_connection(('127.0.0.1',29092),timeout=0.15):
            return 'kafka'
    except OSError:return 'inline'


APP_SECRET=ROOT/'data'/'session.secret'
STATUS=('pending','confirmed','shipping','completed','cancelled')
_LOGIN_TRIES=defaultdict(deque)
_LOGIN_LOCK=threading.Lock()


def _secret():
    existing=os.environ.get('STREAMGUARD_SECRET_KEY')
    if existing:
        if len(existing)<32:raise RuntimeError('STREAMGUARD_SECRET_KEY must have 32+ characters')
        return existing
    APP_SECRET.parent.mkdir(parents=True,exist_ok=True)
    try:
        fd=os.open(str(APP_SECRET),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd,'w',encoding='ascii') as f:f.write(secrets.token_urlsafe(48))


    for _ in range(20):
        value=APP_SECRET.read_text(encoding='ascii').strip()
        if len(value)>=32:return value
        time.sleep(.025)
    raise RuntimeError('Session secret is empty or invalid; restore a valid data/session.secret')


def money(n):return f'{int(n):,}'.replace(',','.')+' ₫'
def dt(ns):return datetime.fromtimestamp(ns/1_000_000_000,timezone.utc).astimezone().strftime('%d/%m/%Y %H:%M:%S') if ns else '—'

def required(name,max_len=250):
    text=request.form.get(name,'').strip()
    if not text or len(text)>max_len:raise ValueError('bad_input')
    return text

def integer(name,minval=0,maxval=10**10):
    value=request.form.get(name,'').strip()
    if not value.isdecimal() or not minval<=int(value)<=maxval:raise ValueError('bad_input')
    return int(value)

def safe_image(raw):
    val=(raw or '').strip()[:400]
    if not val:return ''
    if val.startswith('/static/img/') and '..' not in val:return val
    url=urlparse(val)
    if url.scheme=='https' and url.hostname:return val
    raise ValueError('err_image_url')


def _save_uploaded_image(file_storage, base_root=None):
    if file_storage is None or not (file_storage.filename or '').strip():
        return None
    limit=5*1024*1024
    data=file_storage.read(limit+1)
    if not data:
        raise ValueError('err_image_file')
    if len(data)>limit:
        raise ValueError('err_file_too_large')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):ext='png'
    elif data.startswith(b'\xff\xd8\xff'):ext='jpg'
    elif data.startswith((b'GIF87a',b'GIF89a')):ext='gif'
    elif len(data)>=12 and data[:4]==b'RIFF' and data[8:12]==b'WEBP':ext='webp'
    else:raise ValueError('err_image_file')
    upload_dir=Path(base_root or ROOT)/'static'/'img'/'uploads'
    upload_dir.mkdir(parents=True,exist_ok=True)
    fname=f'prod_{uuid.uuid4().hex[:16]}.{ext}'
    dest=upload_dir/fname
    tmp=dest.with_name(dest.name+'.partial')
    try:
        tmp.write_bytes(data)
        os.replace(tmp,dest)
    finally:
        if tmp.exists():tmp.unlink()
    return f'/static/img/uploads/{fname}'


def _generate_store_sku(db, store_id):
    seq=db.execute('SELECT COUNT(*) FROM products WHERE store_id=?',(store_id,)).fetchone()[0]+1
    while True:
        candidate=f'SP-{store_id:02d}{seq:04d}' if store_id>1 else f'SP-{seq:04d}'
        if not db.execute('SELECT 1 FROM products WHERE store_id=? AND sku=?',(store_id,candidate)).fetchone():
            return candidate
        seq+=1


def _order_items_detail(db, oid):
    return db.execute('''SELECT oi.*,p.sku,p.description,p.price current_price,p.stock current_stock,
                                p.image_url,p.deleted,c.name category_name
                         FROM order_items oi
                         JOIN products p ON p.id=oi.product_id
                         JOIN categories c ON c.id=p.category_id
                         WHERE oi.order_id=?''',(oid,)).fetchall()


def create_app(config=None):
    app=Flask(__name__,template_folder='templates',static_folder='static')
    app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=os.getenv('STREAMGUARD_HTTPS','0')=='1',
                      MAX_CONTENT_LENGTH=5*1024*1024)
    if config:app.config.update(config)
    app.secret_key=app.config.get('SECRET_KEY') or (secrets.token_urlsafe(48) if app.config.get('TESTING') else _secret())
    init_db()

    @app.before_request
    def load_identity():
        lang=browser_session.get('language','vi')
        g.language=lang if lang in ('vi','en') else 'vi'
        g.user=None;g.store=None;g.csrf_failed=False

        if any(isinstance(v,int) and not 0<=v<=2**63-1 for v in (request.view_args or {}).values()):
            abort(404)
        uid=browser_session.get('uid')
        if isinstance(uid,int):
            with db_session() as db:
                g.user=db.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
                if not g.user or not g.user['active']:
                    browser_session.pop('uid',None)
                    g.user=None
                elif g.user['role']=='seller':
                    g.store=db.execute('SELECT * FROM stores WHERE owner_id=?',(uid,)).fetchone()
        if request.method=='POST':
            posted=request.form.get('csrf','')
            token=browser_session.get('csrf','')
            if not token or not posted or not secrets.compare_digest(token.encode('utf-8'),posted.encode('utf-8')):
                g.csrf_failed=True
                abort(403)

    def translated_reason(tx):
        flags=(tx['reason'] or '').split('; ')
        phrases=[]
        for flag in flags:
            if flag=='velocity':phrases.append(tr(g.language,'velocity_explanation').format(count=tx['frequency'],seconds=WINDOW))
            elif flag=='iforest':phrases.append(tr(g.language,'iforest_explanation'))
            elif flag=='high_quantity_rule':phrases.append(tr(g.language,'large_quantity_reason').format(threshold=HIGH_QUANTITY_THRESHOLD))
            elif flag=='untrained':phrases.append(tr(g.language,'untrained_explanation'))
            elif flag:phrases.append(flag)
        return '; '.join(phrases)

    def localized_category(category):
        codes={'Điện tử':'electronics','Đồ gia dụng':'household','Phụ kiện':'accessories'}
        return tr(g.language,codes.get(category,category))

    @app.context_processor
    def helpers():
        if 'csrf' not in browser_session:browser_session['csrf']=secrets.token_urlsafe(32)
        return {'t':lambda key:tr(g.language,key),'user':g.user,'store':g.store,
                'language':g.language,'csrf':browser_session['csrf'], 'money':money,'dt':dt,
                'threshold':THRESHOLD,'window_seconds':WINDOW,'quantity_threshold':HIGH_QUANTITY_THRESHOLD,
                'stream_mode':stream_mode(),
                'status_label':lambda x:tr(g.language,x if x!='new' else 'new'),
                'format_reason':translated_reason,'category_label':localized_category}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault('X-Content-Type-Options','nosniff')
        response.headers.setdefault('X-Frame-Options','DENY')
        response.headers.setdefault('Referrer-Policy','strict-origin-when-cross-origin')
        return response

    @app.errorhandler(403)
    def forbidden(e):return render_template('error.html',code=403,message='csrf_error' if getattr(g,'csrf_failed',False) else 'not_allowed'),403
    @app.errorhandler(404)
    def missing(e):return render_template('error.html',code=404,message='not_found'),404
    @app.errorhandler(400)
    def invalid(e):return render_template('error.html',code=400,message='bad_input'),400
    @app.errorhandler(413)
    def too_large(e):
        dest=safe_return_target(request.referrer)
        if dest:
            flash(tr(g.language,'err_file_too_large'),'error')
            return redirect(dest)
        return render_template('error.html',code=413,message='err_file_too_large'),413

    def require_role(role):
        def outer(fn):
            @functools.wraps(fn)
            def inner(*args,**kw):
                if g.user is None:return redirect(url_for('admin_login' if role=='admin' else 'login'))
                if g.user['role']!=role:abort(403)
                if role=='seller' and (g.store is None or not g.store['active']):abort(403)
                return fn(*args,**kw)
            return inner
        return outer

    def safe_return_target(value):


        if not value or any(c in value for c in ('\\','\r','\n','\t')):return None
        try:parsed=urlparse(value)
        except ValueError:return None
        if parsed.scheme not in ('','http','https'):return None
        if parsed.netloc and parsed.netloc.lower()!=request.host.lower():return None
        if not parsed.netloc and (not value.startswith('/') or value.startswith('//')):return None
        return value

    def fail(message,where=None):
        flash(tr(g.language,message),'error')
        return redirect(safe_return_target(where) or safe_return_target(request.referrer) or url_for('shop'))
    def ok(message,where):
        flash(tr(g.language,message),'success');return redirect(where)

    def _is_local_docker_bridge():
        if os.environ.get('STREAMGUARD_DOCKER_LOCAL')!='1':return False
        host=request.host.split(':',1)[0].lower()
        if host not in ('127.0.0.1','localhost'):return False
        try:return ipaddress.ip_address(request.remote_addr or '').is_private
        except ValueError:return False

    @app.route('/setup',methods=['GET','POST'])
    def setup_first_admin():

        if request.remote_addr not in ('127.0.0.1','::1') and not _is_local_docker_bridge():
            abort(403)
        with db_session() as db:
            exists=has_admin(db)
        if exists:
            return redirect(url_for('login'))
        if request.method=='POST':
            try:
                name=required('name',100)
                email=required('email',254).lower()
                password=required('password',256)
                if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):
                    raise ValueError('bad_input')
                if len(password)<10:raise ValueError('password_short')
                seed=request.form.get('seed_demo')=='1'
                demo_password=request.form.get('demo_seller_password','')


                if seed and len(demo_password)<10:
                    raise ValueError('demo_seller_password_short')
                create_first_admin(email,password,name)
                if seed:
                    try:
                        seeded=seed_demo(password=demo_password)
                    except Exception:
                        app.logger.exception('Demo store initialization failed')
                        seeded=False
                    if not seeded:
                        flash(tr(g.language,'setup_demo_failed'),'error')
                flash(tr(g.language,'setup_success'),'success')
                return redirect(url_for('login'))
            except AdminAlreadyExists:

                return redirect(url_for('login'))
            except Exception as exc:

                if str(exc)=='password_short':
                    flash(tr(g.language,'password_short'),'error')
                elif str(exc)=='demo_seller_password_short':
                    flash(tr(g.language,'setup_demo_password_short'),'error')
                else:
                    flash(tr(g.language,'setup_error'),'error')
                return redirect(url_for('setup_first_admin'))
        return render_template('setup_admin.html')

    @app.get('/')
    def index():return redirect(url_for('shop'))
    @app.get('/language/<lang>')
    def set_language(lang):
        if lang not in ('vi','en'):abort(404)
        browser_session['language']=lang
        if g.user:
            with db_session() as db:db.execute('UPDATE users SET language=? WHERE id=?',(lang,g.user['id']))
        dest=safe_return_target(request.referrer) or url_for('shop')
        return redirect(dest)

    @app.route('/register',methods=['GET','POST'])
    def register():
        if request.method=='GET':
            return render_template('auth.html',signup=True,form_draft=browser_session.pop('register_form_draft',None))
        raw_name=request.form.get('name','').strip()
        raw_email=request.form.get('email','').strip().lower()
        raw_role=request.form.get('role','customer')
        raw_store=request.form.get('store_name','').strip()
        password=request.form.get('password','')
        draft={'name':raw_name[:100],'email':raw_email[:254],
               'role':raw_role if raw_role in ('customer','seller') else 'customer',
               'store_name':raw_store[:120] if raw_role=='seller' else ''}
        errors=[]
        if not raw_name or len(raw_name)>100:
            errors.append(tr(g.language,'err_register_name'))
        if not raw_email or len(raw_email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',raw_email):
            errors.append(tr(g.language,'err_register_email'))
        if not password or len(password)<10 or len(password)>256:
            errors.append(tr(g.language,'password_short'))
        if raw_role not in ('customer','seller'):
            errors.append(tr(g.language,'bad_input'))
        elif raw_role=='seller' and (not raw_store or len(raw_store)>120):
            errors.append(tr(g.language,'err_store_name_required'))
        if errors:
            browser_session['register_form_draft']=draft
            flash(' '.join(errors),'error')
            return redirect(url_for('register'))
        try:
            from storage import create_user
            shopname=raw_store if raw_role=='seller' else None
            uid=create_user(raw_email,password,raw_name,raw_role,shopname)
        except ValueError as e:
            browser_session['register_form_draft']=draft
            return fail('password_short' if 'Password requires' in str(e) else 'bad_input',url_for('register'))
        except __import__('sqlite3').IntegrityError:
            browser_session['register_form_draft']=draft
            return fail('already_exists',url_for('register'))
        browser_session.clear();browser_session['uid']=uid
        browser_session['language']=g.language
        return redirect(url_for('seller_dashboard') if raw_role=='seller' else url_for('shop'))

    @app.route('/admin/login',methods=['GET','POST'],endpoint='admin_login')
    @app.route('/login',methods=['GET','POST'])
    def login():
        admin_only=request.endpoint=='admin_login'
        login_url=url_for('admin_login' if admin_only else 'login')
        if request.method=='GET':return render_template('auth.html',signup=False,admin_only=admin_only)
        email=request.form.get('email','').strip().lower()[:254]
        passwd=request.form.get('password','')
        key=(request.remote_addr or 'unknown',email)
        with _LOGIN_LOCK:
            attempts=_LOGIN_TRIES[key]
            now=time.monotonic()
            while attempts and now-attempts[0]>300:attempts.popleft()
            blocked=len(attempts)>=5
        if blocked:return render_template('error.html',code=429,message='too_many_attempts'),429
        with db_session() as db:u=db.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
        if not u or not check_password_hash(u['password_hash'],passwd) or (admin_only and u['role']!='admin'):
            with _LOGIN_LOCK:_LOGIN_TRIES[key].append(time.monotonic())
            return fail('invalid_credentials',login_url)
        with _LOGIN_LOCK:_LOGIN_TRIES.pop(key,None)
        if not u['active']:return fail('inactive_account',login_url)
        browser_session.clear();browser_session['uid']=u['id'];browser_session['language']=u['language']
        return redirect(url_for('seller_dashboard') if u['role']=='seller' else url_for('admin_dashboard') if u['role']=='admin' else url_for('shop'))

    @app.post('/logout')
    def logout():browser_session.clear();return redirect(url_for('shop'))

    @app.get('/shop')
    def shop():
        q=request.args.get('q','').strip()[:80]
        cat=request.args.get('category','')
        with db_session() as db:
            categories=db.execute('SELECT * FROM categories ORDER BY id').fetchall()
            products=db.execute('''SELECT p.*,c.name AS category_name,s.name AS seller_name FROM products p
                  JOIN categories c ON c.id=p.category_id
                  JOIN stores s ON s.id=p.store_id
                  JOIN users u ON u.id=s.owner_id
                  WHERE s.active=1 AND u.active=1 AND p.deleted=0 AND p.hidden=0
                    AND (p.name LIKE ? OR p.description LIKE ? OR p.sku LIKE ?)
                    AND (?='' OR CAST(p.category_id AS TEXT)=?) ORDER BY p.id DESC LIMIT 100''',
                    ('%'+q+'%','%'+q+'%','%'+q+'%',cat,cat)).fetchall()
        return render_template('shop.html',products=products,categories=categories,q=q,category=cat)

    @app.get('/product/<int:pid>')
    def product(pid):
        order_id=request.args.get('order_id','').strip()[:64]
        order_info=None
        with db_session() as db:
            item=db.execute('''SELECT p.*,c.name category_name,s.name seller_name,s.active store_active,u.active owner_active
                FROM products p JOIN categories c ON p.category_id=c.id
                JOIN stores s ON p.store_id=s.id
                JOIN users u ON s.owner_id=u.id WHERE p.id=? AND p.deleted=0''',(pid,)).fetchone()
            if not item:abort(404)
            publicly_active=bool(not item['hidden'] and item['store_active'] and item['owner_active'])
            privileged=bool(g.user and (g.user['role']=='admin' or (g.user['role']=='seller' and g.store and g.store['id']==item['store_id'])))
            if not publicly_active and not privileged:abort(404)
            if g.user:
                if order_id:
                    if g.user['role']=='customer':
                        order_info=db.execute('''SELECT oi.price unit_price,oi.quantity quantity,(oi.price*oi.quantity) subtotal,o.id order_id
                            FROM order_items oi JOIN orders o ON o.id=oi.order_id
                            WHERE oi.product_id=? AND o.id=? AND o.customer_id=?''',(pid,order_id,g.user['id'])).fetchone()
                    elif privileged:
                        order_info=db.execute('''SELECT oi.price unit_price,oi.quantity quantity,(oi.price*oi.quantity) subtotal,o.id order_id
                            FROM order_items oi JOIN orders o ON o.id=oi.order_id
                            WHERE oi.product_id=? AND o.id=? AND (? OR o.store_id=?)''',
                            (pid,order_id,1 if g.user['role']=='admin' else 0,item['store_id'])).fetchone()
                elif g.user['role']=='customer':
                    order_info=db.execute('''SELECT oi.price unit_price,oi.quantity quantity,(oi.price*oi.quantity) subtotal,o.id order_id
                        FROM order_items oi JOIN orders o ON o.id=oi.order_id
                        WHERE oi.product_id=? AND o.customer_id=? ORDER BY o.created_at_ns DESC LIMIT 1''',(pid,g.user['id'])).fetchone()
                elif privileged:
                    order_info=db.execute('''SELECT oi.price unit_price,
                        (SELECT COALESCE(SUM(oi2.quantity),0) FROM order_items oi2 WHERE oi2.product_id=?) quantity,
                        (SELECT COALESCE(SUM(oi3.price*oi3.quantity),0) FROM order_items oi3 WHERE oi3.product_id=?) subtotal,
                        o.id order_id
                        FROM order_items oi JOIN orders o ON o.id=oi.order_id
                        WHERE oi.product_id=? ORDER BY o.created_at_ns DESC LIMIT 1''',(pid,pid,pid)).fetchone()
        can_purchase=bool(publicly_active and item['stock']>0)
        return render_template('product.html',item=item,can_purchase=can_purchase,order_info=order_info)

    @app.post('/cart/add/<int:pid>')
    @require_role('customer')
    def cart_add(pid):
        try:quantity=integer('quantity',1,10**6)
        except ValueError:return fail('bad_input')
        with db_session() as db:
            db.execute('BEGIN IMMEDIATE')
            product=db.execute('''SELECT p.id,p.stock,p.store_id FROM products p JOIN stores s ON p.store_id=s.id
                JOIN users u ON s.owner_id=u.id WHERE p.id=? AND p.hidden=0 AND p.deleted=0 AND s.active=1 AND u.active=1''',(pid,)).fetchone()
            if not product:abort(404)
            old=db.execute('SELECT quantity FROM cart WHERE user_id=? AND product_id=?',(g.user['id'],pid)).fetchone()
            total=quantity+(old['quantity'] if old else 0)
            if total>product['stock']:
                record_overstock_request(db,g.user['id'],product,total,'cart_add')
                return fail('quantity_request_logged')
            db.execute('INSERT INTO cart(user_id,product_id,quantity) VALUES(?,?,?) ON CONFLICT(user_id,product_id) DO UPDATE SET quantity=excluded.quantity',(g.user['id'],pid,total))
        return ok('cart_added',url_for('cart'))

    @app.route('/cart',methods=['GET'])
    @require_role('customer')
    def cart():
        with db_session() as db:
            items=db.execute('''SELECT c.*,p.name,p.price,p.stock,p.image_url,s.name seller_name,p.hidden,p.deleted,s.active store_active,u.active owner_active
                    FROM cart c JOIN products p ON p.id=c.product_id JOIN stores s ON s.id=p.store_id JOIN users u ON u.id=s.owner_id WHERE c.user_id=?''',(g.user['id'],)).fetchall()
        return render_template('cart.html',items=items,checkout_key=uuid.uuid4().hex,total=sum(i['quantity']*i['price'] for i in items))

    @app.post('/cart/update/<int:pid>')
    @require_role('customer')
    def cart_update(pid):
        try:q=integer('quantity',0,10**6)
        except ValueError:return fail('bad_input')
        with db_session() as db:
            if not q:
                db.execute('DELETE FROM cart WHERE user_id=? AND product_id=?',(g.user['id'],pid))
                return redirect(url_for('cart'))
            row=db.execute('''SELECT p.id,p.store_id,p.stock,p.hidden,p.deleted,s.active store_active,u.active owner_active
                FROM products p JOIN stores s ON s.id=p.store_id JOIN users u ON u.id=s.owner_id WHERE p.id=?''',(pid,)).fetchone()
            if row is None or row['hidden'] or row['deleted'] or not row['store_active'] or not row['owner_active']:
                return fail('product_unavailable')
            if q>row['stock']:
                record_overstock_request(db,g.user['id'],row,q,'cart_update')
                return fail('quantity_request_logged')
            db.execute('UPDATE cart SET quantity=? WHERE user_id=? AND product_id=?',(q,g.user['id'],pid))
        return redirect(url_for('cart'))

    @app.post('/checkout')
    @require_role('customer')
    def checkout():
        try:
            address=required('address',300)
            if len(address)<5:raise ValueError('bad_input')
            payment=request.form.get('payment','')
            if payment not in ('cod','bank_demo'):raise ValueError('bad_input')
            checkout_key=required('checkout_key',64)
            if not re.fullmatch('[0-9a-f]{32}',checkout_key):raise ValueError('bad_input')
        except ValueError:return fail('bad_input')
        done=[]
        try:
            with db_session() as db:
                db.execute('BEGIN IMMEDIATE')
                existing=db.execute('SELECT id FROM orders WHERE checkout_id=? AND customer_id=?',(checkout_key,g.user['id'])).fetchall()
                if existing:return redirect(url_for('my_orders'))
                cartrows=db.execute('''SELECT c.quantity,p.*,s.active store_active,u.active owner_active
                    FROM cart c JOIN products p ON c.product_id=p.id JOIN stores s ON p.store_id=s.id
                    JOIN users u ON s.owner_id=u.id WHERE c.user_id=?''',(g.user['id'],)).fetchall()
                if not cartrows:raise ValueError('bad_input')
                if any(r['hidden'] or r['deleted'] or not r['store_active'] or not r['owner_active'] for r in cartrows):
                    raise ValueError('product_unavailable')
                shortage=[r for r in cartrows if r['stock']<r['quantity']]
                if shortage:


                    for item in shortage:
                        record_overstock_request(db,g.user['id'],item,item['quantity'],
                                                 'checkout',checkout_key=checkout_key)
                    return fail('quantity_request_logged')
                grouped=defaultdict(list)
                for r in cartrows:grouped[r['store_id']].append(r)
                now=time.time_ns();boundary=now-max(1,WINDOW)*1_000_000_000

                prior_count=db.execute('SELECT COUNT(*) FROM transactions WHERE customer_id=? AND occurred_ns>=? AND occurred_ns<=?',
                                       (g.user['id'],boundary,now)).fetchone()[0]
                prior_avg=db.execute('SELECT AVG(amount) FROM transactions WHERE customer_id=?',(g.user['id'],)).fetchone()[0]
                freq=prior_count+1
                tx_hour=(datetime.now(timezone.utc)+timedelta(hours=7)).hour
                for store_id,rows in grouped.items():
                    amount=sum(r['price']*r['quantity'] for r in rows)
                    quantity=sum(r['quantity'] for r in rows)
                    oid='SG-'+uuid.uuid4().hex[:16].upper();tid='TX-'+uuid.uuid4().hex[:16].upper()
                    db.execute('''INSERT INTO orders(id,checkout_id,customer_id,store_id,total,address,payment,created_at_ns)
                                  VALUES(?,?,?,?,?,?,?,?)''',(oid,checkout_key,g.user['id'],store_id,amount,address,payment,now))
                    for r in rows:
                        count=db.execute('UPDATE products SET stock=stock-? WHERE id=? AND stock>=?',
                                         (r['quantity'],r['id'],r['quantity']))
                        if count.rowcount!=1:raise ValueError('insufficient_stock')
                        db.execute('INSERT INTO order_items(order_id,product_id,product_name,price,quantity) VALUES(?,?,?,?,?)',
                                   (oid,r['id'],r['name'],r['price'],r['quantity']))
                    db.execute('''INSERT INTO transactions(id,order_id,customer_id,store_id,amount,quantity,unit_price_avg,
                         transaction_hour,frequency,customer_avg_amount,occurred_ns) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                         (tid,oid,g.user['id'],store_id,amount,quantity,amount/max(1,quantity),
                          tx_hour,freq,float(prior_avg) if prior_avg is not None else float(amount),now))
                    db.execute('INSERT INTO outbox(transaction_id) VALUES(?)',(tid,))
                    done.append(tid)
                db.execute('DELETE FROM cart WHERE user_id=?',(g.user['id'],))
        except ValueError as e:return fail(str(e) if str(e) in ('insufficient_stock','product_unavailable','bad_input') else 'bad_input')

        if stream_mode()!='kafka':
            with db_session() as db:
                orphaned=pending_inline_ids(db)
            pending_ids=list(dict.fromkeys([*done,*orphaned]))
            for tid in pending_ids:
                try:
                    process_transaction(tid)
                except Exception:



                    app.logger.exception('Inline transaction analysis failed for %s',tid)
            with db_session() as db:
                for tid in pending_ids:

                    db.execute("""UPDATE outbox SET published_ns=?,published_via='inline'
                        WHERE transaction_id=? AND published_ns IS NULL
                        AND EXISTS(SELECT 1 FROM transactions t
                                   WHERE t.id=outbox.transaction_id AND t.status!='pending')""",
                        (time.time_ns(),tid))
        return ok('order_created',url_for('my_orders'))

    @app.get('/orders')
    @require_role('customer')
    def my_orders():
        with db_session() as db:
            orders=db.execute('''SELECT o.*,s.name seller_name,t.status analysis_status FROM orders o
                       JOIN stores s ON s.id=o.store_id JOIN transactions t ON t.order_id=o.id
                       WHERE o.customer_id=? ORDER BY o.created_at_ns DESC LIMIT 200''',(g.user['id'],)).fetchall()
        return render_template('orders.html',orders=orders,scope='customer')

    @app.get('/orders/<oid>')
    @require_role('customer')
    def my_order_detail(oid):
        with db_session() as db:
            order=db.execute('SELECT * FROM orders WHERE id=? AND customer_id=?',(oid,g.user['id'])).fetchone()
            if not order:abort(404)
            items=_order_items_detail(db,oid)
        return render_template('order_detail.html',order=order,items=items,scope='customer')

    @app.route('/account',methods=['GET','POST'])
    @require_role('customer')
    def account():
        if request.method=='POST':
            try:name=required('name',100);address=request.form.get('address','').strip()[:300]
            except ValueError:return fail('bad_input')
            with db_session() as db:db.execute('UPDATE users SET name=?,address=? WHERE id=?',(name,address,g.user['id']))
            return ok('saved',url_for('account'))
        return render_template('profile.html')

    @app.post('/password')
    def change_password():
        if not g.user:return redirect(url_for('login'))
        old=request.form.get('old_password','');new=request.form.get('new_password','')
        if len(new)<10 or not check_password_hash(g.user['password_hash'],old):return fail('bad_input')
        with db_session() as db:db.execute('UPDATE users SET password_hash=? WHERE id=?',(generate_password_hash(new),g.user['id']))
        return ok('password_changed',url_for('account') if g.user['role']=='customer' else url_for('seller_settings') if g.user['role']=='seller' else url_for('admin_dashboard'))


    @app.get('/seller')
    @require_role('seller')
    def seller_dashboard():
        sid=g.store['id']
        with db_session() as db:
            stats={'products':db.execute('SELECT COUNT(*) FROM products WHERE store_id=? AND deleted=0',(sid,)).fetchone()[0],
                'orders':db.execute('SELECT COUNT(*) FROM orders WHERE store_id=?',(sid,)).fetchone()[0],
                'processing':db.execute("SELECT COUNT(*) FROM orders WHERE store_id=? AND status IN ('pending','confirmed','shipping')",(sid,)).fetchone()[0],
                'revenue':db.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE store_id=? AND status='completed'",(sid,)).fetchone()[0],
                'anomalies':db.execute("SELECT COUNT(*) FROM alerts WHERE store_id=?",(sid,)).fetchone()[0],
                'attempts':db.execute('SELECT COUNT(*) FROM purchase_attempts WHERE store_id=?',(sid,)).fetchone()[0],
                'new_attempts':db.execute("SELECT COUNT(*) FROM purchase_attempts WHERE store_id=? AND state='new'",(sid,)).fetchone()[0],
                'new_alerts':db.execute("SELECT COUNT(*) FROM alerts WHERE store_id=? AND state='new'",(sid,)).fetchone()[0]}
        return render_template('dashboard.html',role='seller',stats=stats)

    @app.get('/seller/products')
    @require_role('seller')
    def seller_products():
        with db_session() as db:
            products=db.execute('SELECT * FROM products WHERE store_id=? AND deleted=0 ORDER BY id DESC',(g.store['id'],)).fetchall()
            categories=db.execute('SELECT * FROM categories').fetchall()
        return render_template('seller_products.html',products=products,categories=categories,item=None,
                               form_draft=browser_session.pop('product_form_draft',None))

    @app.get('/seller/products/<int:pid>/edit')
    @require_role('seller')
    def edit_product(pid):
        with db_session() as db:
            item=db.execute('SELECT * FROM products WHERE store_id=? AND id=? AND deleted=0',(g.store['id'],pid)).fetchone()
            cats=db.execute('SELECT * FROM categories').fetchall()
        if not item:abort(404)
        return render_template('seller_products.html',products=[],categories=cats,item=item,
                               form_draft=browser_session.pop('product_form_draft',None))

    @app.post('/seller/products/save')
    @require_role('seller')
    def save_product():
        pid=request.form.get('id','').strip()
        return_url=url_for('edit_product',pid=int(pid)) if pid.isdecimal() and 0<=int(pid)<=2**63-1 else url_for('seller_products')
        raw_name=request.form.get('name','').strip()
        raw_sku=request.form.get('sku','').strip()
        raw_cat=request.form.get('category_id','').strip()
        raw_price=request.form.get('price','').strip()
        raw_stock=request.form.get('stock','').strip()
        raw_image_url=request.form.get('image_url','').strip()
        desc=request.form.get('description','').strip()[:600]
        clean_price=(raw_price.lstrip('0') or '0') if raw_price.isdecimal() else raw_price
        clean_stock=(raw_stock.lstrip('0') or '0') if raw_stock.isdecimal() else raw_stock
        draft={'name':raw_name[:150],'category_id':raw_cat,'price':clean_price,
               'stock':clean_stock,'image_url':raw_image_url[:400],'description':desc}
        errors=[]
        if not raw_name or len(raw_name)>150:
            errors.append(tr(g.language,'err_product_name'))
        if raw_sku and len(raw_sku)>40:
            errors.append(tr(g.language,'err_product_sku'))
        category=None
        if not raw_cat.isdecimal() or not 1<=int(raw_cat)<=999:
            errors.append(tr(g.language,'err_product_category'))
        else:
            category=int(raw_cat)
        price=None
        if not raw_price.isdecimal() or not 0<=int(raw_price)<=10**9:
            errors.append(tr(g.language,'err_product_price'))
        else:
            price=int(raw_price)
        stock=None
        if not raw_stock.isdecimal() or not 0<=int(raw_stock)<=10**7:
            errors.append(tr(g.language,'err_product_stock'))
        else:
            stock=int(raw_stock)
        uploaded_image=None
        image=''
        try:
            uploaded_image=_save_uploaded_image(request.files.get('image_file'),ROOT)
        except ValueError as exc:
            errors.append(tr(g.language,str(exc)))
        if uploaded_image is not None:
            image=uploaded_image
            draft['image_url']=image
        else:
            try:
                image=safe_image(raw_image_url)
            except ValueError as exc:
                errors.append(tr(g.language,str(exc)))
        if errors:
            browser_session['product_form_draft']=draft
            flash(' '.join(errors),'error')
            return redirect(return_url)
        try:
            with db_session() as db:
                db.execute('BEGIN IMMEDIATE')
                if not db.execute('SELECT 1 FROM categories WHERE id=?',(category,)).fetchone():
                    browser_session['product_form_draft']=draft
                    flash(tr(g.language,'err_product_category'),'error')
                    return redirect(return_url)
                if pid:
                    if not pid.isdecimal():abort(404)
                    existing=db.execute('SELECT sku FROM products WHERE id=? AND store_id=? AND deleted=0',(int(pid),g.store['id'])).fetchone()
                    if not existing:abort(404)
                    final_sku=raw_sku or existing['sku']
                    db.execute('''UPDATE products SET name=?,sku=?,description=?,price=?,stock=?,category_id=?,image_url=?
                                  WHERE id=? AND store_id=? AND deleted=0''',
                               (raw_name,final_sku,desc,price,stock,category,image,int(pid),g.store['id']))
                else:
                    final_sku=raw_sku or _generate_store_sku(db,g.store['id'])
                    db.execute('''INSERT INTO products(store_id,category_id,sku,name,description,price,stock,image_url,created_at)
                                  VALUES(?,?,?,?,?,?,?,?,?)''',
                               (g.store['id'],category,final_sku,raw_name,desc,price,stock,image,time.time_ns()))
        except __import__('sqlite3').IntegrityError:
            browser_session['product_form_draft']=draft
            flash(tr(g.language,'err_product_sku_duplicate'),'error')
            return redirect(return_url)
        return ok('saved',url_for('seller_products'))

    @app.post('/seller/products/<int:pid>/toggle')
    @require_role('seller')
    def seller_product_toggle(pid):
        with db_session() as db:
            result=db.execute('UPDATE products SET hidden=1-hidden WHERE id=? AND store_id=? AND deleted=0',(pid,g.store['id']))
            if not result.rowcount:abort(404)
        return ok('saved',url_for('seller_products'))

    @app.post('/seller/products/<int:pid>/delete')
    @require_role('seller')
    def seller_product_delete(pid):
        with db_session() as db:
            result=db.execute('UPDATE products SET deleted=1 WHERE id=? AND store_id=?',(pid,g.store['id']))
            if not result.rowcount:abort(404)
        return ok('saved',url_for('seller_products'))

    @app.get('/seller/orders')
    @require_role('seller')
    def seller_orders():
        q=request.args.get('q','').strip()[:80];status=request.args.get('status','')
        with db_session() as db:
            orders=db.execute('''SELECT o.*,u.name customer_name,t.status analysis_status FROM orders o
                JOIN users u ON u.id=o.customer_id JOIN transactions t ON t.order_id=o.id
                WHERE o.store_id=? AND (o.id LIKE ? OR u.name LIKE ?)
                  AND (?='' OR (?='processing' AND o.status IN ('pending','confirmed','shipping')) OR o.status=?)
                ORDER BY created_at_ns DESC LIMIT 300''',(g.store['id'],'%'+q+'%','%'+q+'%',status,status,status)).fetchall()
        return render_template('orders.html',orders=orders,scope='seller')

    @app.get('/seller/orders/<oid>')
    @require_role('seller')
    def seller_order_detail(oid):
        with db_session() as db:
            order=db.execute('SELECT * FROM orders WHERE id=? AND store_id=?',(oid,g.store['id'])).fetchone()
            if not order:abort(404)
            items=_order_items_detail(db,oid)
        next_statuses=[s for s in ('confirmed','shipping','completed','cancelled') if s in TRANSITIONS.get(order['status'],())]
        return render_template('order_detail.html',order=order,items=items,scope='seller',next_statuses=next_statuses)

    @app.post('/seller/orders/<oid>/status')
    @require_role('seller')
    def seller_change_status(oid):
        new=request.form.get('status')
        with db_session() as db:
            try:change_status(db,oid,g.store['id'],new)
            except OrderNotFound:abort(404)
            except InvalidOrderTransition:return fail('invalid_order_transition')
        return ok('saved',url_for('seller_order_detail',oid=oid))

    def transaction_query(db,scope,alerts_only=False,limit=500,offset=0):
        return list_transactions(db,scope,store_id=g.store['id'] if scope=='seller' else None,
            query=request.args.get('q','').strip(),status=request.args.get('status',''),
            filter_store=request.args.get('store',''),date_from=request.args.get('from',''),
            date_to=request.args.get('to',''),alerts_only=alerts_only,
            alert_state=request.args.get('alert_state',''),limit=limit,offset=offset)

    @app.get('/seller/transactions')
    @require_role('seller')
    def seller_transactions():
        with db_session() as db:rows=transaction_query(db,'seller')
        return render_template('transactions.html',rows=rows,scope='seller',alerts_only=False)

    @app.get('/seller/alerts')
    @require_role('seller')
    def seller_alerts():
        try:alert_page=min(100000,max(1,int(request.args.get('alert_page','1'))))
        except ValueError:alert_page=1
        try:attempt_page=min(100000,max(1,int(request.args.get('attempt_page','1'))))
        except ValueError:attempt_page=1
        with db_session() as db:
            rows=transaction_query(db,'seller',alerts_only=True,limit=101,
                                   offset=(alert_page-1)*100)
            attempts=list_overstock_requests(db,store_id=g.store['id'],
                                              state=request.args.get('attempt_state',''),
                                              limit=101,offset=(attempt_page-1)*100)
        return render_template('transactions.html',rows=rows[:100],scope='seller',alerts_only=True,
                               alert_page=alert_page,alerts_has_next=len(rows)>100,
                               attempts=attempts[:100],attempt_page=attempt_page,
                               attempts_has_next=len(attempts)>100)

    @app.post('/seller/purchase-attempts/<int:attempt_id>/resolve')
    @require_role('seller')
    def seller_resolve_purchase_attempt(attempt_id):
        notes=request.form.get('notes','').strip()[:300]
        with db_session() as db:
            if not resolve_overstock_request(db,attempt_id,g.user['id'],g.store['id'],notes):
                abort(404)
        return ok('saved',url_for('seller_alerts'))

    @app.get('/seller/transactions/<txid>')
    @require_role('seller')
    def seller_transaction_detail(txid):
        with db_session() as db:
            row=db.execute('''SELECT t.*,a.id alert_id,a.state alert_state,s.name seller_name,u.name customer_name
                FROM transactions t JOIN stores s ON t.store_id=s.id JOIN users u ON t.customer_id=u.id
                LEFT JOIN alerts a ON a.transaction_id=t.id WHERE t.id=? AND t.store_id=?''',
                (txid,g.store['id'])).fetchone()
            if not row:abort(404)
            history=db.execute('''SELECT h.*,u.name actor FROM alert_history h LEFT JOIN users u ON u.id=h.actor_id
                WHERE h.alert_id=? ORDER BY h.created_ns DESC''',(row['alert_id'] or -1,)).fetchall()
        return render_template('transaction_detail.html',tx=row,history=history,scope='seller')

    @app.get('/seller/alerts/<int:aid>')
    @require_role('seller')
    def seller_alert_detail(aid):
        with db_session() as db:
            row=db.execute('''SELECT t.*,a.id alert_id,a.state alert_state,
                   a.created_ns alert_created_ns,a.resolved_ns alert_resolved_ns,
                   s.name seller_name,u.name customer_name
                 FROM alerts a JOIN transactions t ON t.id=a.transaction_id
                 JOIN stores s ON s.id=a.store_id JOIN users u ON u.id=t.customer_id
                 WHERE a.id=? AND a.store_id=?''',(aid,g.store['id'])).fetchone()
            if not row:abort(404)
            history=db.execute('SELECT h.*,u.name actor FROM alert_history h LEFT JOIN users u ON u.id=h.actor_id WHERE h.alert_id=? ORDER BY h.created_ns DESC',(aid,)).fetchall()
        return render_template('transaction_detail.html',tx=row,history=history,scope='seller')

    @app.post('/seller/alerts/<int:aid>/resolve')
    @require_role('seller')
    def resolve_alert(aid):
        notes=request.form.get('notes','').strip()[:300]
        with db_session() as db:
            update=db.execute("UPDATE alerts SET state='resolved',resolved_by=?,resolved_ns=? WHERE id=? AND store_id=? AND state='new'",
                              (g.user['id'],time.time_ns(),aid,g.store['id']))
            if update.rowcount!=1:abort(404)
            db.execute('INSERT INTO alert_history(alert_id,actor_id,event,notes,created_ns) VALUES(?,?,?,?,?)',
                       (aid,g.user['id'],'resolved',notes,time.time_ns()))
        return ok('saved',url_for('seller_alert_detail',aid=aid))

    @app.get('/seller/revenue')
    @require_role('seller')
    def seller_revenue():
        with db_session() as db:
            daily=db.execute('''SELECT date(COALESCE(completed_at_ns,created_at_ns)/1000000000,'unixepoch','+7 hours') period,COUNT(*) order_count,SUM(total) amount
              FROM orders WHERE store_id=? AND status='completed' GROUP BY period ORDER BY period DESC LIMIT 30''',(g.store['id'],)).fetchall()
            monthly=db.execute('''SELECT strftime('%Y-%m',COALESCE(completed_at_ns,created_at_ns)/1000000000,'unixepoch','+7 hours') period,COUNT(*) order_count,SUM(total) amount
              FROM orders WHERE store_id=? AND status='completed' GROUP BY period ORDER BY period DESC LIMIT 12''',(g.store['id'],)).fetchall()
            total=db.execute("SELECT COALESCE(SUM(total),0),COUNT(*) FROM orders WHERE store_id=? AND status='completed'",(g.store['id'],)).fetchone()

            today=(datetime.now(timezone.utc)+timedelta(hours=7)).strftime('%Y-%m-%d')
            today_revenue=db.execute('''SELECT COALESCE(SUM(total),0) FROM orders
                WHERE store_id=? AND status='completed'
                AND date(COALESCE(completed_at_ns,created_at_ns)/1000000000,'unixepoch','+7 hours')=?''',
                (g.store['id'],today)).fetchone()[0]
        return render_template('revenue.html',daily=daily,monthly=monthly,total_revenue=total[0],
                               today_revenue=today_revenue,success_count=total[1])

    @app.route('/seller/settings',methods=['GET','POST'])
    @require_role('seller')
    def seller_settings():
        if request.method=='POST':
            try:
                name=required('name',140)
                desc=request.form.get('description','').strip()[:700]
                image=safe_image(request.form.get('image_url',''))
                address=request.form.get('address','').strip()[:250]
                phone=request.form.get('phone','').strip()[:30]
                email=request.form.get('email','').strip()[:254]
                if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email):raise ValueError('bad_input')
            except ValueError:return fail('bad_input')
            with db_session() as db:
                db.execute('''UPDATE stores SET name=?,description=?,image_url=?,address=?,phone=?,email=? WHERE id=?''',
                           (name,desc,image,address,phone,email,g.store['id']))
            return ok('saved',url_for('seller_settings'))
        return render_template('settings.html')


    @app.get('/admin')
    @require_role('admin')
    def admin_dashboard():
        with db_session() as db:
            count=lambda query:db.execute(query).fetchone()[0]
            stats={'users':count('SELECT COUNT(*) FROM users'),
                   'stores':count('SELECT COUNT(*) FROM stores'),
                   'products':count('SELECT COUNT(*) FROM products WHERE deleted=0'),
                   'orders':count('SELECT COUNT(*) FROM orders'),
                   'transactions':count('SELECT COUNT(*) FROM transactions'),
                   'anomalies':count("SELECT COUNT(*) FROM transactions WHERE status='anomaly'"),
                   'attempts':count('SELECT COUNT(*) FROM purchase_attempts'),
                   'new_attempts':count("SELECT COUNT(*) FROM purchase_attempts WHERE state='new'")}
        stats['ratio']=round(stats['anomalies']/max(1,stats['transactions'])*100,2)
        return render_template('dashboard.html',role='admin',stats=stats)

    @app.get('/admin/users')
    @require_role('admin')
    def admin_users():
        q=request.args.get('q','')[:80]
        with db_session() as db:rows=db.execute('SELECT id,email,name,role,active,created_at FROM users WHERE email LIKE ? OR name LIKE ? ORDER BY id DESC LIMIT 300',('%'+q+'%','%'+q+'%')).fetchall()
        return render_template('admin_manage.html',kind='users',rows=rows,q=q)

    @app.post('/admin/users/<int:uid>/toggle')
    @require_role('admin')
    def admin_toggle_user(uid):
        if uid==g.user['id']:abort(403)
        with db_session() as db:
            target=db.execute('SELECT id,email,role FROM users WHERE id=?',(uid,)).fetchone()
            if not target:abort(404)
            if target['role']=='admin' and target['email'].startswith('retired-admin-') and target['email'].endswith('@archive.invalid'):abort(403)
            db.execute('UPDATE users SET active=1-active WHERE id=?',(uid,))
        return ok('saved',url_for('admin_users'))

    @app.get('/admin/stores')
    @require_role('admin')
    def admin_stores():
        q=request.args.get('q','')[:80]
        with db_session() as db:
            rows=db.execute('''SELECT s.*,u.name owner,u.email owner_email FROM stores s JOIN users u ON u.id=s.owner_id
                    WHERE s.name LIKE ? OR u.email LIKE ? ORDER BY s.id DESC LIMIT 300''',('%'+q+'%','%'+q+'%')).fetchall()
        return render_template('admin_manage.html',kind='stores',rows=rows,q=q)

    @app.post('/admin/stores/<int:sid>/toggle')
    @require_role('admin')
    def admin_toggle_store(sid):
        with db_session() as db:
            result=db.execute('UPDATE stores SET active=1-active WHERE id=?',(sid,))
            if not result.rowcount:abort(404)
        return ok('saved',url_for('admin_stores'))

    @app.get('/admin/products')
    @require_role('admin')
    def admin_products():
        q=request.args.get('q','')[:80]
        with db_session() as db:
            rows=db.execute('''SELECT p.*,s.name store_name FROM products p JOIN stores s ON s.id=p.store_id
                 WHERE p.name LIKE ? OR p.sku LIKE ? ORDER BY p.id DESC LIMIT 300''',('%'+q+'%','%'+q+'%')).fetchall()
        return render_template('admin_manage.html',kind='products',rows=rows,q=q)

    @app.post('/admin/products/<int:pid>/toggle')
    @require_role('admin')
    def admin_hide_product(pid):
        with db_session() as db:
            result=db.execute('UPDATE products SET hidden=1-hidden WHERE id=?',(pid,))
            if not result.rowcount:abort(404)
        return ok('saved',url_for('admin_products'))

    @app.post('/admin/products/<int:pid>/delete')
    @require_role('admin')
    def admin_delete_product(pid):
        with db_session() as db:
            result=db.execute('UPDATE products SET deleted=1 WHERE id=?',(pid,))
            if not result.rowcount:abort(404)
        return ok('saved',url_for('admin_products'))

    @app.get('/admin/orders')
    @require_role('admin')
    def admin_orders():
        q=request.args.get('q','').strip()[:80];status=request.args.get('status','')
        with db_session() as db:
            rows=db.execute('''SELECT o.*,s.name seller_name,u.name customer_name,t.status analysis_status
               FROM orders o JOIN stores s ON s.id=o.store_id JOIN users u ON u.id=o.customer_id
               JOIN transactions t ON t.order_id=o.id
               WHERE (o.id LIKE ? OR s.name LIKE ? OR u.name LIKE ?)
                 AND (?='' OR (?='processing' AND o.status IN ('pending','confirmed','shipping')) OR o.status=?)
               ORDER BY o.created_at_ns DESC LIMIT 300''',('%'+q+'%','%'+q+'%','%'+q+'%',status,status,status)).fetchall()
        return render_template('orders.html',orders=rows,scope='admin')

    @app.get('/admin/orders/<oid>')
    @require_role('admin')
    def admin_order_detail(oid):
        with db_session() as db:
            order=db.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
            if not order:abort(404)
            items=_order_items_detail(db,oid)
        return render_template('order_detail.html',order=order,items=items,scope='admin')

    @app.get('/admin/transactions')
    @require_role('admin')
    def admin_transactions():
        with db_session() as db:
            rows=transaction_query(db,'admin')
            try:attempt_page=min(100000,max(1,int(request.args.get('attempt_page','1'))))
            except ValueError:attempt_page=1
            attempts=list_overstock_requests(db,state=request.args.get('attempt_state',''),
                                              limit=101,offset=(attempt_page-1)*100)
            stores=db.execute('SELECT id,name FROM stores ORDER BY id').fetchall()
        return render_template('transactions.html',rows=rows,scope='admin',alerts_only=False,
                               all_stores=stores,attempts=attempts[:100],
                               attempt_page=attempt_page,attempts_has_next=len(attempts)>100)

    @app.get('/admin/transactions/<txid>')
    @require_role('admin')
    def admin_transaction_detail(txid):
        with db_session() as db:
            row=db.execute('''SELECT t.*,a.id alert_id,a.state alert_state,s.name seller_name,u.name customer_name
                FROM transactions t JOIN stores s ON t.store_id=s.id JOIN users u ON t.customer_id=u.id
                LEFT JOIN alerts a ON a.transaction_id=t.id WHERE t.id=?''',(txid,)).fetchone()
            if not row:abort(404)
            history=db.execute('''SELECT h.*,u.name actor FROM alert_history h LEFT JOIN users u ON h.actor_id=u.id
                           WHERE h.alert_id=? ORDER BY h.created_ns DESC''',(row['alert_id'] or -1,)).fetchall()
        return render_template('transaction_detail.html',tx=row,history=history,scope='admin')

    @app.get('/admin/models')
    @require_role('admin')
    def admin_models():
        path=ROOT/'reports'/'research'/'credit'/'evidence.json'
        status_path=ROOT/'reports'/'research'/'RUN_STATUS.json'
        results=None
        if path.exists():
            try:
                record=json.loads(path.read_text(encoding='utf-8'))
                sha_valid=True
                if status_path.exists():
                    run_status=json.loads(status_path.read_text(encoding='utf-8'))
                    credit_meta=(run_status.get('datasets') or {}).get('credit',{})
                    if credit_meta.get('input_sha256')!=record.get('source_sha256'):
                        sha_valid=False
                credit_csv=ROOT/'data'/'kaggle'/'creditcard'/'creditcard.csv'


                if not credit_csv.is_file():
                    sha_valid=False
                if sha_valid:
                    from acceptance import sha256
                    if sha256(credit_csv)!=record.get('source_sha256'):
                        sha_valid=False
                if sha_valid:
                    results={'results':[{**r,'algorithm':r['model']} for r in record['research']['models']],
                             'truncated':record['raw_quality'].get('truncated',False)}
            except (ValueError,OSError,KeyError,TypeError):pass
        with db_session() as db:
            counts=db.execute('SELECT status,COUNT(*) n FROM transactions GROUP BY status').fetchall()
            daily=db.execute('''SELECT date(occurred_ns/1000000000,'unixepoch','+7 hours') period,COUNT(*) total,
                SUM(CASE WHEN status='anomaly' THEN 1 ELSE 0 END) anomalies FROM transactions
                GROUP BY period ORDER BY period DESC LIMIT 30''').fetchall()
            updates=db.execute('SELECT * FROM model_updates ORDER BY created_ns DESC LIMIT 20').fetchall()
            monthly=db.execute('''SELECT strftime('%Y-%m',occurred_ns/1000000000,'unixepoch','+7 hours') period,COUNT(*) total,
                SUM(CASE WHEN status='anomaly' THEN 1 ELSE 0 END) anomalies FROM transactions
                GROUP BY period ORDER BY period DESC LIMIT 12''').fetchall()
        return render_template('models.html',results=results,counts=counts,daily=daily,monthly=monthly,updates=updates)

    @app.get('/api/health')
    def health():return jsonify({'ok':True,'service':'streamguard','instance_id':get_instance_id(ROOT),'mode':stream_mode(),
                                 'runtime_python': '%d.%d' % sys.version_info[:2]})

    @app.get('/api/stream/status')
    @require_role('admin')
    def stream_status():
        with db_session() as db:
            pending=db.execute('SELECT COUNT(*) FROM outbox WHERE published_ns IS NULL').fetchone()[0]
            unanalyzed=db.execute("SELECT COUNT(*) FROM transactions WHERE status='pending'").fetchone()[0]
        return jsonify({'ok':True,'mode':stream_mode(),
                        'outbox_pending':pending,'analysis_pending':unanalyzed,
                        'live_kafka_verified':False,'explanation':'Health counters only; run the Kafka integration probe for real verification'})
    return app


_DEFAULT_APP=None


def __getattr__(name):
    global _DEFAULT_APP
    if name=='app':
        if _DEFAULT_APP is None:_DEFAULT_APP=create_app()
        return _DEFAULT_APP
    raise AttributeError(name)


if __name__=='__main__':
    try:
        from demo_data import prepare_demo_model
        prepare_demo_model()
    except Exception:
        pass
    create_app().run(host=os.getenv('STREAMGUARD_HOST','127.0.0.1'),port=int(os.getenv('STREAMGUARD_PORT','5000')),debug=False,use_reloader=False)
