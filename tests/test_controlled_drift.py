import numpy as np
from controlled_drift import synthetic,prequential,evaluate,paired_interval

def test_stationary_no_spurious_updates_on_fixed_seed():
    train,val,vy,x,y=synthetic(100,"stationary")
    result=evaluate(train,val,vy,x,y)
    assert result["updates"]==0
    assert result["fixed"]==result["adaptive"]

def test_drift_update_cannot_change_predictions_in_current_block():
    train,val,vy,x,y=synthetic(101,"abrupt")
    f,a,trace,q=prequential(train,val,vy,x)
    assert np.array_equal(f[:1500],a[:1500])
    assert trace[2]["updated_after_prediction"]
    assert trace[2]["shift_used"]==[0.]*6
    assert trace[3]["shift_used"]==trace[2]["next_shift"]

def test_no_future_features_change_past_predictions():
    train,val,vy,x,y=synthetic(102,"gradual")
    f,a,trace,q=prequential(train,val,vy,x)
    modified=x.copy();modified[2000:]+=100
    g,b,other,qq=prequential(train,val,vy,modified)
    assert q==qq and np.array_equal(f[:2000],g[:2000]) and np.array_equal(a[:2000],b[:2000])
    assert trace[:4]==other[:4]

def test_paired_intervals_deterministic():
    assert paired_interval([0.,0.,0.])==[0.,0.]
