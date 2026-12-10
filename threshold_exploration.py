"""Exploratory score-threshold adaptation; not an independent validation."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from adaptive_full_benchmark import fit, metrics, sample_history, threshold, QUANTILES
from independent_benchmark import prepare, paired_block_interval, FEATURES, WINDOW
from research import fingerprint


def explore_scores(scores, vs, vy, ts, q, window=WINDOW):
    cut=float(np.quantile(scores,q))
    base=metrics(vy,vs<cut)
    rate=float(np.mean(vs<cut))
    bounds=np.quantile(scores,[max(q/2,.0001),min(q*2,.1)])
    modes=('rolling','drift_gated','guarded')
    cuts={m:cut for m in modes}
    updates={m:0 for m in modes}
    rejected={m:0 for m in modes}
    out={m:[] for m in ('fixed',*modes)}
    history=[]
    traces=[]
    for start in range(0,len(ts),window):
        block=ts[start:start+window]
        out['fixed'].append(block<cut)
        before=cuts.copy()
        for m in modes:
            out[m].append(block<cuts[m])
        if len(block)!=window or start+window>=len(ts):
            continue
        history=(history+[block])[-3:]
        past=np.concatenate(history)
        ks=float(ks_2samp(vs,past).statistic)
        target=float(np.clip(np.quantile(past,rate),*bounds))
        for m in modes:
            if m!='rolling' and ks<.1:
                continue
            cand=.5*cuts[m]+.5*target
            if abs(cand-cuts[m])<1e-5:
                continue
            if m=='guarded':
                v=metrics(vy,vs<cand)
                if v['f1']<base['f1'] or v['fpr']>base['fpr']+.002:
                    rejected[m]+=1
                    continue
            cuts[m]=cand
            updates[m]+=1
        traces.append(dict(start=start,ks=ks,previous=before,next=cuts.copy()))
    return ({m:np.concatenate(v) for m,v in out.items()},updates,rejected,traces,
            dict(rate=rate,bounds=bounds.tolist(),cut=cut))


def evaluate(x,y,a,b,window=WINDOW):
    raw=sample_history(x[:a][y[:a]==0])
    model,scores=fit(raw)
    vs=model.score_samples(x[a:b])
    vy=y[a:b]
    q=max(QUANTILES,key=lambda z:(metrics(vy,vs<threshold(scores,z))['f1'],
                                  -metrics(vy,vs<threshold(scores,z))['fpr'],-z))
    ts=model.score_samples(x[b:])
    preds,updates,rejected,traces,settings=explore_scores(scores,vs,vy,ts,q,window)
    truth=y[b:]
    return dict(scope='EXPLORATORY_PREVIOUSLY_INSPECTED_DATA',quantile=q,window=window,
                settings=settings,updates=updates,rejected_updates=rejected,
                results={p:metrics(truth,v) for p,v in preds.items()},
                paired_intervals={p:paired_block_interval(truth,preds['fixed'],v,window)
                                  for p,v in preds.items() if p!='fixed'},trace=traces)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--out',type=Path,default=Path('reports/research/threshold_exploration.json'))
    args=p.parse_args()
    frame=pd.read_csv(args.input,usecols=['TransactionID','TransactionDT','isFraud',*FEATURES])
    x,y,a,b,info=prepare(frame)
    result=evaluate(x,y,a,b)
    result.update(data=info,source_sha256=fingerprint(args.input))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    output=json.dumps(result,indent=2,allow_nan=False)
    args.out.write_text(output,encoding='utf-8')
    print(output)


if __name__=='__main__':
    main()
