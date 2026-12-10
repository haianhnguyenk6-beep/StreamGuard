import numpy as np
import threshold_exploration as te


def sample():
    rng=np.random.default_rng(125)
    train=rng.uniform(-.8,-.2,500)
    val=rng.uniform(-.8,-.2,800)
    labels=(np.arange(800)%10==0).astype(int)
    test=np.r_[rng.uniform(-.95,-.5,300),rng.uniform(-.75,-.25,300),rng.uniform(-.7,-.3,300)]
    return train,val,labels,test


def test_first_block_identical_to_fixed():
    p,_,_,_,_=te.explore_scores(*sample(),.05,window=100)
    assert all(np.array_equal(v[:100],p['fixed'][:100]) for v in p.values())


def test_thresholds_stay_inside_training_bounds():
    _,_,_,trace,s=te.explore_scores(*sample(),.05,window=100)
    assert all(s['bounds'][0]<=v<=s['bounds'][1] for t in trace for v in t['next'].values())


def test_future_scores_cannot_change_earlier_predictions():
    tr,val,y,test=sample()
    p,*_=te.explore_scores(tr,val,y,test,.05,window=100)
    changed=test.copy()
    changed[500:]=-.99
    p2,*_=te.explore_scores(tr,val,y,changed,.05,window=100)
    assert all(np.array_equal(p[m][:500],p2[m][:500]) for m in p)


def test_updates_applied_only_to_subsequent_windows():
    _,_,_,trace,_=te.explore_scores(*sample(),.05,window=100)
    assert all(t['previous']==trace[i-1]['next'] for i,t in enumerate(trace) if i)
