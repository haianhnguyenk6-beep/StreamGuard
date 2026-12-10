import numpy as np
import hybrid_exploration as he


def sample():
    rng=np.random.default_rng(174)
    raw=rng.normal(size=(400,5))
    val=rng.normal(size=(400,5))
    vy=(np.arange(400)%10==0).astype(int)
    val[vy==1,:2]+=3
    test=rng.normal(size=(600,5))
    test[100:400,0]+=2
    model,scores=he.fit(raw)
    return model,scores,raw,val,vy,test


def test_first_window_matches_fixed():
    pred,*_=he.predict(*sample(),.05,100)
    assert all(np.array_equal(v[:100],pred["fixed"][:100]) for v in pred.values())


def test_future_features_do_not_change_past_predictions():
    model,scores,raw,val,vy,test=sample()
    pred,*_=he.predict(model,scores,raw,val,vy,test,.05,100)
    changed=test.copy()
    changed[300:]+=50
    other,*_=he.predict(model,scores,raw,val,vy,changed,.05,100)
    assert all(np.array_equal(pred[p][:300],other[p][:300]) for p in pred)


def test_bounds_and_validation_guard():
    model,scores,raw,val,vy,test=sample()
    _,updates,rejects,trace,s=he.predict(model,scores,raw,val,vy,test,.05,100)
    base=he.metrics(vy,model.score_samples(val)<s["initial_cut"])
    iqr=np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0)
    for t in trace:
        for p,state in t["policies"].items():
            assert s["bounds"][0]<=state["cut"]<=s["bounds"][1]
            assert np.all(np.abs(state["shift"])<=2*iqr+1e-10)
            if p=="hybrid_guarded" and state["accepted"]:
                m=he.metrics(vy,model.score_samples(val-np.asarray(state["shift"]))<state["cut"])
                assert m["f1"]>=base["f1"] and m["fpr"]<=base["fpr"]+he.FPR_MARGIN
    assert updates["hybrid_guarded"]+rejects["hybrid_guarded"]<=len(trace)


def test_holdout_labels_do_not_change_state():
    _,_,raw,val,vy,test=sample()
    x=np.concatenate((raw,val,test))
    y=np.r_[np.zeros(len(raw),dtype=int),vy,np.arange(len(test))%10==0].astype(int)
    a,b=len(raw),len(raw)+len(val)
    first=he.evaluate(x,y,a,b,100)
    y[b:]=1-y[b:]
    second=he.evaluate(x,y,a,b,100)
    assert first["trace"]==second["trace"]
    assert first["updates"]==second["updates"]
