from pathlib import Path
import start_all
import pytest


def test_environment_does_not_install_flask_when_already_available(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'ROOT',tmp_path)
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path/'reports'/'desktop')
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'reports'/'desktop'/'START_STATUS.json')
    exe=tmp_path/'.venv'/'bin'/'python';exe.parent.mkdir(parents=True)
    exe.write_bytes(b'fake')
    monkeypatch.setattr(start_all,'venv_for_runtime',lambda *_args,**_kwargs: tmp_path/'.venv')
    monkeypatch.setattr(start_all,'venv_interpreter',lambda *_args,**_kwargs:exe)
    calls=[]
    monkeypatch.setattr(start_all,'run_logged',lambda args,*a,**kw: calls.append(args) or True)
    assert start_all.prepare_environment((3,13))==exe
    assert len(calls)==2 and calls[0][-1].startswith('import sys;sys.exit')
    assert calls[1][-1]=='import flask,waitress'


def test_existing_website_skips_docker_and_research(monkeypatch):
    calls=[]
    monkeypatch.setattr(start_all,'healthy',lambda:True)
    monkeypatch.setattr(start_all,'launch_addons',lambda *args:calls.append('addons'))
    assert start_all.launch_website(Path('python.exe')) is True
    assert calls==[]


def test_new_setup_form_included():
    root=Path(__file__).resolve().parents[1]
    app=(root/'app.py').read_text('utf-8')
    assert "@app.route('/setup'" in app
    assert "request.remote_addr not in ('127.0.0.1','::1')" in app
    assert (root/'templates'/'setup_admin.html').exists()
