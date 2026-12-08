import json
from pathlib import Path
import acceptance


def test_acceptance_never_promotes_missing_data(tmp_path,monkeypatch):
    monkeypatch.setattr(acceptance,'DATA_PATHS',{
        k:tmp_path/(k+'.csv') for k in ('retail','credit','cosmetics')})
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    result=acceptance.generate(tmp_path/'audit',run_tests=False)
    assert result['verdict']=='INCOMPLETE_TESTS'
    assert result['research']['status']=='NOT_RUN'
    assert result['kafka']['status']=='NOT_VERIFIED'
    assert all(v['status']=='MISSING' for v in result['sources'].values())
    out=tmp_path/'audit'
    assert (out/'evidence_dashboard.html').exists()
    sha=acceptance.sha256(out/'ACCEPTANCE_STATUS.json')
    manifest=json.loads((out/'manifest.json').read_text())
    assert manifest['files']['ACCEPTANCE_STATUS.json']==sha


def test_research_status_detects_changed_csv(tmp_path,monkeypatch):
    data=tmp_path/'dataset.csv';data.write_bytes(b'new content')
    monkeypatch.setattr(acceptance,'DATA_PATHS',{k:data for k in ('retail','credit','cosmetics')})
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    folder=tmp_path/'reports/research';folder.mkdir(parents=True)
    folder.joinpath('RUN_STATUS.json').write_text(json.dumps({'datasets':{
        k:{'status':'PROCESSED','input_sha256':'a'*64} for k in ('retail','credit','cosmetics')
    }}),encoding='utf8')
    r=acceptance.audit_research()
    assert r['status']=='INCOMPLETE'
    assert not any(v['sha256_matches_current_input'] for v in r['datasets'].values())


def test_acceptance_dashboard_safe_escape():
    report={'created_utc':'<script>','tests':{'status':'PASS'},'research':{'status':'NOT_RUN'},
            'http':{'status':'NOT_VERIFIED'},'kafka':{'status':'NOT_VERIFIED'},
            'verdict':'READY_FOR_DEMO','sources':{'credit':{'status':'<bad>'}}}
    html=acceptance.make_html(report)
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert '&lt;bad&gt;' in html
