import numpy as np
import featurewise_exploration as fe

def test_sparse_drift_is_detected_even_when_global_median_is_zero():
    ref=np.zeros(5)
    block=np.tile([1.,0.,0.,0.,0.],(100,1))
    assert np.median(np.abs(block[0]))==0
    assert np.array_equal(fe.candidate_shift(block,ref,np.ones(5),ref),[1.,0.,0.,0.,0.])

def test_shift_is_bounded_and_zero_iqr_not_shifted():
    block=np.tile([10.,8.,.1],(100,1))
    assert np.array_equal(fe.candidate_shift(block,np.zeros(3),np.array([1.,0.,1.]),np.zeros(3)),[2.,0.,0.])

def test_recurring_shift_returns_to_reference():
    block=np.zeros((100,3))
    assert np.array_equal(fe.candidate_shift(block,np.zeros(3),np.ones(3),np.array([1.,0.,0.])),np.zeros(3))

def test_holdout_label_changes_do_not_change_update_decisions():
    rng=np.random.default_rng(75)
    x=rng.normal(size=(900,5))
    x[600:,0]+=2
    y=(np.arange(900)%10==0).astype(int)
    a,b=400,600
    original=fe.explore(x,y,a,b,100)
    changed=y.copy()
    changed[b:]=1-changed[b:]
    alternate=fe.explore(x,changed,a,b,100)
    assert original['updates']==alternate['updates']
    assert original['rejected_updates']==alternate['rejected_updates']
    assert original['diagnostics']==alternate['diagnostics']
    for p in original['results']:
        assert original['results'][p]['flagged_rate']==alternate['results'][p]['flagged_rate']
