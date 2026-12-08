import numpy as np
import pandas as pd
import zipfile
import research
import dataset_manager as dm

def test_vectorized_features_match_historical_deque():
    rows=[]
    for i in range(100):
        rows.append(dict(customer=str(i%3),time=pd.Timestamp('2020-01-01',tz='UTC')+pd.Timedelta(seconds=(i//3)*12),qty=2.,unit=float(i+1),amount=float(2*(i+1))))
    rows.reverse()
    np.testing.assert_allclose(research._group_features(pd.DataFrame(rows)),research._rows_to_features(rows),rtol=1e-12)

def test_cap_exact_boundary(tmp_path):
    f=tmp_path/'test.csv'
    pd.DataFrame({'x':[1,2,3]}).to_csv(f,index=False)
    assert [(len(a),b) for a,b in research._read_capped([f],['x'],{},3,'utf-8')]==[(3,False)]
    assert [(len(a),b) for a,b in research._read_capped([f],['x'],{},2,'utf-8')]==[(2,True)]

def test_local_archive_import_and_reuse(tmp_path,monkeypatch):
    target=tmp_path/'target'/'data.csv'
    monkeypatch.setitem(dm.TARGETS,'retail',target)
    with zipfile.ZipFile(tmp_path/'Online Retail.zip','w') as z:
        z.writestr('data.csv','InvoiceNo,InvoiceDate,Quantity,UnitPrice,CustomerID\\n1,2020-01-01,1,1,2\\n'.replace('\\n','\n'))
    assert dm.import_local_archives(tmp_path)['retail']=='IMPORTED'
    assert dm.import_local_archives(tmp_path)['retail']=='EXISTING_VALID_HEADER'
