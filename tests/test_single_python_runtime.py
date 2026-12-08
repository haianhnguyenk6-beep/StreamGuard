"""Website and scientific experiments use the same supported runtimes."""
from pathlib import Path
import subprocess
import sys
import pytest
from python_compat import select_execution_mode
ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('minor',[13,14,15])
def test_stable_versions_can_run_web_and_science(minor):
    runtime,web_only=select_execution_mode((3,minor),'python.exe',lambda _:None)
    assert runtime.version==(3,minor) and not web_only


def test_unsupported_runtime_does_not_fall_back_to_web_only():
    with pytest.raises(RuntimeError):
        select_execution_mode((3,16),'python316.exe',lambda _:None)


def test_lazy_model_without_numpy_does_not_fake_detection():
    code='''import builtins
old=builtins.__import__
def deny(name,*a,**kw):
    if name=='numpy' or name.startswith('numpy.'):
        raise ImportError('missing numpy')
    return old(name,*a,**kw)
builtins.__import__=deny
from ml_engine import predict
assert predict({'amount':3,'frequency':5})['status']=='unscored'
'''
    result=subprocess.run([sys.executable,'-c',code],cwd=str(ROOT),capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr


def test_specs_preserved():
    refs=ROOT/'docs'/'reference'
    assert (refs/'Dac_ta_yeu_cau_phan_mem.docx').exists()
    assert (refs/'Prompt_xay_dung_website.docx').exists()


def test_guards_follow_component_requirements():
    for name in ('app.py','research.py','kafka_worker.py','report_worker.py'):
        content=(ROOT/name).read_text('utf-8')
        assert 'require_supported_python(' in content
    assert 'scientific=False' in (ROOT/'app.py').read_text('utf-8')
    for name in ('research.py','kafka_worker.py','report_worker.py'):
        assert 'scientific=True' in (ROOT/name).read_text('utf-8')
