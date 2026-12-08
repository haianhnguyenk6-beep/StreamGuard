import numpy as np
from adaptive_full_benchmark import metrics, sample_history, experiment, drift_score

def test_global_confusion_metrics():
    m=metrics(np.array([0,0,1,1]),np.array([0,1,1,0]))
    assert (m["tp"],m["fp"],m["tn"],m["fn"])==(1,1,1,1)
    assert m["f1"]==m["fpr"]==.5

def test_history_sample_is_ordered_and_capped():
    x=np.arange(100).reshape(-1,1)
    s=sample_history(x,10)
    assert len(s)==10 and s[0,0]==0 and s[-1,0]==99 and np.all(np.diff(s[:,0])>0)

def test_multivariate_drift_detects_large_shift():
    rng=np.random.default_rng(5)
    x=rng.normal(size=(300,5))
    assert drift_score(x,x)==0
    assert drift_score(x,x+5)>.2

def test_holdout_labels_cannot_change_threshold_or_policy_decisions():
    rng=np.random.default_rng(7)
    x=rng.normal(size=(1000,6))
    x[:,0]=np.arange(len(x))
    x[700:,1:]+=3
    y=(np.arange(len(x))%19==0).astype(int)
    changed=y.copy();changed[700:]=1-changed[700:]
    a=experiment(x,y,window=100)
    b=experiment(x,changed,window=100)
    assert a["selected_quantile"]==b["selected_quantile"]
    for one,two in zip(a["windows"],b["windows"]):
        assert (one["updated_after_scoring"],one["rejected_update"],one["flagged_rate"])==(two["updated_after_scoring"],two["rejected_update"],two["flagged_rate"])
    for row in a["results"]:
        assert row["tp"]+row["fp"]+row["tn"]+row["fn"]==300
