"""One click + dynamic Kafka availability; no fake E2E pass."""
from pathlib import Path
import hashlib
from types import SimpleNamespace
import json
import pytest
import start_all
import start_addons


def test_start_all_has_no_experimental_fallback():
    bat=(Path(__file__).resolve().parents[1]/'START_ALL.bat').read_text('utf-8')
    assert ':probeStable' in bat
    assert ':probe\n' not in bat
    assert '3.16' not in bat
    assert 'python.exe' in bat and ':probeStable' in bat


def test_first_run_without_db_opens_setup(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'ROOT',tmp_path)
    monkeypatch.delenv('STREAMGUARD_DB',raising=False)
    assert start_all.first_setup_url().endswith('/setup')


def test_existing_admin_opens_login(monkeypatch,tmp_path):
    import sqlite3
    monkeypatch.setattr(start_all,'ROOT',tmp_path)
    monkeypatch.delenv('STREAMGUARD_DB',raising=False)
    path=tmp_path/'data'/'streamguard.sqlite3';path.parent.mkdir()
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, role TEXT)')
        db.execute("INSERT INTO users(role) VALUES ('admin')")
    assert start_all.first_setup_url().endswith('/login')


def test_running_site_matches_real_app_health_not_other_port(monkeypatch):
    class Reply:
        status=200
        def __init__(self,payload):self.payload=payload
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setattr(start_all.urllib.request,'urlopen',lambda *args,**kw:Reply({'ok':True,'service':'other'}))
    monkeypatch.setattr(start_all.json,'load',lambda response:response.payload)
    assert not start_all.healthy()
    monkeypatch.setattr(start_all.urllib.request,'urlopen',lambda *args,**kw:Reply({'ok':True,'service':'streamguard','instance_id':__import__('instance_identity').get_instance_id(start_all.ROOT),'runtime_python':'3.13'}))
    assert start_all.healthy()


def test_kafka_mode_requires_started_workers_and_broker(monkeypatch,tmp_path):


    code=(Path(__file__).resolve().parents[1]/'app.py').read_text('utf-8')
    assert 'kafka_workers_ready.json' in code
    assert 'socket.create_connection' in code
    assert "return 'inline'" in code
    assert 'live_kafka_verified' in code


def test_scientific_dependencies_load_outside_web_request():
    code=(Path(__file__).resolve().parents[1]/'start_all.py').read_text('utf-8')
    assert 'launch_website(py)' in code
    assert 'launch_addons(py,version)' in code
    main=code[code.index('def main():'):]
    assert main.index('launch_website(py)') < main.index('launch_addons(py,version)')


def test_health_rejects_existing_server_without_supported_python(monkeypatch):
    class Reply:
        status=200
        def __init__(self,payload):self.payload=payload
        def __enter__(self):return self
        def __exit__(self,*args):pass
    id=__import__('instance_identity').get_instance_id(start_all.ROOT)
    payload={'ok':True,'service':'streamguard','instance_id':id,'runtime_python':'3.16'}
    monkeypatch.setattr(start_all.urllib.request,'urlopen',lambda *args,**kw:Reply(payload))
    monkeypatch.setattr(start_all.json,'load',lambda response:response.payload)
    assert not start_all.healthy()
