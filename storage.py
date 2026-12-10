"""SQLite persistence layer. Independent implementation from the software specification."""
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from security import generate_password_hash

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('STREAMGUARD_DB', str(ROOT / 'data' / 'streamguard.sqlite3')))
HIGH_QUANTITY_THRESHOLD = max(2, int(os.getenv('HIGH_QUANTITY_THRESHOLD', '100')))


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(DB_PATH), timeout=25)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=25000')
    return db


@contextmanager
def session():
    conn=connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


SCHEMA = '''
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
 name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','seller','admin')),
 active INTEGER NOT NULL DEFAULT 1, language TEXT NOT NULL DEFAULT 'vi',
 address TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS stores(
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
 name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', image_url TEXT NOT NULL DEFAULT '',
 address TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
 active INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS products(
 id INTEGER PRIMARY KEY AUTOINCREMENT, store_id INTEGER NOT NULL REFERENCES stores(id),
 category_id INTEGER NOT NULL REFERENCES categories(id), sku TEXT NOT NULL,
 name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL CHECK(price >=0),
 stock INTEGER NOT NULL CHECK(stock>=0), image_url TEXT NOT NULL DEFAULT '',
 hidden INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL,
 UNIQUE(store_id,sku));
CREATE TABLE IF NOT EXISTS cart(
 user_id INTEGER NOT NULL REFERENCES users(id), product_id INTEGER NOT NULL REFERENCES products(id),
 quantity INTEGER NOT NULL CHECK(quantity>0), PRIMARY KEY(user_id,product_id));
CREATE TABLE IF NOT EXISTS orders(
 id TEXT PRIMARY KEY, checkout_id TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES users(id),
 store_id INTEGER NOT NULL REFERENCES stores(id), status TEXT NOT NULL DEFAULT 'pending'
 CHECK(status IN ('pending','confirmed','shipping','completed','cancelled')),
 total INTEGER NOT NULL, address TEXT NOT NULL, payment TEXT NOT NULL, created_at_ns INTEGER NOT NULL,
 completed_at_ns INTEGER,
 UNIQUE(checkout_id,customer_id,store_id));
CREATE TABLE IF NOT EXISTS order_items(
 id INTEGER PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(id), product_id INTEGER NOT NULL REFERENCES products(id),
 product_name TEXT NOT NULL, price INTEGER NOT NULL, quantity INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
 customer_id INTEGER NOT NULL REFERENCES users(id), store_id INTEGER NOT NULL REFERENCES stores(id),
 amount INTEGER NOT NULL, quantity INTEGER NOT NULL, unit_price_avg REAL NOT NULL,
 transaction_hour INTEGER NOT NULL, frequency INTEGER NOT NULL, customer_avg_amount REAL NOT NULL,
 occurred_ns INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending'
 CHECK(status IN ('pending','normal','anomaly','unscored')),
 anomaly_score REAL, model_source TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
 analyzed_ns INTEGER, analysis_via TEXT NOT NULL DEFAULT 'unknown'
 CHECK(analysis_via IN ('unknown','inline','kafka')));
CREATE TABLE IF NOT EXISTS alerts(
 id INTEGER PRIMARY KEY AUTOINCREMENT, transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(id),
 store_id INTEGER NOT NULL REFERENCES stores(id), state TEXT NOT NULL DEFAULT 'new'
 CHECK(state IN ('new','resolved')),
 created_ns INTEGER NOT NULL, resolved_ns INTEGER, resolved_by INTEGER REFERENCES users(id));
CREATE TABLE IF NOT EXISTS alert_history(
 id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alerts(id),
 actor_id INTEGER REFERENCES users(id), event TEXT NOT NULL,
 notes TEXT NOT NULL DEFAULT '', created_ns INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS outbox(
 transaction_id TEXT PRIMARY KEY REFERENCES transactions(id), published_ns INTEGER, published_via TEXT, attempts INTEGER NOT NULL DEFAULT 0);
-- A rejected request is monitored separately: never mislabel it a paid order.
CREATE TABLE IF NOT EXISTS purchase_attempts(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 customer_id INTEGER NOT NULL REFERENCES users(id),
 store_id INTEGER NOT NULL REFERENCES stores(id),
 product_id INTEGER NOT NULL REFERENCES products(id),
 requested_quantity INTEGER NOT NULL CHECK(requested_quantity>0),
 available_stock INTEGER NOT NULL CHECK(available_stock>=0),
 source TEXT NOT NULL CHECK(source IN ('cart_add','cart_update','checkout')),
 request_key TEXT UNIQUE,
 state TEXT NOT NULL DEFAULT 'new' CHECK(state IN ('new','resolved')),
 created_ns INTEGER NOT NULL,
 resolved_ns INTEGER,
 resolved_by INTEGER REFERENCES users(id),
 notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS model_updates(
 id INTEGER PRIMARY KEY, created_ns INTEGER NOT NULL, trigger TEXT NOT NULL,
 psi_amount REAL NOT NULL, normal_records INTEGER NOT NULL,
 model_file TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_orders_store ON orders(store_id,created_at_ns);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id,created_at_ns);
CREATE INDEX IF NOT EXISTS idx_transactions_buyer_time ON transactions(customer_id,occurred_ns);
CREATE INDEX IF NOT EXISTS idx_transactions_store ON transactions(store_id,occurred_ns);
CREATE INDEX IF NOT EXISTS idx_alerts_store ON alerts(store_id,state);
CREATE INDEX IF NOT EXISTS idx_purchase_attempt_store ON purchase_attempts(store_id,state,created_ns);
CREATE INDEX IF NOT EXISTS idx_purchase_attempt_buyer ON purchase_attempts(customer_id,created_ns);
'''


