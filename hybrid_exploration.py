"""Exploratory hybrid drift controller. No deployment or independent superiority claim."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from adaptive_full_benchmark import fit, metrics, sample_history, threshold, QUANTILES
from featurewise_exploration import candidate_shift
from independent_benchmark import prepare, paired_block_interval, FEATURES, WINDOW, FPR_MARGIN
from research import fingerprint

POLICIES = ("hybrid_rolling", "hybrid_guarded")


def predict(model, scores, raw, val, vy, test, q, window=WINDOW):
    if window < 100 or len(test) == 0:
        raise ValueError("Invalid window or empty holdout")
    initial = threshold(scores, q)
    val_scores = model.score_samples(val)
    base = metrics(vy, val_scores < initial)
    rate = float(np.mean(val_scores < initial))
    bounds = np.quantile(scores, [max(q/2,.0001), min(q*2,.1)])
    ref = np.median(raw, axis=0)
    iqr = np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0)
    shifts = {p:np.zeros_like(ref) for p in POLICIES}
    cuts = {p:initial for p in POLICIES}
    updates = {p:0 for p in POLICIES}
    rejects = {p:0 for p in POLICIES}
    preds = {p:[] for p in ("fixed",*POLICIES)}
    history = []
    trace = []
    cache = {}
    for start in range(0,len(test),window):
        block = test[start:start+window]
        preds["fixed"].append(model.score_samples(block)<initial)
        for p in POLICIES:
            preds[p].append(model.score_samples(block-shifts[p])<cuts[p])
        if len(block)!=window or start+window>=len(test):
            continue
        history = (history+[block])[-3:]
        past = np.concatenate(history)
        entry = {"start":start,"policies":{}}
        for p in POLICIES:
            proposal = candidate_shift(block,ref,iqr,shifts[p])
            # Historical raw windows are rescored in the proposed coordinate system.
            past_scores = model.score_samples(past-proposal)
            target = float(np.clip(np.quantile(past_scores,rate),*bounds))
            candidate = float(np.clip(.5*cuts[p]+.5*target,*bounds))
            changed = not np.array_equal(proposal,shifts[p]) or abs(candidate-cuts[p])>=1e-5
            accepted = False
            if changed:
                allowed = True
                if p=="hybrid_guarded":
                    key = proposal.tobytes()
                    if key not in cache:
                        cache[key] = model.score_samples(val-proposal)
                    m = metrics(vy,cache[key]<candidate)
                    allowed = m["f1"]>=base["f1"] and m["fpr"]<=base["fpr"]+FPR_MARGIN
                if allowed:
                    shifts[p] = proposal
                    cuts[p] = candidate
                    updates[p]+=1
                    accepted = True
                else:
                    rejects[p]+=1
            entry["policies"][p] = {"cut":cuts[p],"shift":shifts[p].tolist(),
                                     "accepted":accepted,"rejected":changed and not accepted}
        trace.append(entry)
    return ({p:np.concatenate(v) for p,v in preds.items()},updates,rejects,trace,
            {"initial_cut":initial,"bounds":bounds.tolist(),"validation_rate":rate})


def evaluate(x,y,a,b,window=WINDOW):
    raw = sample_history(x[:a][y[:a]==0])
    model,scores = fit(raw)
    val,vy = x[a:b],y[a:b]
    vs = model.score_samples(val)
    q = max(QUANTILES,key=lambda z:(metrics(vy,vs<threshold(scores,z))["f1"],
                                    -metrics(vy,vs<threshold(scores,z))["fpr"],-z))
    preds,updates,rejects,trace,settings = predict(model,scores,raw,val,vy,x[b:],q,window)
    truth = y[b:]
    return {"scope":"EXPLORATORY_PREVIOUSLY_INSPECTED_DATA","quantile":q,"window":window,
            "settings":settings,"results":{p:metrics(truth,v) for p,v in preds.items()},
            "updates":updates,"rejected_updates":rejects,"trace":trace,
            "paired_intervals":{p:paired_block_interval(truth,preds["fixed"],preds[p],window)
                                for p in POLICIES}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--out",type=Path,default=Path("reports/research/hybrid_exploration.json"))
    args = p.parse_args()
    frame = pd.read_csv(args.input,usecols=["TransactionID","TransactionDT","isFraud",*FEATURES])
    x,y,a,b,info = prepare(frame)
    result = evaluate(x,y,a,b)
    result.update(data=info,source_sha256=fingerprint(args.input))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    output = json.dumps(result,indent=2,allow_nan=False)
    args.out.write_text(output,encoding="utf-8")
    print(output)


if __name__=="__main__":
    main()
