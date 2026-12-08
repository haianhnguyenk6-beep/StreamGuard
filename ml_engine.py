"""Unsupervised anomaly detection and a fair, reproducible comparison CLI."""
from __future__ import annotations
import json
import math
import os
import time
from pathlib import Path
from storage import ROOT

FEATURES=('quantity','unit_price_avg','amount','transaction_hour','frequency','customer_avg_amount')
MODEL_PATH=Path(os.environ.get('STREAMGUARD_MODEL',str(ROOT/'models'/'shop_isolation_forest.joblib')))


def vector(tx):
    import numpy as np
    return np.asarray([[float(tx[k]) for k in FEATURES]],dtype=float)


def _libs():
    from sklearn.ensemble import IsolationForest
    from sklearn.neighbors import LocalOutlierFactor
    from sklearn.svm import OneClassSVM
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import precision_recall_fscore_support,confusion_matrix
    import joblib
    return IsolationForest,LocalOutlierFactor,OneClassSVM,StandardScaler,precision_recall_fscore_support,confusion_matrix,joblib


def train_site_model(csv_path, output=None):
    """CLI-only training: local shop-domain data in VND; never from Admin UI."""
    import pandas as pd
    import numpy as np
    IsolationForest,_,_,StandardScaler,_,_,joblib=_libs()
    frame=pd.read_csv(csv_path)
    missing=set(FEATURES)-set(frame.columns)
    if missing:raise ValueError('Missing feature columns: '+', '.join(sorted(missing)))
    x=frame[list(FEATURES)].apply(pd.to_numeric,errors='coerce').replace([np.inf,-np.inf],np.nan).dropna().to_numpy(dtype=float)
    if len(x)<60:raise ValueError('Need >=60 usable transactions for fitting the model')
    scaler=StandardScaler().fit(x)
    model=IsolationForest(contamination=0.03,n_estimators=150,random_state=42).fit(scaler.transform(x))
    output=Path(output or MODEL_PATH);output.parent.mkdir(parents=True,exist_ok=True)
    payload={'model':model,'scaler':scaler,'features':FEATURES,'trained_rows':len(x),'currency':'VND',
             'reference_amounts':x[:,2].tolist()[-500:],'origin':'synthetic_demo' if 'synthetic' in str(csv_path).lower() else 'local_vnd_training'}
    temp=output.with_name(output.name+'.partial')
    try:
        joblib.dump(payload,temp)
        os.replace(temp,output)
    finally:
        if temp.exists():temp.unlink()
    return {'trained_rows':len(x),'model_file':str(output),'currency':'VND'}


def predict(tx):
    """Return raw decision score, NOT fraud probability. Missing model -> unscored."""
    if not MODEL_PATH.exists():return {'status':'unscored','score':None,'model_source':'not_trained'}
    try:
        *_,joblib=_libs()
        payload=joblib.load(MODEL_PATH)
    except ImportError:
        return {'status':'unscored','score':None,'model_source':'missing_ml_libs'}
    if tuple(payload.get('features',()))!=FEATURES or payload.get('currency')!='VND':
        raise RuntimeError('Model feature/currency mismatch')
    x=payload['scaler'].transform(vector(tx))
    decision=float(payload['model'].decision_function(x)[0])
    if not math.isfinite(decision):raise RuntimeError('Non-finite model score')
    return {'status':'anomaly' if decision<0 else 'normal','score':decision,
            'model_source':'isolation_forest_demo' if payload.get('origin') in ('synthetic_demo','adaptive_synthetic_demo') else 'isolation_forest'}


def model_readiness():
    """Validate the local artifact and execute a real finite prediction."""
    *_,joblib=_libs()
    payload=joblib.load(MODEL_PATH)
    result=predict(dict(zip(FEATURES,(1,150000,150000,12,1,150000))))
    if result['score'] is None or not math.isfinite(result['score']):
        raise RuntimeError('Model cannot produce a finite score')
    if payload.get('origin') in ('synthetic_demo','adaptive_synthetic_demo'):
        return 'READY_SYNTHETIC_BASELINE'
    return 'READY_EXISTING_LOCAL_MODEL_PROVENANCE_NOT_VERIFIED'