def reconcile_high_quantity_alerts(db):
    """Repair previously scored large orders missed by the quantity rule.

    Caller owns the write transaction. Preserve original model score, analysis
    timestamp, processing path, order and stock. Never reopen resolved alerts.
    Pending transactions remain the responsibility of normal analysis.
    """
    rows = db.execute("""SELECT id, store_id, status, reason FROM transactions
                         WHERE quantity >= ? AND status IN ('normal','unscored')""",
                      (HIGH_QUANTITY_THRESHOLD,)).fetchall()
    for row in rows:
        reasons = [reason for reason in (row['reason'] or '').split('; ') if reason]
        if 'high_quantity_rule' not in reasons:
            reasons.append('high_quantity_rule')
        db.execute("UPDATE transactions SET status='anomaly', reason=? WHERE id=?",
                   ('; '.join(reasons), row['id']))
        now = time.time_ns()
        inserted = db.execute("""INSERT OR IGNORE INTO alerts(transaction_id,store_id,created_ns)
                                 VALUES(?,?,?)""", (row['id'], row['store_id'], now))
        alert_id = inserted.lastrowid if inserted.rowcount else db.execute(
            'SELECT id FROM alerts WHERE transaction_id=?', (row['id'],)).fetchone()[0]
        db.execute("""INSERT INTO alert_history(alert_id,actor_id,event,notes,created_ns)
                      VALUES(?,NULL,'quantity_rule_reconciled',?,?)""",
                   (alert_id, 'High-quantity rule review; previous status: '+row['status'], now))
    return len(rows)


def init_db():
    with session() as db:
        db.executescript(SCHEMA)

        db.execute('BEGIN IMMEDIATE')

        columns={r['name'] for r in db.execute('PRAGMA table_info(orders)').fetchall()}
        if 'completed_at_ns' not in columns:
            db.execute('ALTER TABLE orders ADD COLUMN completed_at_ns INTEGER')
        tx_columns={r['name'] for r in db.execute('PRAGMA table_info(transactions)').fetchall()}
        if 'analysis_via' not in tx_columns:

            db.execute("ALTER TABLE transactions ADD COLUMN analysis_via TEXT NOT NULL DEFAULT 'unknown'")


        reconcile_high_quantity_alerts(db)

        db.executemany('INSERT OR IGNORE INTO categories(id,name) VALUES(?,?)',
                       [(1,'Điện tử'),(2,'Đồ gia dụng'),(3,'Phụ kiện')])


