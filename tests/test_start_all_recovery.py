"""One-click startup: no extra GUI, explicit failure logs, reusable venv."""
from pathlib import Path
import json
from types import SimpleNamespace
import pytest
import start_all
import start_addons
ROOT=Path(__file__).resolve().parents[1]


def test_batch_has_one_click_entry_and_diagnostics():
    bat=(ROOT/'START_ALL.bat').read_text('utf-8')
    assert 'start_all.py' in bat and 'start_all.log' in bat and 'pause' in bat
    assert 'desktop_launcher' not in bat and '-WindowStyle Hidden' not in bat
    assert 'py.exe' in bat and 'python.exe' in bat
    assert 'call :probe' in bat


def test_website_priority_skips_install_if_already_running(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'ROOT',tmp_path)
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path/'reports')
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'reports'/'STATUS.json')
    monkeypatch.setattr(start_all,'healthy',lambda:True)
    monkeypatch.setattr(start_all,'get_runtime',lambda:(3,13))
    monkeypatch.setattr(start_all,'first_setup_url',lambda:'http://127.0.0.1:5000/shop')
    urls=[]
    monkeypatch.setattr(start_all.webbrowser,'open',urls.append)
    monkeypatch.setattr(start_all,'prepare_environment',lambda *_: (_ for _ in ()).throw(AssertionError('No install')))
    assert start_all.main()==0
    assert urls==['http://127.0.0.1:5000/shop']
    assert json.loads(start_all.STATUS.read_text('utf-8'))['web']=='PASS'


def test_errors_write_status_without_silent_success(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path)
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'status.json')
    start_all.write_status(phase='START_FAILED',web='FAIL',error='Flask unavailable')
    assert json.loads(start_all.STATUS.read_text('utf-8'))['web']=='FAIL'


def test_unsupported_python_cannot_launch_scientific_addons(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path)
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'status.json')
    with pytest.raises(RuntimeError,match='3.13'):
        start_all.launch_addons(Path('python.exe'),(3,16))


def test_docker_unavailable_not_pass(monkeypatch,tmp_path):
    monkeypatch.setattr(start_addons,'LOG_DIR',tmp_path)
    monkeypatch.setattr(start_addons,'STATUS',tmp_path/'addons.json')
    monkeypatch.setattr(start_addons.shutil,'which',lambda _:None)
    start_addons.start_streaming()
    assert json.loads(start_addons.STATUS.read_text('utf-8'))['kafka']=='SKIPPED_DOCKER_NOT_INSTALLED'


def test_full_science_requires_model_fit():
    source=(ROOT/'start_addons.py').read_text('utf-8')
    from python_compat import import_smoke_code
    smoke = import_smoke_code()
    assert 'IsolationForest' in smoke and '.fit(' in smoke
    assert 'import_smoke_code()' in source
    assert 'PASS_MODEL_FIT' in source
    assert 'WORKERS_STARTED_NOT_YET_E2E_VALIDATED' in source


def test_stale_virtualenv_is_preserved_and_replaced_by_recovery_path(monkeypatch,tmp_path):
    root=tmp_path
    bad=root/'.venv'/'bin'/'python'
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b'not a runnable interpreter')
    (root/'.venv'/'pyvenv.cfg').write_text('version = 3.13.5\n')
    monkeypatch.setattr(start_all,'ROOT',root)
    monkeypatch.setattr(start_all,'LOG_DIR',root/'reports')
    monkeypatch.setattr(start_all,'STATUS',root/'reports'/'status.json')

    monkeypatch.setattr(start_all,'run_logged',lambda args,*a,**kw:False)
    venv,py=start_all._usable_venv((3,13))
    assert venv == root/'.venv-py313-recovery'
    assert bad.read_bytes()==b'not a runnable interpreter'
    assert not py.exists()


def test_unsupported_runtime_rejected_before_virtualenv_creation():
    with pytest.raises(RuntimeError,match='3.13'):
        start_all.prepare_environment((3,16))


def test_new_start_clears_previous_error_status(monkeypatch,tmp_path):
    monkeypatch.setattr(start_all,'LOG_DIR',tmp_path)
    monkeypatch.setattr(start_all,'STATUS',tmp_path/'status.json')
    start_all.write_status(phase='START_FAILED',error='old error',web='FAIL')
    start_all.write_status(phase='STARTING',python='3.13')
    status=json.loads(start_all.STATUS.read_text('utf-8'))
    assert status == {'phase':'STARTING','python':'3.13'}
