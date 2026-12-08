"""Prequential location-shift experiment. Research only, not shop deployment.

Predict each block before updating. The adaptive transform sees only past
unlabelled features; it does not refit the forest or consume test labels.
The protocol tests location/covariate drift, not arbitrary concept drift.
"""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from adaptive_full_benchmark import fit, metrics, sample_history, threshold, QUANTILES

SCENARIOS=("stationary","abrupt","gradual","recurring","anomaly_only")
SEEDS=tuple(range(100,110))
WINDOW=500
SHIFT_GATE=.5

def synthetic(seed,scenario):
    if scenario not in SCENARIOS:raise ValueError("unknown scenario")
    rng=np.random.default_rng(seed)
    shifts={
        "stationary":[0]*8,"abrupt":[0,0,3,3,3,3,3,3],
        "gradual":[0,.5,1,1.5,2,2.5,3,3.5],
        "recurring":[0,0,3,3,3,0,0,0],
        "anomaly_only":[0]*8,
    }[scenario]
    def block(n,shift,anomaly=4.5):
        y=(rng.random(n)<.035).astype(int)
        x=rng.normal(size=(n,6))+shift

        x[y==1,:3]+=anomaly
        return x,y
    train=rng.normal(size=(2500,6))
    val,vy=block(2500,0)
    blocks=[block(WINDOW,s,2.0 if scenario=="anomaly_only" and i>=3 else 4.5)
            for i,s in enumerate(shifts)]
    return train,val,vy,np.concatenate([x for x,_ in blocks]),np.concatenate([y for _,y in blocks])

def prequential(train,val,vy,test,window=WINDOW):
    train,val,test=[np.asarray(a,dtype=float) for a in (train,val,test)]
    if any(a.ndim!=2 or len(a)==0 or not np.isfinite(a).all() for a in (train,val,test)) or len({a.shape[1] for a in (train,val,test)})!=1 or window<100:
        raise ValueError("invalid feature arrays or window")
    if len(vy)!=len(val) or not np.array_equal(np.unique(vy),[0,1]):
        raise ValueError("validation requires both classes")
    raw=sample_history(train)
    model,train_scores=fit(raw)
    vs=model.score_samples(val)
    q=max(QUANTILES,key=lambda z:(metrics(vy,vs<threshold(train_scores,z))["f1"],
                                  -metrics(vy,vs<threshold(train_scores,z))["fpr"],-z))
    cut=threshold(train_scores,q)
    reference=np.median(raw,axis=0)
    scale=np.maximum(np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0),1e-6)
    shift=np.zeros_like(reference)
    fixed=[]; adaptive=[]; details=[]
    for start in range(0,len(test),window):
        block=test[start:start+window]
        fixed.append(model.score_samples(block)<cut)
        adaptive.append(model.score_samples(block-shift)<cut)
        used=shift.copy()


        changed=False
        if len(block)==window and start+window<len(test):
            candidate=np.median(block,axis=0)-reference
            if np.median(np.abs(candidate-shift)/scale)>=SHIFT_GATE:
                shift=candidate
                changed=True
        details.append({"start":start,"stop":start+len(block),"updated_after_prediction":changed,
                        "shift_used":used.tolist(),"next_shift":shift.tolist()})
    return np.concatenate(fixed),np.concatenate(adaptive),details,q

def evaluate(train,val,vy,test,y,window=WINDOW):
    f,a,trace,q=prequential(train,val,vy,test,window)
    if len(y)!=len(test):raise ValueError("test label length mismatch")
    return {"fixed":metrics(y,f),"adaptive":metrics(y,a),"updates":sum(t["updated_after_prediction"] for t in trace),
            "selected_quantile":q,"trace":trace}

def paired_interval(d):
    d=np.asarray(d,dtype=float)
    rng=np.random.default_rng(20261208)
    means=d[rng.integers(0,len(d),size=(10000,len(d)))].mean(axis=1)
    return [float(v) for v in np.quantile(means,[.025,.975])]

def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument("--out",default="reports/research/controlled_drift")
    p.add_argument("--credit",type=Path,help="Optional previously inspected real Credit Card CSV")
    args=p.parse_args(argv)
    rows=[]; traces=[]
    for scenario in SCENARIOS:
        for seed in SEEDS:
            result=evaluate(*synthetic(seed,scenario))
            row={"scenario":scenario,"seed":seed,"updates":result["updates"],"selected_quantile":result["selected_quantile"]}
            for policy in ("fixed","adaptive"):
                row.update({policy+"_"+k:v for k,v in result[policy].items()})
            rows.append(row)
            traces.append({"scenario":scenario,"seed":seed,"trace":result["trace"]})
    summary={}
    for scenario in SCENARIOS:
        subset=[r for r in rows if r["scenario"]==scenario]
        diffs=[r["adaptive_f1"]-r["fixed_f1"] for r in subset]
        summary[scenario]={"fixed_mean_f1":float(np.mean([r["fixed_f1"] for r in subset])),
                           "adaptive_mean_f1":float(np.mean([r["adaptive_f1"] for r in subset])),
                           "fixed_mean_fpr":float(np.mean([r["fixed_fpr"] for r in subset])),
                           "adaptive_mean_fpr":float(np.mean([r["adaptive_fpr"] for r in subset])),
                           "paired_mean_f1_difference":float(np.mean(diffs)),
                           "paired_seed_bootstrap_95pct":paired_interval(diffs),
                           "mean_updates":float(np.mean([r["updates"] for r in subset])),
                           "wins":sum(d>0 for d in diffs),"ties":sum(d==0 for d in diffs)}
    report={"protocol":"Research-only robust median location correction. Fixed and adaptive use same fitted Isolation Forest and validation threshold. Update after score; no holdout labels enter decisions. 5 prespecified simulated scenarios, 10 seeds each; all runs reported. Intervals are descriptive paired seed bootstrap, not real-data inference.",
            "source":"SYNTHETIC_CONTROLLED_NOT_INDEPENDENT_REAL_DATA","seeds":list(SEEDS),
            "window":WINDOW,"shift_gate":SHIFT_GATE,"summary":summary,"runs":rows,"traces":traces}
    if args.credit:
        from research import prepare_credit,fingerprint
        x,y,quality=prepare_credit(args.credit,limit=0)
        x=x[:,1:]
        a=int(.55*len(x));b=int(.70*len(x))
        report["credit_exploratory"]={"source_sha256":fingerprint(args.credit),"quality":quality,
            "source":"PREVIOUSLY_INSPECTED_REAL_DATA_NOT_INDEPENDENT",
            "result":evaluate(x[:a][y[:a]==0],x[a:b],y[a:b],x[b:],y[b:],4000)}
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    (out/"evidence.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    with (out/"runs.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(json.dumps(summary,indent=2))
    if "credit_exploratory" in report:
        print(json.dumps({k:v for k,v in report["credit_exploratory"]["result"].items() if k!="trace"},indent=2))
if __name__=="__main__":main()