def compare_models(csv_path, out_dir, label_col='label'):
    """Train/test split chronological on SAME features; labels used solely for scoring.

    Input CSV requires six FEATURE columns and optional binary labels. No labels ->
    unsupervised anomaly rates, never fabricated Precision/Recall/F1.
    """
    import csv
    import pandas as pd
    import numpy as np
    from sklearn.preprocessing import StandardScaler
    from sklearn.ensemble import IsolationForest
    from sklearn.neighbors import LocalOutlierFactor
    from sklearn.svm import OneClassSVM
    from sklearn.metrics import precision_recall_fscore_support,confusion_matrix
    df=pd.read_csv(csv_path)
    if set(FEATURES)-set(df.columns):raise ValueError('Missing six transaction feature columns')
    if 'timestamp' in df:df=df.sort_values('timestamp',kind='stable')
    columns=list(FEATURES)
    for c in columns:df[c]=pd.to_numeric(df[c],errors='coerce')
    df=df.replace([np.inf,-np.inf],np.nan).dropna(subset=columns)
    if len(df)<80:raise ValueError('Need at least 80 valid rows')

    if len(df)>15000:df=df.iloc[:15000].copy()
    pivot=max(60,int(len(df)*0.7));train=df.iloc[:pivot];test=df.iloc[pivot:]
    x_train=train[columns].to_numpy();x_test=test[columns].to_numpy()
    scaler=StandardScaler().fit(x_train);a=scaler.transform(x_train);b=scaler.transform(x_test)
    algorithms={
        'Isolation Forest':IsolationForest(n_estimators=150,contamination=.03,random_state=42),
        'Local Outlier Factor':LocalOutlierFactor(n_neighbors=min(20,len(a)-1),contamination=.03,novelty=True),
        'One-Class SVM':OneClassSVM(kernel='rbf',nu=.03,gamma='scale')}
    labeled=label_col in test.columns and test[label_col].notna().all() and set(test[label_col].unique()).issubset({0,1})
    truth=test[label_col].astype(int).to_numpy() if labeled else None
    result=[]
    for name,model in algorithms.items():
        start=time.perf_counter();model.fit(a);fit_ms=round((time.perf_counter()-start)*1000,3)
        start=time.perf_counter();pred=(model.predict(b)==-1).astype(int);predict_ms=round((time.perf_counter()-start)*1000,3)
        row={'algorithm':name,'train_rows':len(a),'test_rows':len(b),
             'fit_ms':fit_ms,'predict_ms':predict_ms,'anomaly_rate':round(float(pred.mean()),6),
             'precision':None,'recall':None,'f1':None,'fpr':None}
        if labeled:
            prec,rec,f1,_=precision_recall_fscore_support(truth,pred,average='binary',zero_division=0)
            tn,fp,fn,tp=confusion_matrix(truth,pred,labels=[0,1]).ravel()
            row.update(precision=round(float(prec),5) if tp+fn else None,
                       recall=round(float(rec),5) if tp+fn else None,
                       f1=round(float(f1),5) if tp+fn else None,
                       fpr=round(float(fp/(fp+tn)),5) if fp+tn else None,tp=int(tp),fp=int(fp),tn=int(tn),fn=int(fn))
        result.append(row)
    folder=Path(out_dir);folder.mkdir(parents=True,exist_ok=True)
    (folder/'comparison.json').write_text(json.dumps({'source':str(csv_path),'labeled':bool(labeled),'feature_columns':columns,'sample_cap':15000,'results':result},ensure_ascii=False,indent=2),encoding='utf-8')
    with (folder/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
    return result
