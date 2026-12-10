"""Frozen external evaluation of the research candidate, not deployment approval.

Register the JSON schema before inspecting data. The caller must verify
provenance, use rights, ground truth, feature availability, and independence.
No model-generated labels or previously inspected data qualify.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from adaptive_full_benchmark import fit, metrics, sample_history, threshold, QUANTILES
from independent_benchmark import paired_block_interval
from multivariate_stress import gated_predict
from research import fingerprint

WINDOW = 4000
FPR_MARGIN = .002
FROZEN_CONTROLLER_BLOB = "8d06a78523fbb420bb26088c9221abe9b994a99d"
KNOWN_CSV_SHA256 = {
    "3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642",
    "76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89",
}
FROZEN_BLOBS = {
    "multivariate_stress.py": FROZEN_CONTROLLER_BLOB,
    "featurewise_exploration.py": "b8aa5dbcab1572db98085108e61ba23ee0abdc91",
    "adaptive_full_benchmark.py": "69c5ffbb8ac4b3b6d7a7958b2a6451cdc7ed602c",
    "independent_benchmark.py": "cd509ee2e2f028d5597cfbdfec8ee1239e013a84",
}


def check_frozen_sources(root=None):
    root = Path(__file__).resolve().parent if root is None else Path(root)
    for name, expected in FROZEN_BLOBS.items():
        blob = (root/name).read_bytes().replace(b"\r\n",b"\n")
        actual = hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
        if actual != expected:
            raise ValueError("Frozen source changed: "+name)


def check_schema(schema):
    for key in ("source_url","license_or_permission","label_origin","feature_availability",
                "independence_basis","id","timestamp","label"):
        if not isinstance(schema.get(key),str) or not schema[key].strip():
            raise ValueError("Missing schema field: "+key)
    if schema.get("data_kind")!="real_labeled_transactions":
        raise ValueError("Real labeled transactions required; do not use synthetic or predicted labels")
    if schema.get("timestamp_kind") not in ("numeric","iso"):
        raise ValueError("timestamp_kind must be numeric or iso")
    features=schema.get("features")
    if not isinstance(features,list) or len(features)<2 or any(not isinstance(c,str) or not c.strip() for c in features):
        raise ValueError("Pre-register at least two numeric features")
    columns=[schema["id"],schema["timestamp"],schema["label"],*features]
    if len(set(columns))!=len(columns):
        raise ValueError("IDs, timestamps, labels and features must be distinct")
    return columns


def prepare(frame,schema):
    columns=check_schema(schema)
    if not set(columns).issubset(frame.columns):
        raise ValueError("CSV does not match registered schema")
    frame=frame.loc[:,columns].copy()
    ident,stamp,label=columns[:3]
    if frame[ident].isna().any() or frame[ident].duplicated().any():
        raise ValueError("Transaction IDs must be present and unique")
    if schema["timestamp_kind"]=="numeric":
        t=pd.to_numeric(frame[stamp],errors="raise")
        if not np.isfinite(t.to_numpy(dtype=float)).all():
            raise ValueError("Nonfinite timestamps")
    else:
        t=pd.to_datetime(frame[stamp],format="ISO8601",utc=True,errors="raise")
        if t.isna().any():
            raise ValueError("Missing timestamp")
    frame[stamp]=t
    frame[label]=pd.to_numeric(frame[label],errors="raise")
    if not frame[label].isin([0,1]).all():
        raise ValueError("Binary ground-truth labels required")
    frame=frame.sort_values([stamp,ident],kind="stable")
    t=frame[stamp].to_numpy()
    y=frame[label].to_numpy(dtype=int)
    n=len(y)
    if n<500:
        raise ValueError("Insufficient rows")
    a,b=[int(np.searchsorted(t,t[int(q*n)],side="left")) for q in (.55,.70)]
    if min(a,b-a,n-b)<100 or any(len(np.unique(z))!=2 for z in (y[a:b],y[b:])):
        raise ValueError("Insufficient chronological partitions or class diversity")
    x=frame[schema["features"]].apply(pd.to_numeric,errors="raise").to_numpy(dtype=float,copy=True)
    x[~np.isfinite(x)]=np.nan
    normal=x[:a][y[:a]==0]
    if len(normal)<100:
        raise ValueError("Insufficient normal training records")
    keep=np.isfinite(normal).any(axis=0)
    if keep.sum()<2:
        raise ValueError("Fewer than two usable training features")
    med=np.nanmedian(normal[:,keep],axis=0)
    x=x[:,keep]
    x=np.where(np.isnan(x),med,x)
    info=dict(rows=n,partition_rows=[a,b-a,n-b],
              partition_positives=[int(z.sum()) for z in (y[:a],y[a:b],y[b:])],
              features=[f for f,k in zip(schema["features"],keep) if k],
              imputation="normal training only",tie_order="timestamp then registered transaction ID")
    return x,y,a,b,info


def evaluate(frame,schema):
    x,y,a,b,info=prepare(frame,schema)
    if b-a<2*WINDOW:
        raise ValueError("Validation too short for frozen calibration")
    raw=sample_history(x[:a][y[:a]==0])
    model,scores=fit(raw)
    val,vy=x[a:b],y[a:b]
    vs=model.score_samples(val)
    q=max(QUANTILES,key=lambda z:(metrics(vy,vs<threshold(scores,z))["f1"],
                                  -metrics(vy,vs<threshold(scores,z))["fpr"],-z))
    fixed=model.score_samples(x[b:])<threshold(scores,q)
    adaptive,trace,gates=gated_predict(model,scores,raw,val,x[b:],q,WINDOW)
    truth=y[b:]
    interval=paired_block_interval(truth,fixed,adaptive,WINDOW)
    updates=sum(t["updated"] for t in trace)
    criterion=bool(interval and updates and interval["f1_difference_95pct"][0]>0
                   and interval["fpr_difference_95pct"][1]<=FPR_MARGIN)
    return dict(scope="EXTERNAL_CANDIDATE_EVALUATION_PROVENANCE_REQUIRES_REVIEW",
                data=info,window=WINDOW,quantile=q,gates=gates,updates=updates,
                fixed=metrics(truth,fixed),adaptive=metrics(truth,adaptive),
                interval=interval,fpr_margin=FPR_MARGIN,numerical_criterion_met=criterion,
                conclusion="NUMERICAL_CRITERION_MET_PENDING_PROVENANCE_REVIEW" if criterion
                           else "SUPERIORITY_NOT_ESTABLISHED",
                limitations="Historical labels and transaction-time feature availability must be verified; "
                "the block bootstrap is approximate; coarse timestamps may leave within-tie order uncertain.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--schema",required=True,type=Path)
    p.add_argument("--schema-sha256",required=True,help="Digest of schema registered before data access")
    p.add_argument("--out",type=Path,default=Path("reports/research/frozen_external.json"))
    args=p.parse_args()
    check_frozen_sources()
    spec=args.schema.read_bytes()
    if hashlib.sha256(spec).hexdigest()!=args.schema_sha256.lower():
        p.error("Registered schema digest mismatch")
    schema=json.loads(spec)
    columns=check_schema(schema)
    sha=fingerprint(args.input)
    if sha in KNOWN_CSV_SHA256:
        p.error("Previously inspected development data cannot count as fresh validation")
    frame=pd.read_csv(args.input,usecols=columns,dtype={schema["id"]:"string"})
    result=evaluate(frame,schema)
    result.update(source_sha256=sha,schema_sha256=args.schema_sha256.lower(),
                  frozen_blobs=FROZEN_BLOBS,source_metadata=schema)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    output=json.dumps(result,indent=2,allow_nan=False)
    args.out.write_text(output,encoding="utf-8")
    print(output)


if __name__=="__main__":
    main()
