from pathlib import Path
from types import SimpleNamespace
import acceptance
import pytest

@pytest.mark.parametrize("counts,expected",[
    ("tests='5' failures='0' errors='0' skipped='0'","PASS"),
    ("tests='5' failures='0' errors='0' skipped='1'","PASS_WITH_SKIPS"),
    ("tests='5' failures='1' errors='0' skipped='0'","FAIL"),
    ("tests='0' failures='0' errors='0' skipped='0'","ERROR"),
    ("tests='1' failures='0' errors='0' skipped='2'","ERROR")])
def test_acceptance_uses_xml_not_stdout(monkeypatch,counts,expected):
    def run(args,**kwargs):
        xml=Path(next(v.split("=",1)[1] for v in args if v.startswith("--junitxml=")))
        xml.write_text(f"<testsuites><testsuite {counts}/></testsuites>")
        return SimpleNamespace(returncode=0,stdout="999 passed",stderr="")
    monkeypatch.setattr(acceptance.subprocess,"run",run)
    assert acceptance.audit_tests()["status"]==expected

def test_acceptance_missing_xml_is_not_pass(monkeypatch):
    monkeypatch.setattr(acceptance.subprocess,"run",lambda *a,**k:SimpleNamespace(returncode=0,stdout="5 passed",stderr=""))
    assert acceptance.audit_tests()["status"]=="ERROR"
