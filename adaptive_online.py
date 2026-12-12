"""Conservative automatic concept-drift adaptation on REAL site transactions.

Admin has NO training endpoint. Only previously scored NORMAL VND events may enter
retraining. The prediction of the current event is persisted before adaptation.
Only actual PSI-based changes are recorded in model_updates.
"""
import os
import time
import threading
from pathlib import Path
import numpy as np
from storage import session
from ml_engine import FEATURES,MODEL_PATH,build_tail_profile

_LOCK=threading.Lock()
MIN_TRAIN=80
CHECK_EVERY=20
PSI_THRESHOLD=float(os.getenv('STREAMGUARD_PSI_THRESHOLD','0.25'))


def psi(a,b):
    a=np.asarray(a,dtype=float);b=np.asarray(b,dtype=float)
    if len(a)<10 or len(b)<10:return None
    cut=np.unique(np.quantile(a,np.linspace(0,1,11)))
    if len(cut)==1:
        center=float(cut[0]);eps=max(abs(center),1.0)*1e-6
        cut=np.array([-np.inf,center-eps,center+eps,np.inf])
    elif len(cut)==2:
        cut=np.array([-np.inf,float(np.mean(cut)),np.inf])
    else:
        cut[0]=-np.inf;cut[-1]=np.inf
    x=np.maximum(np.histogram(a,cut)[0]/len(a),1e-6)
    y=np.maximum(np.histogram(b,cut)[0]/len(b),1e-6)
    return float(np.sum((x-y)*np.log(x/y)))


def maybe_retrain():
    if os.getenv('STREAMGUARD_ADAPTIVE','1')!='1' or not MODEL_PATH.exists():return {'status':'disabled_or_untrained'}
    if not _LOCK.acquire(blocking=False):return {'status':'busy'}
    try:
        import joblib
        from sklearn.ensemble import IsolationForest
        from sklearn.preprocessing import StandardScaler
        with session() as db:
            total=db.execute("SELECT COUNT(*) FROM transactions WHERE status='normal' AND model_source LIKE 'isolation_forest%'").fetchone()[0]
            if total<MIN_TRAIN or total%CHECK_EVERY!=0:return {'status':'not_due','normal_records':total}
            records=db.execute('''SELECT quantity,unit_price_avg,amount,transaction_hour,frequency,customer_avg_amount
                FROM transactions WHERE status='normal' AND model_source LIKE 'isolation_forest%'
                ORDER BY occurred_ns DESC LIMIT 240''').fetchall()
        x=np.asarray([[float(r[k]) for k in FEATURES] for r in reversed(records)])
        if len(x)<MIN_TRAIN:return {'status':'insufficient'}

        current=joblib.load(MODEL_PATH)
        ref=np.asarray(current.get('reference_amounts',[]),dtype=float)
        if len(ref)<20:return {'status':'missing_reference'}
        drift=psi(ref,x[-min(60,len(x)):,2])
        if drift is None or drift<PSI_THRESHOLD:return {'status':'stable','psi':drift}
        scaler=StandardScaler().fit(x)
        model=IsolationForest(n_estimators=150,random_state=42,contamination=.03,n_jobs=1).fit(scaler.transform(x))



        demo_origin=current.get('origin') in ('synthetic_demo','adaptive_synthetic_demo')
        result={**current,'model':model,'scaler':scaler,'trained_rows':len(x),
                'reference_amounts':x[:,2].tolist(),
                'tail_profile':build_tail_profile(x),
                'origin':'adaptive_synthetic_demo' if demo_origin else 'automatic_retrain'}
        tmp=MODEL_PATH.with_name(MODEL_PATH.name+'.partial')
        try:
            joblib.dump(result,tmp)
            os.replace(tmp,MODEL_PATH)
        finally:
            if tmp.exists():tmp.unlink()
        with session() as db:
            db.execute('''INSERT INTO model_updates(created_ns,trigger,psi_amount,normal_records,model_file,notes)
                         VALUES(?,?,?,?,?,?)''',(time.time_ns(),'PSI amount drift',float(drift),len(x),str(MODEL_PATH),
                         'Past normal transactions only; prediction already committed before retrain.'))
        return {'status':'updated','psi':drift,'rows':len(x)}
    finally:_LOCK.release()
