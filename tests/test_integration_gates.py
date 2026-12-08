import csv
import json
import pytest
import numpy as np
import pandas as pd
import acceptance
import dataset_manager as dm
import research
from strict_tests import validate_junit
from kafka_live_smoke import field


def test_latin1_online_retail_import_and_parse(tmp_path,monkeypatch):
    src=tmp_path/'original.csv'
    src.write_bytes('InvoiceNo,InvoiceDate,Quantity,UnitPrice,CustomerID,Description\n001,12/1/2010 08:26,2,10,123,Café\n'.encode('latin-1'))
    target=tmp_path/'dest'/'data.csv'
    monkeypatch.setitem(dm.TARGETS,'retail',target)
    assert dm.import_file(src,'retail')['valid_header']
    x,_,q=research.prepare_retail(target,limit=0)
    assert q['source_encoding']=='latin-1' and x.shape==(1,6) and x[0,2]==20


def test_credit_time_sorted_numerically_after_cleaning(tmp_path):
    path=tmp_path/'credit.csv'
    rows=[]
    for time in ['10','2','bad','1','-1']:
        rows.append({'Time':time,'Amount':1,'Class':0,**{f'V{i}':0 for i in range(1,29)}})
    pd.DataFrame(rows).to_csv(path,index=False)
    x,y,q=research.prepare_credit(path,limit=0)
    assert x[:,0].tolist()==[1,2,10] and len(y)==3 and q['raw_rows_read']==5


def test_empty_features_have_correct_dimension():
    assert research._rows_to_features([]).shape==(0,6)


@pytest.mark.parametrize('skipped,errors,failures,tests',[(1,0,0,4),(0,1,0,4),(0,0,1,4),(0,0,0,0)])
def test_strict_junit_rejects_incomplete(tmp_path,skipped,errors,failures,tests):
    p=tmp_path/'pytest.xml'
    p.write_text(f'<testsuites><testsuite tests="{tests}" skipped="{skipped}" errors="{errors}" failures="{failures}"/></testsuites>')
    with pytest.raises(RuntimeError):validate_junit(p)


def test_strict_junit_accepts_pass(tmp_path):
    p=tmp_path/'pytest.xml';p.write_text('<testsuites><testsuite tests="5" skipped="0" errors="0" failures="0"/></testsuites>')
    assert validate_junit(p)['tests']==5


def test_form_field_extraction():
    assert field('<input type="hidden" name="csrf" value="abc">','csrf')=='abc'
    with pytest.raises(RuntimeError):field('<p>missing</p>','csrf')


def test_research_acceptance_rejects_optimistic_summary(tmp_path,monkeypatch):
    data=tmp_path/'dataset.csv';data.write_text('test',encoding='utf8')
    monkeypatch.setattr(acceptance,'DATA_PATHS',{k:data for k in acceptance.DATASETS})
    monkeypatch.setattr(acceptance,'ROOT',tmp_path)
    folder=tmp_path/'reports/research';folder.mkdir(parents=True)
    (folder/'RUN_STATUS.json').write_text(json.dumps({'research_complete':False,'datasets':{
      k:{'status':'PROCESSED','input_sha256':acceptance.sha256(data),'truncated':False} for k in acceptance.DATASETS}}))
    assert acceptance.audit_research()['status']=='INCOMPLETE'


def test_three_schema_synthetic_benchmark_end_to_end(tmp_path):

    rng=np.random.default_rng(12)
    n=180
    times=pd.date_range('2019-10-01',periods=n,freq='min')
    retail=tmp_path/'retail.csv';credit=tmp_path/'credit.csv';cosmetics=tmp_path/'cosmetics.csv'
    pd.DataFrame({'InvoiceNo':np.arange(n),'InvoiceDate':times,'Quantity':rng.integers(1,5,n),'UnitPrice':rng.uniform(1,100,n),'CustomerID':np.arange(n)%10}).to_csv(retail,index=False)
    pd.DataFrame({'Time':np.arange(n)*60,'Amount':rng.uniform(1,100,n),'Class':(np.arange(n)%15==0).astype(int),**{f'V{i}':rng.normal(size=n) for i in range(1,29)}}).to_csv(credit,index=False)
    pd.DataFrame({'event_time':times,'event_type':'purchase','user_id':np.arange(n)%10,'user_session':np.arange(n),'price':rng.uniform(1,100,n)}).to_csv(cosmetics,index=False)
    report=research.run_all({'retail':retail,'credit':credit,'cosmetics':cosmetics},tmp_path/'out',limit=0)
    assert not report['research_complete']
    for kind in ('retail','credit','cosmetics'):
        assert report['datasets'][kind]['status']=='PARTIAL'
        evidence=json.loads((tmp_path/'out'/kind/'evidence.json').read_text())
        assert len(evidence['research']['models'])==3
        assert evidence['research']['labeled']==(kind=='credit')


def test_cosmetics_five_month_sources_and_hash(tmp_path):
    import hashlib
    for i,name in enumerate(dm.COSMETICS_MONTHS):
        p=tmp_path/name
        p.write_text('event_time,event_type,user_id,user_session,price\n'+f'2019-10-01 00:00:0{i},purchase,1,s,10\n')
    assert dm.source_path('cosmetics',tmp_path/'2019-Oct.csv')==tmp_path
    x,labels,q=research.prepare_cosmetics(tmp_path,limit=0)
    assert q['source_scope']=='FIVE_COSMETICS_MONTHS' and len(x)==5
    assert q['raw_rows_read']==5 and labels is None
    first=dm.source_digest(tmp_path)
    (tmp_path/dm.COSMETICS_MONTHS[-1]).write_text('changed')
    assert dm.source_digest(tmp_path)!=first


def test_cosmetics_month_import_from_zip(tmp_path,monkeypatch):
    import zipfile
    target=tmp_path/'output'/'2019-Oct.csv'
    monkeypatch.setitem(dm.TARGETS,'cosmetics',target)
    archive=tmp_path/'all.zip'
    with zipfile.ZipFile(archive,'w') as z:
        for name in dm.COSMETICS_MONTHS:
            z.writestr(name,'event_time,event_type,user_id,user_session,price\n2019-10-01,purchase,1,a,10\n')
    for name in dm.COSMETICS_MONTHS:
        assert dm.import_file(archive,'cosmetics',month=name)['valid_header']
    assert dm.source_path('cosmetics',target)==target.parent
