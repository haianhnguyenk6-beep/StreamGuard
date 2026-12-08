"""Evidence safety: do not treat incomplete datasets as a validated NCKH result."""
import json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest
import research


def make_evidence(kind, rows, truncated=False):
    from copy import deepcopy
    return {'source_sha256':'a'*64,
            'raw_quality':{'truncated':truncated,'raw_rows_read':rows},
            'research':{'total_rows':max(100,rows//10),'labeled':kind=='credit'}}


def test_dataset_missing_is_not_research_complete(tmp_path):
    result=research.run_all({}, tmp_path/'out',limit=0)
    assert result['research_complete'] is False
    assert all(result['datasets'][k]['status']=='MISSING' for k in ('retail','credit','cosmetics'))
    assert result['kafka_live_verified'] is False
    assert result['source_provenance_verified'] is False


def test_small_file_not_disguised_as_full_kaggle_dataset(tmp_path):
    files={}
    for kind in ('retail','credit','cosmetics'):
        path=tmp_path/(kind+'.csv');path.write_text('tiny',encoding='utf-8');files[kind]=path
    with patch.object(research,'run_one',side_effect=lambda kind,source,out,limit:make_evidence(kind,120)):
        result=research.run_all(files,tmp_path/'out',limit=0)
    assert result['research_complete'] is False
    assert all(v['status']=='PARTIAL' for v in result['datasets'].values())
    assert all('plausibility threshold' in v['warnings'][0] for v in result['datasets'].values())


def test_truncated_large_file_cannot_pass(tmp_path):
    files={}
    for kind in ('retail','credit','cosmetics'):
        path=tmp_path/(kind+'.csv');path.write_text('fake');files[kind]=path
    with patch.object(research,'run_one',side_effect=lambda kind,source,out,limit:make_evidence(kind,2_000_000,True)):
        report=research.run_all(files,tmp_path/'out',limit=200000)
    assert report['research_complete'] is False
    assert all(v['status']=='PARTIAL' for v in report['datasets'].values())


def test_full_file_plausibility_does_not_claim_authenticated_source(tmp_path):
    files={}
    for kind in ('retail','credit','cosmetics'):
        path=tmp_path/(kind+'.csv');path.write_text('fake');files[kind]=path
    with patch.object(research,'run_one',side_effect=lambda kind,source,out,limit:make_evidence(kind,2_000_000)):
        report=research.run_all(files,tmp_path/'out',limit=0)
    assert report['research_complete'] is False
    assert report['all_available_inputs_processed'] is True
    assert report['datasets']['cosmetics']['status']=='SCOPE_LIMITED'
    assert not report['source_provenance_verified']
    assert not report['kafka_live_verified']
    assert 'chưa xác minh nguồn' in (tmp_path/'out'/'RUN_STATUS.md').read_text(encoding='utf-8').lower()


def test_bad_limit_is_rejected(tmp_path):
    with pytest.raises(ValueError):research.run_all({},tmp_path/'out',limit=-5)


def test_adaptive_results_are_label_independent_when_scores_ignored():
    rng=np.random.default_rng(13)
    x=np.column_stack((rng.normal(2,0.7,150), rng.normal(2,0.7,150),
                       rng.normal(120000,3000,150),rng.integers(8,20,150),
                       rng.integers(1,4,150),rng.normal(120000,2000,150)))
    x[116:,2]+=100000
    a=research.adaptive_policy_experiment(x,labels=np.zeros(150,dtype=int))
    b=research.adaptive_policy_experiment(x,labels=np.ones(150,dtype=int))
    assert [v['update_count'] for v in a]==[v['update_count'] for v in b]
    assert [v['mean_flagged_rate'] for v in a]==[v['mean_flagged_rate'] for v in b]


def test_unlabeled_comparisons_keep_f1_missing(tmp_path):
    rng=np.random.default_rng(42)
    report=research.evaluate(rng.normal(size=(120,6)))
    assert all(row['f1'] is None for row in report['models'])
    assert all(row['mean_f1'] is None for row in report['adaptation_policies'])


def test_stale_runtime_snapshot_cannot_count_as_current_evidence(monkeypatch,tmp_path):
    import acceptance
    from types import SimpleNamespace
    file=tmp_path/'reports'/'desktop'/'PYTHON_RUNTIME.json'
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({'venv':'/tmp/temp-test-venv', 'launcher_python':'3.13',
                               'supported_python':'3.13-3.15'}))
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    data=acceptance.audit_python_runtime()
    assert data['launcher']['status']=='STALE_OR_FOREIGN_RUNTIME_RECORD'
    assert data['running_executable']==acceptance.sys.executable
