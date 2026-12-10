import numpy as np
import pandas as pd
import pytest
import independent_benchmark as ib


def fixture():
    n=1000
    data={"TransactionID":np.arange(n),"TransactionDT":np.arange(n)//5,
          "isFraud":(np.arange(n)%20==0).astype(int)}
    for i,name in enumerate(ib.FEATURES):
        data[name]=np.arange(n,dtype=float)+i
    return pd.DataFrame(data)


def test_chronological_partitions_and_train_only_imputation():
    frame=fixture()
    frame.loc[550:,"TransactionAmt"]=np.nan
    frame["D15"]=np.nan
    x,y,a,b,info=ib.prepare(frame.sample(frac=1,random_state=2))
    assert (a,b)==(550,700)
    assert info["boundary_times"]==[110.,140.]
    assert "D15" not in info["features"]
    assert np.isfinite(x).all()
    expected=np.median(frame.loc[(frame.TransactionID<550)&(frame.isFraud==0),"TransactionAmt"])
    assert np.all(x[a:,0]==expected)


def test_invalid_labels_rejected():
    frame=fixture()
    frame.loc[0,"isFraud"]=2
    with pytest.raises(ValueError):
        ib.prepare(frame)


def test_holdout_labels_do_not_enter_prediction_and_no_unearned_superiority(monkeypatch):
    def fake(train,val,vy,test,window):
        assert len(train)==522 and len(val)==150 and len(vy)==150 and len(test)==300
        assert window==ib.WINDOW
        pred=np.zeros(len(test),dtype=int)
        return pred,pred,[{"updated_after_prediction":False}],.01
    monkeypatch.setattr(ib,"prequential",fake)
    result=ib.compare(fixture())
    assert result["fixed"]==result["adaptive"]
    assert not result["criterion_met"]
    assert result["conclusion"]=="SUPERIORITY_NOT_ESTABLISHED"


def test_paired_block_bootstrap_identical_predictions():
    y=np.tile([0,1],500)
    result=ib.paired_block_interval(y,y,y,window=100)
    assert result["blocks"]==10
    assert result["f1_difference_95pct"]==[0.,0.]
    assert result["fpr_difference_95pct"]==[0.,0.]
