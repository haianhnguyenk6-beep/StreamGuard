"""Pre-registered external IEEE-CIS holdout comparison, not a deployment model.

Acquire train_transaction.csv from the official competition after accepting its
rules. Do not commit the data. No test labels are passed into prequential().
The masked source features' point-in-time availability is not independently
verified; results are retrospective, not proof of production performance.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from adaptive_full_benchmark import metrics
from controlled_drift import prequential
from research import fingerprint

FEATURES = ("TransactionAmt",) + tuple(f"C{i}" for i in range(1,15)) + tuple(f"D{i}" for i in range(1,16))
WINDOW = 4000
FPR_MARGIN = .002
SOURCE = "https://www.kaggle.com/competitions/ieee-fraud-detection/data"


def prepare(frame):
    cols = ["TransactionID", "TransactionDT", "isFraud", *FEATURES]
    if not set(cols).issubset(frame.columns):
        raise ValueError("Missing required IEEE-CIS columns")
    frame = frame.loc[:, cols].apply(pd.to_numeric, errors="raise")
    keys = frame[["TransactionID", "TransactionDT", "isFraud"]].to_numpy()
    if not np.isfinite(keys).all() or frame.TransactionID.duplicated().any() or not frame.isFraud.isin([0,1]).all():
        raise ValueError("Invalid transaction IDs, timestamps or binary labels")
    frame = frame.sort_values(["TransactionDT","TransactionID"])
    y = frame.isFraud.to_numpy(dtype=int)
    t = frame.TransactionDT.to_numpy()
    n = len(frame)
    if n < 500:
        raise ValueError("Insufficient transactions")
    a = int(np.searchsorted(t,t[int(.55*n)],side="left"))
    b = int(np.searchsorted(t,t[int(.70*n)],side="left"))
    if min(a,b-a,n-b) < 100 or any(len(np.unique(z)) != 2 for z in (y[a:b],y[b:])):
        raise ValueError("Insufficient chronological partitions or label diversity")
    x = frame.loc[:,list(FEATURES)].to_numpy(dtype=float,copy=True)
    x[~np.isfinite(x)] = np.nan
    normal = x[:a][y[:a]==0]
    if len(normal) < 100:
        raise ValueError("Insufficient normal training samples")
    keep = np.isfinite(normal).any(axis=0)
    if not keep.any():
        raise ValueError("No valid training features")
    med = np.nanmedian(normal[:,keep],axis=0)
    x = x[:,keep]
    missing = np.isnan(x).sum(axis=0)
    x = np.where(np.isnan(x),med,x)
    info = {"rows":n,"fit_end":a,"validation_end":b,
            "partition_rows":[a,b-a,n-b],
            "partition_positives":[int(z.sum()) for z in (y[:a],y[a:b],y[b:])],
            "boundary_times":[float(t[a]),float(t[b])],
            "features":[f for f,k in zip(FEATURES,keep) if k],
            "missing_counts":missing.tolist(),
            "imputation":"normal training rows only"}
    return x,y,a,b,info


def paired_block_interval(y,fixed,adaptive,window=WINDOW):
    # Resample paired contiguous score blocks, not individual transactions.
    def counts(pred):
        rows=[]
        for i in range(0,len(y),window):
            m=metrics(y[i:i+window],pred[i:i+window])
            rows.append([m[k] for k in ("tp","fp","fn","tn")])
        return np.asarray(rows,dtype=float)
    f,a=counts(fixed),counts(adaptive)
    if len(f)<10:
        return None
    rng=np.random.default_rng(20261210)
    ix=rng.integers(0,len(f),size=(5000,len(f)))
    def scores(rows):
        tp,fp,fn,tn=rows[ix].sum(axis=1).T
        return (np.divide(2*tp,2*tp+fp+fn,out=np.zeros_like(tp),where=(2*tp+fp+fn)>0),
                np.divide(fp,fp+tn,out=np.zeros_like(fp),where=(fp+tn)>0),
                (tp+fn>0)&(fp+tn>0))
    ff,fr,fok=scores(f); af,ar,aok=scores(a)
    ok=fok&aok
    if ok.sum()<4750:
        return None
    return {"f1_difference_95pct":np.quantile((af-ff)[ok],[.025,.975]).tolist(),
            "fpr_difference_95pct":np.quantile((ar-fr)[ok],[.025,.975]).tolist(),
            "blocks":len(f),"valid_bootstrap_draws":int(ok.sum())}


def compare(frame):
    x,y,a,b,info=prepare(frame)
    fixed,adaptive,trace,q=prequential(x[:a][y[:a]==0],x[a:b],y[a:b],x[b:],WINDOW)
    fm,am=metrics(y[b:],fixed),metrics(y[b:],adaptive)
    interval=paired_block_interval(y[b:],fixed,adaptive)
    updates=sum(bool(t["updated_after_prediction"]) for t in trace)
    supported=bool(interval and updates and interval["f1_difference_95pct"][0]>0
                   and interval["fpr_difference_95pct"][1]<=FPR_MARGIN)
    return {"protocol":"IEEE-CIS external retrospective chronological holdout; normal-only fit, 55/15/30 target split; training-only imputation; unchanged controlled_drift model and thresholds; test features scored before adaptation; no test labels used for decisions.",
            "source":SOURCE,"data":info,"window":WINDOW,"selected_quantile":q,
            "fixed":fm,"adaptive":am,"updates":updates,"paired_block_bootstrap":interval,
            "fpr_margin":FPR_MARGIN,"criterion_met":supported,
            "conclusion":"SUPPORTS_SUPERIORITY_ON_THIS_HOLDOUT" if supported else "SUPERIORITY_NOT_ESTABLISHED",
            "limitations":"Masked feature availability at transaction time is unverified; block bootstrap intervals are approximate; one external dataset is not universal evidence."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,type=Path,help="Official IEEE-CIS train_transaction.csv")
    p.add_argument("--out",type=Path,default=Path("reports/research/independent_ieee"))
    args=p.parse_args()
    if not args.input.is_file():
        p.error("Provide the official labeled train_transaction.csv; no synthetic substitute.")
    frame=pd.read_csv(args.input,usecols=["TransactionID","TransactionDT","isFraud",*FEATURES])
    result=compare(frame)
    result["source_sha256"]=fingerprint(args.input)
    result["source_provenance"]="user_supplied_official_source_not_independently_authenticated"
    args.out.mkdir(parents=True,exist_ok=True)
    output=json.dumps(result,indent=2,allow_nan=False)
    (args.out/"evidence.json").write_text(output,encoding="utf-8")
    print(output)


if __name__=="__main__":
    main()
