"""Multi-runtime policy regression tests. Windows entry is verified statically, not executed."""
from pathlib import Path
import pytest
import python_compat as pc

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('minor',[13,14,15])
def test_stable_python_can_run_scientific_stack(minor):
    assert pc.is_stable((3,minor))
    r=pc.pick_runtime((3,minor),'python.exe',lambda _:None)
    assert r.version==(3,minor)


@pytest.mark.parametrize('minor',[12,16,17])
def test_other_python_versions_are_rejected_even_when_no_stable_installed(minor):
    assert not pc.is_stable((3,minor))
    assert not pc.is_gui_compatible((3,minor))
    with pytest.raises(RuntimeError,match='3.13-3.15'):
        pc.select_execution_mode((3,minor),'other.exe',lambda _:None)


def test_outside_version_can_find_supported_python_but_not_use_itself():
    runtime,web_only=pc.select_execution_mode((3,16),'unsupported.exe',
        lambda v:('py.exe','-3.13') if v==(3,13) else None)
    assert runtime.version==(3,13) and not web_only

@pytest.mark.parametrize('minor',[11,12,17])
def test_unsupported_requires_supported_python(minor):
    with pytest.raises(RuntimeError):
        pc.pick_runtime((3,minor),'other.exe',lambda _:None)


def test_venv_different_version_is_preserved(tmp_path):
    old=tmp_path/'.venv';old.mkdir()
    (old/'pyvenv.cfg').write_text('home = C:\\Python313\nversion = 3.13.5\n')
    assert pc.venv_for_runtime(tmp_path,(3,14))==tmp_path/'.venv-py314'
    assert (old/'pyvenv.cfg').exists()


def test_matching_virtualenv_reused(tmp_path):
    old=tmp_path/'.venv';old.mkdir()
    (old/'pyvenv.cfg').write_text('version = 3.15.0\n')
    assert pc.venv_for_runtime(tmp_path,(3,15))==old


def test_unknown_venv_provenance_never_reused(tmp_path):
    exe=tmp_path/'.venv'/'Scripts'/'python.exe';exe.parent.mkdir(parents=True)
    exe.write_bytes(b'fake')
    assert pc.venv_for_runtime(tmp_path,(3,15),windows=True)==tmp_path/'.venv-py315'


def test_python_check_in_windows_launcher_and_requirements():
    bat=(ROOT/'START_ALL.bat').read_text('utf-8')
    requirements=(ROOT/'requirements.txt').read_text('utf-8')
    assert 'start_all.py' in bat
    assert 'desktop_launcher.py' not in bat and 'bootstrap_entry.py' not in bat
    for minor in ['3.13','3.14','3.15']:
        assert minor in bat
    assert '3.16' not in bat
    assert '((3,13),(3,14),(3,15))' in bat
    assert '--only-binary=:all:' in (ROOT/'start_addons.py').read_text('utf-8')
    assert 'pandas>=2.2,<4' in requirements
    assert sorted(p.name for p in ROOT.glob('*.bat'))==['START_ALL.bat']


def test_no_tk_control_center_is_called():
    assert not (ROOT/'desktop_launcher.py').exists()
    assert not (ROOT/'bootstrap_entry.py').exists()
    assert not (ROOT/'fallback_web.py').exists()
    assert 'import tkinter' not in (ROOT/'start_all.py').read_text('utf-8')


def test_component_guard_stable_and_website(monkeypatch):
    from types import SimpleNamespace
    from collections import namedtuple
    Version=namedtuple('Version','major minor')
    for minor in (13,14,15):
        monkeypatch.setattr(pc,'sys',SimpleNamespace(version_info=Version(3,minor)))
        pc.require_supported_python(scientific=True)
    monkeypatch.setattr(pc,'sys',SimpleNamespace(version_info=Version(3,16)))
    with pytest.raises(RuntimeError):pc.require_supported_python(scientific=False)
    with pytest.raises(RuntimeError):pc.require_supported_python(scientific=True)


def test_probe_windows_exact_interpreter_version():
    class OK: returncode=0;stdout='3.14\n'
    def run(argv,**kwargs):
        assert '-3.14' in argv
        return OK()
    assert pc.probe_windows((3,14),which=lambda _: 'C:/Windows/py.exe',run=run)==('C:/Windows/py.exe','-3.14')


def test_venv_refuses_creating_unsupported_runtime(tmp_path):
    with pytest.raises(ValueError,match='3.13'):
        pc.venv_for_runtime(tmp_path,(3,16))
    assert not list(tmp_path.iterdir())

def test_runtime_report_only_advertises_three_supported_versions(tmp_path):
    info=pc.runtime_info_report(pc.Runtime(('python.exe',),(3,14)),tmp_path/'.venv')
    assert info['supported_python']=='3.13-3.15'
    assert info['website_python']=='3.13-3.15'
    assert not any('3.16' in str(v) for v in info.values())
