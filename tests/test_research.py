import csv
import json
import numpy as np
import pandas as pd
import pytest
from pathlib import Path
import research


def test_psi_no_drift():
    a=np.linspace(1,100,100)
    assert research.psi(a,a)<.001


def test_psi_large_shift():
    a=np.linspace(1,100,100);b=np.linspace(1000,2000,100)
    assert research.psi(a,b)>1


def test_cosmetics_same_second_is_one_estimated_group(tmp_path):
    path=tmp_path/'cosmetics.csv'
    data=[{'event_time':'2026-01-01 10:00:00','event_type':'purchase','user_id':12,'user_session':'a','price':10} for i in range(5)]
    data.append({'event_time':'2026-01-01 10:00:02','event_type':'view','user_id':12,'user_session':'a','price':10})
    data.append({'event_time':'2026-01-01 10:00:15','event_type':'purchase','user_id':12,'user_session':'a','price':20})
    pd.DataFrame(data).to_csv(path,index=False)
    x,label,quality=research.prepare_cosmetics(path)
    assert quality['purchase_events']==6
    assert quality['estimated_purchase_groups']==2
    assert len(x)==2
    assert x[0,0]==5
    assert x[1,4]==2
    assert quality['velocity_proxy_hits']==0


def test_retail_same_invoice_is_one_transaction(tmp_path):
    path=tmp_path/'retail.csv'
    pd.DataFrame([
        {'InvoiceNo':'100','InvoiceDate':'12/1/2010 08:26','Quantity':2,'UnitPrice':10,'CustomerID':123},
        {'InvoiceNo':'100','InvoiceDate':'12/1/2010 08:26','Quantity':3,'UnitPrice':12,'CustomerID':123},
        {'InvoiceNo':'101','InvoiceDate':'12/1/2010 08:50','Quantity':1,'UnitPrice':30,'CustomerID':123},
        {'InvoiceNo':'C102','InvoiceDate':'12/1/2010 08:55','Quantity':1,'UnitPrice':99,'CustomerID':123},
    ]).to_csv(path,index=False)
    x,label,quality=research.prepare_retail(path)
    assert label is None
    assert quality['grouped_invoices']==2
    assert np.isclose(x[0,2],56)
    assert x[0,4]==1 and x[1,4]==1


def test_credit_has_labels_and_no_customer_id(tmp_path):
    row={'Time':1,'Amount':123,'Class':1}
    row.update({'V'+str(i):0.2 for i in range(1,29)})
    path=tmp_path/'cc.csv';pd.DataFrame([row]).to_csv(path,index=False)
    x,y,quality=research.prepare_credit(path)
    assert x.shape==(1,30)
    assert y.tolist()==[1]
    assert quality['customer_id_available'] is False


def test_unlabeled_precision_is_not_fabricated():
    rng=np.random.default_rng(42);x=rng.normal(size=(125,6))
    report=research.evaluate(x,None)
    assert report['labeled'] is False
    assert all(r['f1'] is None for r in report['models'])
    assert all(p['mean_f1'] is None for p in report['adaptation_policies'])


def test_labeled_metrics_are_calculated():
    rng=np.random.default_rng(42)
    x=rng.normal(size=(130,6))
    y=np.array([1 if i%11==0 else 0 for i in range(130)])
    report=research.evaluate(x,y)
    assert report['labeled'] is True
    assert all(0<=r['f1']<=1 for r in report['models'])


def test_missing_datasets_cannot_be_marked_complete(tmp_path):
    result=research.run_all({'retail':tmp_path/'missing_a.csv','credit':tmp_path/'missing_b.csv','cosmetics':tmp_path/'missing_c.csv'},tmp_path/'output')
    assert result['research_complete'] is False
    assert all(v['status']=='MISSING' for v in result['datasets'].values())
    assert 'MISSING' in (tmp_path/'output'/'RUN_STATUS.md').read_text(encoding='utf-8')


def test_research_sha256_stable(tmp_path):
    path=tmp_path/'x.csv';path.write_bytes(b'abc')
    assert research.fingerprint(path)=='ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'


def test_unlabeled_or_zero_fraud_test_window_has_no_fake_f1():
    rng=np.random.default_rng(121)
    x=rng.normal(size=(180,30))
    labels=np.zeros(len(x),dtype=int)
    result=research.evaluate(x,labels)
    assert result['test_positive_count']==0
    assert all(item['f1'] is None and item['recall'] is None for item in result['models'])


def test_cosmetics_source_is_explicitly_limited_to_one_month(tmp_path):
    src=tmp_path/'2019-Oct.csv'
    pd.DataFrame([{
        'event_time':f'2019-10-{(i%27)+1:02d} 10:00:00','event_type':'purchase',
        'user_id':f'user-{i}','user_session':'visit','price':12.0
    } for i in range(120)]).to_csv(src,index=False)
    x,labels,quality=research.prepare_cosmetics(src,limit=0)
    assert len(x)==120
    assert quality['source_scope']=='ONE_COSMETICS_MONTH_ONLY'
