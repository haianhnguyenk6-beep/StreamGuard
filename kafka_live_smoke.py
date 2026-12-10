"""Opt-in CI smoke for an isolated, fresh Docker Compose instance.

Uses actual HTTP forms + broker workers, never marks DB rows as Kafka by hand.
Run only against an empty disposable database. Refuses an existing user base.
"""
import http.cookiejar
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import urllib.parse
import urllib.request
from storage import session
from verify_stream import verify

URL='http://127.0.0.1:5000'
ROOT=Path(__file__).resolve().parent


def field(html,name):
    match=re.search(r'name="'+re.escape(name)+r'"\s+value="([^"]+)"',html)
    if not match:
        raise RuntimeError('Missing form field: '+name)
    return match.group(1)


def wait_until(fn, timeout=120):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            value=fn()
            if value:return value
        except (OSError,ValueError):
            pass
        time.sleep(1)
    raise RuntimeError('Timed out waiting for live integration evidence')


def main():
    if os.environ.get('STREAMGUARD_DISPOSABLE_CI')!='1':
        raise SystemExit('Refusing to run: requires isolated disposable CI database.')
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def get(path):
        with opener.open(URL+path,timeout=5) as reply:
            return reply.read().decode('utf-8')
    def post(path,**values):
        data=urllib.parse.urlencode(values).encode()
        with opener.open(URL+path,data=data,timeout=10) as reply:
            if reply.status!=200:raise RuntimeError('Unexpected HTTP response')
            return reply.read().decode('utf-8')
    def health():
        result=json.loads(get('/api/health'))
        return result if result.get('ok') and result.get('mode')=='kafka' else None
    wait_until(health)
    with session() as db:
        if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
            raise RuntimeError('Refusing to change existing user database')
    password=secrets.token_urlsafe(24)

    from storage import create_user, seed_demo
    create_user('ci-admin@example.test',password,'CI Admin','admin')
    if not seed_demo(password=password):raise RuntimeError('Demo seed failed')
    with session() as db:
        pid=db.execute('SELECT id FROM products ORDER BY id LIMIT 1').fetchone()[0]
        db.execute('UPDATE products SET stock=200000,price=0 WHERE id=?',(pid,))
    post('/register',csrf=field(get('/register'),'csrf'),name='CI Customer',
         email='ci-customer@example.test',password=password,role='customer')
    post(f'/cart/add/{pid}',csrf=field(get('/shop'),'csrf'),quantity='166666')
    cart=get('/cart');key=field(cart,'checkout_key')
    post('/checkout',csrf=field(cart,'csrf'),checkout_key=key,address='CI disposable address',payment='cod')
    with session() as db:
        row=db.execute('SELECT t.id FROM transactions t JOIN orders o ON o.id=t.order_id WHERE o.checkout_id=?',(key,)).fetchone()
        if not row:raise RuntimeError('HTTP checkout did not persist transaction')
        txid=row[0]
    def evidence():
        r=verify(txid)
        return r if r['verified'] and r['model_scored'] else None
    report=wait_until(evidence)
    with session() as db:
        row=db.execute('''SELECT t.quantity,t.amount,t.status,t.reason,a.id alert_id
                          FROM transactions t LEFT JOIN alerts a ON a.transaction_id=t.id WHERE t.id=?''',(txid,)).fetchone()
        if not row or row['quantity']!=166666 or row['amount']!=0 or row['status']!='anomaly' or 'high_quantity_rule' not in row['reason'].split('; ') or row['alert_id'] is None:
            raise RuntimeError('Kafka large free order did not create an anomaly alert')
    report['large_quantity_rule_verified']=True
    def logs():
        output=subprocess.check_output(['docker','compose','logs','--no-color','publisher','consumer'],cwd=ROOT,text=True,timeout=15)
        return output if f'published {txid} partition=' in output and f'analyzed {txid} status=' in output else None
    broker_logs=wait_until(logs,30)
    target=ROOT/'reports'/'live_ci';target.mkdir(parents=True,exist_ok=True)
    (target/'kafka_transaction.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    (target/'workers.log').write_text(broker_logs,encoding='utf-8')
    print('Live Kafka HTTP checkout verified:',txid)

if __name__=='__main__':main()
