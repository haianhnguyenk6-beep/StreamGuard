import sys,json,time
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
from research import prepare_credit
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.svm import OneClassSVM
from sklearn.metrics import confusion_matrix,precision_recall_fscore_support
p=ROOT;x,y,_=prepare_credit(p/'data/kaggle/creditcard/creditcard.csv',limit=0)
pivot=int(len(x)*.7);results=[]
for mode in ['with_absolute_time','without_absolute_time']:
    v=x if mode=='with_absolute_time' else x[:,1:]
    train=v[:pivot][y[:pivot]==0][:2500];test=v[pivot:];truth=y[pivot:]
    scale=StandardScaler().fit(train);a=scale.transform(train);b=scale.transform(test)
    for name,model in [('Isolation Forest',IsolationForest(n_estimators=130,contamination=.03,random_state=42,n_jobs=1)),('Local Outlier Factor',LocalOutlierFactor(n_neighbors=20,contamination=.03,novelty=True,n_jobs=1)),('One-Class SVM',OneClassSVM(nu=.03,kernel='rbf',gamma='scale'))]:
        model.fit(a);pred=(model.predict(b)==-1).astype(int)
        tn,fp,fn,tp=confusion_matrix(truth,pred,labels=[0,1]).ravel()
        pre,rec,f1,_=precision_recall_fscore_support(truth,pred,average='binary',zero_division=0)
        results.append(dict(mode=mode,model=name,fit_rows=len(a),test_rows=len(b),positives=int(sum(truth)),precision=float(pre),recall=float(rec),f1=float(f1),fpr=float(fp/(fp+tn)),flagged_rate=float(pred.mean()),tp=int(tp),fp=int(fp),tn=int(tn),fn=int(fn)))
        print(results[-1],flush=True)
(p/'reports/research/credit').mkdir(parents=True,exist_ok=True)
(p/'reports/research/credit/full_holdout_sensitivity.json').write_text(json.dumps({'method':'Supplementary exploratory static full chronological 30% holdout; original earliest 2500 normal fit; Time removed in second condition; not used for selecting validated model','results':results},indent=2))
