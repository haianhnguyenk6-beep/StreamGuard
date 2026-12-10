"""Actual loopback HTTP smoke in a disposable SQLite database (not test_client).
Requires Flask and Waitress. Does not touch the user's database.
"""
import argparse
from contextlib import closing
import importlib.util
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from kafka_live_smoke import field

ROOT=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",default="reports/live_ci/inline_http.json")
    args=parser.parse_args()
    result={"status":"FAIL","checks":[],"runtime":sys.version.split()[0]}
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
    try:
        missing=[name for name in ("flask","waitress") if importlib.util.find_spec(name) is None]
        if missing:
            result["status"]="BLOCKED_MISSING_DEPENDENCIES"
            raise RuntimeError("Missing dependencies: "+", ".join(missing))
        with tempfile.TemporaryDirectory(prefix="streamguard-http-") as tmp:
            db=Path(tmp)/"disposable.sqlite3"
            env={**os.environ,"STREAMGUARD_DB":str(db),"STREAMGUARD_MODEL":str(Path(tmp)/"missing.joblib"),
                 "STREAM_MODE":"inline","STREAMGUARD_SECRET_KEY":secrets.token_urlsafe(48),"STREAMGUARD_HTTPS":"0"}
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            base=f"http://127.0.0.1:{port}"
            cmd=[sys.executable,"-c",f"from app import app; from waitress import serve; serve(app,host='127.0.0.1',port={port},threads=4)"]
            with (out.parent/"inline_server.log").open("w",encoding="utf8") as log:
                proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                try:
                    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                    def request(path,expected=200,**data):
                        body=urllib.parse.urlencode(data).encode() if data else None
                        try:
                            with opener.open(base+path,data=body,timeout=8) as r:
                                code=r.status; text=r.read().decode("utf8")
                        except urllib.error.HTTPError as e:
                            code=e.code;text=e.read().decode("utf8")
                        if code!=expected:raise RuntimeError(f"{path}: expected {expected}, got {code}")
                        return text
                    deadline=time.monotonic()+45
                    while True:
                        if proc.poll() is not None:raise RuntimeError("Waitress exited")
                        try:
                            health=json.loads(request("/api/health"))
                            if health.get("service")=="streamguard" and health.get("ok") and health.get("mode")=="inline":break
                        except (OSError,ValueError,RuntimeError):pass
                        if time.monotonic()>deadline:raise RuntimeError("Waitress health timeout")
                        time.sleep(.4)
                    result["checks"].append("actual_loopback_health")
                    pwd=secrets.token_urlsafe(24)
                    request("/setup",csrf=field(request("/setup"),"csrf"),name="CI Admin",email="ci-admin@example.test",
                            password=pwd,seed_demo="1",demo_seller_password=pwd)
                    with closing(sqlite3.connect(db)) as conn:
                        pid=conn.execute("SELECT id FROM products ORDER BY id LIMIT 1").fetchone()
                        if not pid:raise RuntimeError("Demo seed missing")
                        pid=pid[0]
                    result["checks"].append("setup_and_seed")
                    request("/register",csrf=field(request("/register"),"csrf"),name="CI Buyer",
                            email="ci-buyer@example.test",password=pwd,role="customer")
                    request("/admin",expected=403)
                    request(f"/cart/add/{pid}",expected=403,quantity="1")
                    result["checks"].extend(["role_restriction","csrf_rejection"])
                    request(f"/cart/add/{pid}",csrf=field(request("/shop"),"csrf"),quantity="1")
                    cart=request("/cart");key=field(cart,"checkout_key")
                    request("/checkout",csrf=field(cart,"csrf"),checkout_key=key,address="Disposable CI address",payment="cod")
                    with closing(sqlite3.connect(db)) as conn:
                        row=conn.execute("SELECT t.id,t.status,t.analysis_via FROM transactions t JOIN orders o ON o.id=t.order_id WHERE o.checkout_id=?",(key,)).fetchone()
                        if not row or row[1] not in ("normal","anomaly","unscored") or row[2]!="inline":
                            raise RuntimeError("Inline checkout not analyzed")
                    result["checks"].append("checkout_persisted_and_inline_analysis")
                    result["transaction_id"]=row[0]
                    # Exact reported case: very large quantity, zero-priced item, single new order.
                    with closing(sqlite3.connect(db)) as conn:
                        conn.execute("UPDATE products SET stock=200000,price=0 WHERE id=?",(pid,))
                        conn.commit()
                    request(f"/cart/add/{pid}",csrf=field(request("/shop"),"csrf"),quantity="166666")
                    cart=request("/cart");large_key=field(cart,"checkout_key")
                    request("/checkout",csrf=field(cart,"csrf"),checkout_key=large_key,address="Disposable CI address",payment="cod")
                    with closing(sqlite3.connect(db)) as conn:
                        large=conn.execute("""SELECT t.id,t.quantity,t.amount,t.status,t.reason,t.analysis_via,a.id
                            FROM transactions t JOIN orders o ON o.id=t.order_id
                            LEFT JOIN alerts a ON a.transaction_id=t.id WHERE o.checkout_id=?""",(large_key,)).fetchone()
                        if not large or large[1:4]!=(166666,0,"anomaly") or "high_quantity_rule" not in large[4].split("; ") or large[5]!="inline" or large[6] is None:
                            raise RuntimeError("Large free order did not create an anomaly alert")
                    result["checks"].append("large_quantity_zero_price_alert")
                    result["large_quantity_transaction_id"]=large[0]
                    result["status"]="PASS"
                finally:
                    proc.terminate()
                    try:proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    except Exception as exc:
        result["error"]=f"{type(exc).__name__}: {exc}"
        raise
    finally:
        out.write_text(json.dumps(result,indent=2),encoding="utf8")
        print(json.dumps(result,indent=2))

if __name__=="__main__":main()
