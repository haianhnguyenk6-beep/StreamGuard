from pathlib import Path
import technical_checks


def test_technical_checks_project_is_consistent():
    result=technical_checks.inspect_project()
    assert result['status']=='PASS', result['errors']
    assert result['templates']>=15
    assert result['bat_files']==['START_ALL.bat']


def test_static_route_names_include_aliases_not_helpers():
    source = """
@app.route('/admin/login', endpoint='admin_login')
@app.get('/login')
def login(): pass

def helper(): pass

@app.before_request
def identity(): pass
"""
    assert technical_checks.declared_route_names(source) == {'static','login','admin_login'}
