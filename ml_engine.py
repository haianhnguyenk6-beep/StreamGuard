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


def build_tail_profile(x):
    """Capture training support bounds where tree splits saturate outside [min, max]."""
    import numpy as np
    arr=np.asarray(x,dtype=float)
    lx=np.log1p(np.maximum(arr,0.0))
    ratio=lx[:,2]-lx[:,5]
    return {
        'raw_min':arr.min(axis=0).tolist(),
        'raw_max':arr.max(axis=0).tolist(),
        'raw_scale':np.maximum(arr.std(axis=0),[0.5,10000.0,25000.0,2.0,0.5,25000.0]).tolist(),
        'log_min':lx.min(axis=0).tolist(),
        'log_max':lx.max(axis=0).tolist(),
        'log_scale':np.maximum(lx.std(axis=0),[0.25,0.35,0.45,0.25,0.25,0.45]).tolist(),
        'ratio_max':float(np.max(ratio)),
        'ratio_scale':float(max(float(np.std(ratio)),0.35)),
    }


def _tail_penalty(raw_vec, z_vec, payload):
    """Penalize extreme out-of-support tails where Isolation Forest splits stop."""
    import numpy as np
    v=np.asarray(raw_vec[0],dtype=float)
    z=np.asarray(z_vec[0],dtype=float)
    prof=payload.get('tail_profile')
    if not isinstance(prof,dict):
        tail=0.0
        for val in np.abs(z):
            if val>6.0:
                excess=float(val-6.0)
                tail+=0.15*math.log1p(excess)+0.04*min(excess,20.0)
        mean=getattr(payload.get('scaler'),'mean_',None)
        if mean is not None and len(mean)>1 and float(mean[1])>=10000.0 and float(v[1])<=0.0:
            tail+=0.45
        return tail
    lv=np.log1p(np.maximum(v,0.0))
    rmin=np.asarray(prof['raw_min'],dtype=float)
    rmax=np.asarray(prof['raw_max'],dtype=float)
    rscale=np.maximum(np.asarray(prof['raw_scale'],dtype=float),1e-6)
    lmin=np.asarray(prof['log_min'],dtype=float)
    lmax=np.asarray(prof['log_max'],dtype=float)
    lscale=np.maximum(np.asarray(prof['log_scale'],dtype=float),1e-6)
    raw_out=(np.maximum(0.0,v-rmax)+np.maximum(0.0,rmin-v))/rscale
    log_out=(np.maximum(0.0,lv-lmax)+np.maximum(0.0,lmin-lv))/lscale
    tail=0.0
    for idx in (0,1,2,5):
        eff=float(max(log_out[idx],min(raw_out[idx],25.0)*0.45))
        if eff>2.2:
            diff=eff-2.2
            tail+=0.14*math.log1p(diff)+0.035*min(diff,20.0)
    for idx in (3,4):
        eff=float(raw_out[idx])
        if eff>2.0:
            diff=eff-2.0
            tail+=0.12*math.log1p(diff)+0.04*min(diff,20.0)
    ratio_scale=max(float(prof.get('ratio_scale',0.35)),0.35)
    ratio_out=max(0.0,float((lv[2]-lv[5])-float(prof.get('ratio_max',0.3))))/ratio_scale
    if ratio_out>4.0:
        diff=ratio_out-4.0
        tail+=0.14*math.log1p(diff)+0.035*min(diff,20.0)
    return tail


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
             'reference_amounts':x[:,2].tolist()[-500:],'tail_profile':build_tail_profile(x),
             'origin':'synthetic_demo' if 'synthetic' in str(csv_path).lower() else 'local_vnd_training'}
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
        raw=vector(tx)
    except ImportError:
        return {'status':'unscored','score':None,'model_source':'missing_ml_libs'}
    if tuple(payload.get('features',()))!=FEATURES or payload.get('currency')!='VND':
        raise RuntimeError('Model feature/currency mismatch')
    x=payload['scaler'].transform(raw)
    decision=float(payload['model'].decision_function(x)[0])-_tail_penalty(raw,x,payload)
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
