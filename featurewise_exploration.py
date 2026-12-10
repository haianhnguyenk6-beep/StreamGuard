"""Exploratory featurewise adaptation on already inspected data, not external validation."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from adaptive_full_benchmark import fit, metrics, sample_history, threshold, QUANTILES
from independent_benchmark import prepare, paired_block_interval, FEATURES, WINDOW, FPR_MARGIN
from research import fingerprint

GATE = .5
MAX_SHIFT_IQR = 2.

def candidate_shift(block, reference, iqr, previous):
    """Update only features with nondegenerate training IQR; bound total translation."""
    valid = iqr > 1e-6
    target = np.clip(np.median(block, axis=0)-reference,
                     -MAX_SHIFT_IQR*iqr, MAX_SHIFT_IQR*iqr)
    change = valid & (np.abs(target-previous) >= GATE*iqr)
    return np.where(change, target, previous)

def explore(x, y, a, b, window=WINDOW):
    raw = sample_history(x[:a][y[:a]==0])
    model, scores = fit(raw)
    val, vy = x[a:b], y[a:b]
    vs = model.score_samples(val)
    q = max(QUANTILES, key=lambda z: (metrics(vy,vs<threshold(scores,z))['f1'],
            -metrics(vy,vs<threshold(scores,z))['fpr'], -z))
    cut = threshold(scores,q)
    base = metrics(vy, vs<cut)
    ref = np.median(raw,axis=0)
    iqr = np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0)
    policies = ('featurewise','guarded_featurewise')
    shifts = {p:np.zeros_like(ref) for p in policies}
    preds = {p:[] for p in ('fixed',*policies)}
    updates = {p:0 for p in policies}
    rejects = {p:0 for p in policies}
    counts = np.zeros(len(ref),dtype=int)
    global_max = 0.
    validation_cache = {}
    for start in range(b,len(x),window):
        stop = min(start+window,len(x))
        block = x[start:stop]
        preds['fixed'].append(model.score_samples(block)<cut)
        for p in policies:
            preds[p].append(model.score_samples(block-shifts[p])<cut)
        if len(block)!=window or stop==len(x):
            continue
        relative = np.abs(np.median(block,axis=0)-ref)/np.maximum(iqr,1e-6)
        global_max = max(global_max,float(np.median(relative)))
        counts += relative>=GATE
        for p in policies:
            proposal = candidate_shift(block,ref,iqr,shifts[p])
            if np.array_equal(proposal,shifts[p]):
                continue
            if p=='guarded_featurewise':
                key=proposal.tobytes()
                if key not in validation_cache:
                    m=metrics(vy,model.score_samples(val-proposal)<cut)
                    validation_cache[key]=(m['f1']>=base['f1'] and
                                           m['fpr']<=base['fpr']+FPR_MARGIN)
                if not validation_cache[key]:
                    rejects[p]+=1
                    continue
            shifts[p]=proposal
            updates[p]+=1
    pred={p:np.concatenate(v) for p,v in preds.items()}
    truth=y[b:]
    return {'scope':'EXPLORATORY_PREVIOUSLY_INSPECTED_DATA',
            'quantile':q,'window':window,'fit_validation_metrics':base,
            'diagnostics':{'max_global_median_shift_from_initial':global_max,
                           'per_feature_gate_hits':counts.tolist(),
                           'nondegenerate_iqr':(iqr>1e-6).tolist()},
            'results':{p:metrics(truth,v) for p,v in pred.items()},
            'updates':updates,'rejected_updates':rejects,
            'paired_intervals':{p:paired_block_interval(truth,pred['fixed'],pred[p],window)
                                for p in policies}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--out',type=Path,default=Path('reports/research/featurewise_exploration.json'))
    args=p.parse_args()
    frame=pd.read_csv(args.input,usecols=['TransactionID','TransactionDT','isFraud',*FEATURES])
    x,y,a,b,info=prepare(frame)
    report=explore(x,y,a,b)
    report.update(data=info,source_sha256=fingerprint(args.input))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    output=json.dumps(report,indent=2,allow_nan=False)
    args.out.write_text(output,encoding='utf-8')
    print(output)

if __name__=='__main__':
    main()
