from pathlib import Path
import technical_checks


def test_technical_checks_project_is_consistent():
    result=technical_checks.inspect_project()
    assert result['status']=='PASS', result['errors']
    assert result['templates']>=15
    assert result['bat_files']==['START_ALL.bat']