def create_user(email, password, name, role='customer', store_name=None):
    if role not in ('customer','seller','admin'):
        raise ValueError('Invalid role')
    if len(password)<10:
        raise ValueError('Password requires 10+ characters')
    init_db()
    with session() as db:
        uid=db.execute('INSERT INTO users(email,password_hash,name,role,created_at) VALUES(?,?,?,?,?)',
                       (email.strip().lower(),generate_password_hash(password),name.strip(),role,time.time_ns())).lastrowid
        if role=='seller':
            if not store_name or not store_name.strip():
                raise ValueError('Store name required')
            db.execute('INSERT INTO stores(owner_id,name,email,created_at) VALUES(?,?,?,?)',
                       (uid,store_name.strip(),email.strip().lower(),time.time_ns()))
    return uid


class AdminAlreadyExists(ValueError):
    """First-run initialization has already been performed by another request."""


def has_admin(db):
    return db.execute(
        "SELECT 1 FROM users WHERE role='admin' AND "
        "(active!=0 OR email NOT LIKE 'retired-admin-%@archive.invalid') LIMIT 1"
    ).fetchone() is not None


def create_first_admin(email, password, name):
    """Create exactly one first-run Admin, including under concurrent requests.

    The public signup path must never use this helper. The check and insert
    share a BEGIN IMMEDIATE transaction so two simultaneous setup requests
    cannot both obtain administrative privileges.
    """
    if len(password) < 10:
        raise ValueError('Password requires 10+ characters')
    init_db()
    with session() as db:
        db.execute('BEGIN IMMEDIATE')
        if has_admin(db):
            raise AdminAlreadyExists('Initial administrator already exists')
        return db.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES(?,?,?,?,?)",
                          (email.strip().lower(),generate_password_hash(password),
                           name.strip(),'admin',time.time_ns())).lastrowid


def seed_demo(password=None):
    """Atomically seed a Seller with a known user-chosen password.

    A partial insert must roll back the account, shop and products together.
    """
    init_db()
    secret_pw=password if password is not None else os.environ.get('STREAMGUARD_DEMO_SELLER_PASSWORD')
    if not secret_pw or len(secret_pw)<10:
        return False
    goods=[(1,'SG-100','Tai nghe Bluetooth','Tai nghe không dây',290000,1500),
           (1,'SG-101','Chuột không dây','Chuột gọn nhẹ',175000,2000),
           (1,'SG-102','Bàn phím cơ mini','68 phím',675000,1200),
           (2,'SG-200','Đèn bàn LED','Đèn học chống mỏi mắt',235000,1500),
           (2,'SG-201','Bình giữ nhiệt','Dung tích 500 ml',150000,2500),
           (3,'SG-300','Giá đỡ điện thoại','Chân đế gấp gọn',99000,3000),
           (3,'SG-301','Cáp USB-C','Cáp sạc 1 mét',89000,3000),
           (3,'SG-302','Túi chống sốc','Túi laptop 14 inch',210000,1200)]
    with session() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT COUNT(*) FROM products').fetchone()[0]:
            return False
        now=time.time_ns()
        seller=db.execute('''INSERT INTO users(email,password_hash,name,role,created_at)
            VALUES(?,?,?,?,?)''',
            ('seller-demo@localhost.test',generate_password_hash(secret_pw),'Cửa hàng mẫu','seller',now)).lastrowid
        store=db.execute('''INSERT INTO stores(owner_id,name,email,created_at)
            VALUES(?,?,?,?)''',(seller,'StreamGuard Demo Store','seller-demo@localhost.test',now)).lastrowid
        db.executemany('''INSERT INTO products(store_id,category_id,sku,name,description,price,stock,image_url,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)''',
            [(store,cat,sku,name,desc,price,stock,'/static/img/'+sku+'.png',time.time_ns())
             for cat,sku,name,desc,price,stock in goods])
    return True
