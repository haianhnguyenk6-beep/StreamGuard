"""Synthetic stress tests for hybrid adaptation and multivariate drift gating.

Exploratory research only. Marginal KS and pairwise-correlation change are
diagnostics of covariate shift, not proof of concept drift.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.stats import ks_2samp
from adaptive_full_benchmark import fit, metrics, threshold, QUANTILES
from featurewise_exploration import candidate_shift
from hybrid_exploration import predict as original_hybrid
from controlled_drift import paired_interval

SCENARIOS = ("stationary", "sparse_location", "scale", "correlation",
             "recurring", "anomaly_only")
SEEDS = tuple(range(220, 228))
WINDOW = 400
CALIBRATION_DRAWS = 40


def correlation(x):
    centered = x - x.mean(axis=0)
    norms = np.linalg.norm(centered, axis=0)
    normalized = np.divide(centered, norms, out=np.zeros_like(centered),
                           where=norms > 1e-12)
    return normalized.T @ normalized


def drift_stats(reference, block):
    marginal = max(ks_2samp(reference[:, j], block[:, j]).statistic
                   for j in range(reference.shape[1]))
    joint = np.max(np.abs(correlation(reference)-correlation(block)))
    return np.array([marginal, joint])


def calibrate(val, window, seed=710):
    # Disjoint reference and resampling pool; no holdout features or labels.
    mid = len(val)//2
    if mid < window or window < 100:
        raise ValueError("Insufficient validation rows for calibration")
    ref, pool = val[:mid], val[mid:]
    rng = np.random.default_rng(seed)
    draws = np.array([drift_stats(ref, pool[rng.integers(len(pool), size=window)])
                      for _ in range(CALIBRATION_DRAWS)])
    return ref, np.quantile(draws, .99, axis=0)


def gated_predict(model, scores, raw, val, test, q, window=WINDOW):
    initial = threshold(scores,q)
    rate = np.mean(model.score_samples(val)<initial)
    bounds = np.quantile(scores,[max(q/2,.0001),min(q*2,.1)])
    ref, gates = calibrate(val,window)
    center = np.median(raw,axis=0)
    iqr = np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0)
    shift = np.zeros_like(center)
    cut = initial
    history, predictions, trace = [], [], []
    for start in range(0,len(test),window):
        block = test[start:start+window]
        predictions.append(model.score_samples(block-shift)<cut)
        if len(block)!=window or start+window>=len(test):
            continue
        stats = drift_stats(ref,block)
        active = bool(np.any(stats>gates))
        history = (history+[block])[-3:]
        if active:
            proposal = candidate_shift(block,center,iqr,shift)
            past = np.concatenate(history)
            target = np.clip(np.quantile(model.score_samples(past-proposal),rate),*bounds)
            next_cut = float(np.clip(.5*cut+.5*target,*bounds))
        else:
            proposal = np.zeros_like(shift)
            next_cut = initial
        changed = not np.array_equal(shift,proposal) or abs(cut-next_cut)>=1e-5
        if changed:
            shift,cut = proposal,next_cut
        trace.append(dict(start=start,stats=stats.tolist(),gate_active=active,
                          updated=changed,cut=cut,shift=shift.tolist()))
    return np.concatenate(predictions), trace, gates.tolist()


def synthetic(seed, scenario):
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    rng = np.random.default_rng(seed)
    def block(n, changed=False):
        x = rng.normal(size=(n,6))
        y = (rng.random(n)<.04).astype(int)
        if changed:
            if scenario in ("sparse_location","recurring"):
                x[:,0] += 3
            elif scenario == "scale":
                x[:,0:2] *= 2.5
            elif scenario == "correlation":
                x[:,1] = .9*x[:,0] + np.sqrt(.19)*x[:,1]
        x[y==1,0:3] += 2.0 if changed and scenario=="anomaly_only" else 4.0
        return x,y
    raw = rng.normal(size=(2500,6))
    val,vy = block(2500)
    flags = ([False]*8 if scenario=="stationary" else
             [False,False,True,True,True,False,False,False] if scenario=="recurring"
             else [False,False,True,True,True,True,True,True])
    windows = [block(WINDOW,flag) for flag in flags]
    return raw,val,vy,np.concatenate([x for x,y in windows]),np.concatenate([y for x,y in windows]),flags


def run_case(seed,scenario):
    raw,val,vy,test,y,flags = synthetic(seed,scenario)
    model,scores = fit(raw)
    vs = model.score_samples(val)
    q = max(QUANTILES,key=lambda z:(metrics(vy,vs<threshold(scores,z))["f1"],
                                  -metrics(vy,vs<threshold(scores,z))["fpr"],-z))
    pred,updates,_,_,_ = original_hybrid(model,scores,raw,val,vy,test,q,WINDOW)
    gated,trace,gates = gated_predict(model,scores,raw,val,test,q,WINDOW)
    pred["multivariate_gated"] = gated
    updates["multivariate_gated"] = sum(t["updated"] for t in trace)
    return dict(seed=seed,scenario=scenario,quantile=q,thresholds=gates,
                results={p:metrics(y,v) for p,v in pred.items()},
                updates=updates,gate_hits=sum(t["gate_active"] for t in trace),
                gate_hits_before_shift=sum(t["gate_active"] for t,f in zip(trace,flags) if not f),
                trace=trace)


def summarize(rows):
    summary={}
    for scenario in SCENARIOS:
        group=[r for r in rows if r["scenario"]==scenario]
        if not group:
            continue
        summary[scenario]={}
        for p in group[0]["results"]:
            f1=np.array([r["results"][p]["f1"] for r in group])
            fpr=np.array([r["results"][p]["fpr"] for r in group])
            dif=f1-np.array([r["results"]["fixed"]["f1"] for r in group])
            summary[scenario][p]=dict(mean_f1=float(f1.mean()),mean_fpr=float(fpr.mean()),
                   mean_f1_difference=float(dif.mean()),paired_seed_bootstrap_95pct=paired_interval(dif),
                   mean_updates=float(np.mean([r["updates"].get(p,0) for r in group])))
        summary[scenario]["mean_gate_hits"]=float(np.mean([r["gate_hits"] for r in group]))
        summary[scenario]["mean_gate_hits_before_shift"]=float(np.mean([r["gate_hits_before_shift"] for r in group]))
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=Path("reports/research/multivariate_stress.json"))
    args=p.parse_args()
    rows=[run_case(seed,s) for s in SCENARIOS for seed in SEEDS]
    report=dict(scope="SYNTHETIC_EXPLORATORY_NOT_INDEPENDENT_REAL_DATA",scenarios=list(SCENARIOS),
                seeds=list(SEEDS),window=WINDOW,calibration_draws=CALIBRATION_DRAWS,
                summary=summarize(rows),runs=rows)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(report["summary"],indent=2))


if __name__=="__main__":
    main()
