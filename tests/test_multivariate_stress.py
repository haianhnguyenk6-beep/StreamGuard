import numpy as np
import multivariate_stress as ms


def test_correlation_stat_detects_joint_shift_with_same_marginals():
    rng=np.random.default_rng(51)
    x=rng.normal(size=(1000,2))
    changed=x.copy()
    changed[:,1]=np.sort(x[:,1])[np.argsort(np.argsort(x[:,0]))]
    marginal,joint=ms.drift_stats(x,changed)
    assert marginal==0
    assert joint>.8


def test_constant_features_have_finite_correlation():
    x=np.column_stack((np.ones(100),np.arange(100)))
    c=ms.correlation(x)
    assert np.isfinite(c).all()
    assert c[0,0]==0 and c[0,1]==0


def test_gate_calibration_is_reproducible():
    _,val,_,_,_,_=ms.synthetic(220,"stationary")
    ref,g=ms.calibrate(val,ms.WINDOW)
    ref2,g2=ms.calibrate(val,ms.WINDOW)
    assert np.array_equal(ref,ref2)
    assert np.array_equal(g,g2)
    assert np.all(g>0)


def test_no_future_feature_leakage_and_bounded_state():
    raw,val,_,test,_,_=ms.synthetic(221,"sparse_location")
    model,scores=ms.fit(raw)
    pred,trace,g=ms.gated_predict(model,scores,raw,val,test,.05,ms.WINDOW)
    changed=test.copy()
    changed[1600:]+=20
    other,trace2,g2=ms.gated_predict(model,scores,raw,val,changed,.05,ms.WINDOW)
    assert np.array_equal(pred[:1600],other[:1600])
    assert trace[:4]==trace2[:4] and g==g2
    assert np.array_equal(pred[:ms.WINDOW],model.score_samples(test[:ms.WINDOW])<ms.threshold(scores,.05))
    bounds=np.quantile(scores,[.025,.1])
    iqr=np.quantile(raw,.75,axis=0)-np.quantile(raw,.25,axis=0)
    for t in trace:
        assert bounds[0]<=t["cut"]<=bounds[1]
        assert np.all(np.abs(t["shift"])<=2*iqr+1e-10)
