import numpy as np
import pandas as pd
import pytest
import frozen_external as fe


def spec():
    return dict(source_url="test fixture",license_or_permission="fixture",
                label_origin="fixture",feature_availability="fixture",
                independence_basis="fixture",id="id",timestamp="t",label="y",
                data_kind="real_labeled_transactions",timestamp_kind="numeric",
                features=["x","z"])


def frame():
    n=1000
    return pd.DataFrame(dict(id=np.arange(n),t=np.arange(n)//5,y=(np.arange(n)%20==0).astype(int),
                             x=np.arange(n,dtype=float),z=np.arange(n,dtype=float)*2))


def test_frozen_controller_sources():
    fe.check_frozen_sources()


def test_timestamp_partition_and_training_imputation():
    f=frame()
    f.loc[550:,"x"]=np.nan
    x,y,a,b,info=fe.prepare(f.sample(frac=1,random_state=2),spec())
    assert (a,b)==(550,700)
    assert info["partition_rows"]==[550,150,300]
    assert np.all(x[a:,0]==np.median(f.loc[(f.id<550)&(f.y==0),"x"]))
    assert np.isfinite(x).all()


def test_reject_label_as_feature_and_synthetic_source():
    s=spec()
    s["features"]=["x","y"]
    with pytest.raises(ValueError):
        fe.check_schema(s)
    s=spec()
    s["data_kind"]="synthetic"
    with pytest.raises(ValueError):
        fe.check_schema(s)


def test_invalid_labels_and_duplicate_id():
    f=frame()
    f.loc[0,"y"]=2
    with pytest.raises(ValueError):
        fe.prepare(f,spec())
    f=frame()
    f.loc[0,"id"]=f.loc[1,"id"]
    with pytest.raises(ValueError):
        fe.prepare(f,spec())


def test_small_validation_cannot_bypass_frozen_window():
    with pytest.raises(ValueError,match="Validation too short"):
        fe.evaluate(frame(),spec())
