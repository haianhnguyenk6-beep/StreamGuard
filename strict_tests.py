"""CI gate: passing with skipped/missing tests is not full acceptance."""
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parent


def validate_junit(path):
    suites=list(ET.parse(path).getroot().iter('testsuite'))
    totals={k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
    if totals['tests'] <= 0 or any(totals[k] != 0 for k in ('failures','errors','skipped')):
        raise RuntimeError(f'Incomplete test suite: {totals}')
    return totals


def main():
    xml=ROOT/'reports'/'live_ci'/'strict_pytest.xml'
    xml.parent.mkdir(parents=True,exist_ok=True)
    xml.unlink(missing_ok=True)
    result=subprocess.run([sys.executable,'-m','pytest','-q','--disable-warnings',f'--junitxml={xml}','tests'],cwd=ROOT)
    if result.returncode:
        return result.returncode
    print('Strict test gate:',validate_junit(xml))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
