"""Chronological full-holdout credit-card adaptation experiment.
Offline research only; no credit-card model is deployed to VND shop.
"""
import argparse, csv, json, time
from pathlib import Path
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import confusion_matrix
from research import prepare_credit, psi, fingerprint

QUANTILES=(.001,.0025,.005,.01,.02,.03,.05)
WINDOW=4000
MAX_FIT=2500
SEED=42

def metrics(y,pred):
    tn,fp,fn,tp=map(int,confusion_matrix(y,pred,labels=[0,1]).ravel())
    return dict(tp=tp,fp=fp,tn=tn,fn=fn,precision=tp/(tp+fp) if tp+fp else 0.,
                recall=tp/(tp+fn) if tp+fn else None,
                f1=2*tp/(2*tp+fp+fn) if tp+fn else None,
                fpr=fp/(fp+tn) if fp+tn else None,flagged_rate=(tp+fp)/len(y))

def fit(raw):
    model=IsolationForest(n_estimators=100,random_state=SEED,n_jobs=1,contamination="auto")
    model.fit(raw)
    return model, model.score_samples(raw)

def threshold(scores,quantile):
    return float(np.quantile(scores,quantile))

def sample_history(raw,cap=MAX_FIT):

    if len(raw)<=cap:return raw.copy()
    return raw[np.linspace(0,len(raw)-1,cap,dtype=int)].copy()

def drift_score(reference, future):
    values=[psi(reference[:,j],future[:,j]) for j in range(reference.shape[1])]
    finite=[v for v in values if v is not None and np.isfinite(v)]

    return float(np.quantile(finite,.75)) if finite else None

def experiment(x,y,window=WINDOW):

    x=np.asarray(x,dtype=float)[:,1:]; y=np.asarray(y,dtype=int)
    if len(x)<500 or len(x)!=len(y) or window<100 or not np.isfinite(x).all() or not np.isin(y,[0,1]).all():
        raise ValueError("Invalid chronological input or window")
    a=int(.55*len(x)); b=int(.70*len(x))
    raw=sample_history(x[:a][y[:a]==0])
    if len(raw)<80 or not np.any(y[a:b]==1) or not np.any(y[a:b]==0):
        raise ValueError("Insufficient normal fit or validation class diversity")
    initial, train_scores=fit(raw)
    val_scores=initial.score_samples(x[a:b])
    candidates=[]
    for q in QUANTILES:
        m=metrics(y[a:b],val_scores<threshold(train_scores,q))
        candidates.append(dict(quantile=q,**m))

    best=max(candidates,key=lambda m:(m["f1"],-m["fpr"],-m["quantile"]))
    q=best["quantile"]
    results=[]; details=[]
    for policy in ("Fixed default 3%","Fixed calibrated","Periodic calibrated","Drift-triggered calibrated","Guarded drift calibrated"):
        active=initial; scores=train_scores; baseline=raw.copy(); updates=0; flags=0; model_seconds=0.
        pending=[]; preds=[]; offset=0; rejected=0
        active_q=.03 if policy=="Fixed default 3%" else q
        for start in range(b,len(x),window):
            stop=min(len(x),start+window); current=x[start:stop]
            begin=time.perf_counter()
            score=active.score_samples(current); cut=threshold(scores,active_q)
            pred=(score<cut).astype(int)
            model_seconds+=time.perf_counter()-begin
            preds.append(pred)
            drift=drift_score(baseline,current) if len(current)>=100 else None
            flag=drift is not None and drift>=.20
            flags+=int(flag)


            approved=current[score>=np.median(scores)]
            pending.append(approved)
            pending=pending[-3:]
            due=(policy=="Periodic calibrated" and (offset+1)%3==0) or (policy in ("Drift-triggered calibrated","Guarded drift calibrated") and flag)
            updated=False; rejected_update=False

            if due and stop<len(x):
                recent=np.concatenate(pending,axis=0)
                if len(recent)>=100:

                    anchor=sample_history(raw,MAX_FIT//4)
                    fresh=sample_history(recent,MAX_FIT-len(anchor))
                    candidate_baseline=np.concatenate((anchor,fresh))
                    candidate,candidate_scores=fit(candidate_baseline)
                    accept=True
                    if policy=="Guarded drift calibrated":

                        validation_prediction=candidate.score_samples(x[a:b])<threshold(candidate_scores,q)
                        candidate_metrics=metrics(y[a:b],validation_prediction)
                        accept=(candidate_metrics["f1"]>=best["f1"] and
                                candidate_metrics["fpr"]<=best["fpr"]+.002)
                    if accept:
                        baseline=candidate_baseline; active=candidate; scores=candidate_scores
                        updates+=1;updated=True
                    else:
                        rejected+=1;rejected_update=True
                    pending=[]
            details.append(dict(policy=policy,window=offset+1,start_row=start,stop_row=stop,
                                psi_p75=drift,drift_flag=flag,updated_after_scoring=updated,rejected_update=rejected_update,
                                **metrics(y[start:stop],pred)))
            offset+=1
        pred=np.concatenate(preds); truth=y[b:]
        results.append(dict(policy=policy,quantile=active_q,fit_rows=len(raw),test_rows=len(truth),
                            updates=updates,rejected_updates=rejected,drift_flags=flags,predict_seconds=model_seconds,
                            **metrics(truth,pred)))
    return dict(protocol="55% fit, 15% labeled validation (threshold F1 selection), 30% untouched during fitting/calibration; all holdout windows scored before update; Time excluded; normal-only initial fit; predicted high-confidence normals only for update; all policies share identical initial model. Guarded policy is an additional exploratory test after observing the unguarded result; only accepts candidates with historical validation F1 >= initial F1 and FPR <= initial FPR + 0.002. Exploratory protocol because same dataset was previously inspected; independent validation required.",
                fit_end=a,validation_end=b,validation_positives=int(y[a:b].sum()),test_positives=int(y[b:].sum()),
                window=window,threshold_candidates=candidates,selected_quantile=q,results=results,windows=details)

def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--credit",default="data/kaggle/creditcard/creditcard.csv")
    parser.add_argument("--out",default="reports/research/adaptive_full")
    args=parser.parse_args(argv)
    path=Path(args.credit)
    x,y,quality=prepare_credit(path,limit=0)
    result=experiment(x,y)
    result.update(source_sha256=fingerprint(path),data_quality=quality,source_provenance="user_provided_unverified")
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    (out/"evidence.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf-8")
    for key in ("results","windows","threshold_candidates"):
        with (out/(key+".csv")).open("w",newline="",encoding="utf-8-sig") as f:
            rows=result[key];w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(json.dumps(result["results"],indent=2))
if __name__=="__main__":main()
