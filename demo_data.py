"""Explicitly synthetic VND baseline for a functional shopping demo ONLY.

NEVER include this data in a claim of real Kaggle fraud-detection accuracy.
"""
import csv
from pathlib import Path
import numpy as np
from ml_engine import FEATURES,MODEL_PATH,train_site_model
from storage import ROOT


def prepare_demo_model():
    if MODEL_PATH.exists():
        try:
            import joblib
            existing=joblib.load(MODEL_PATH)
            if not (isinstance(existing,dict) and existing.get('origin')=='synthetic_demo' and 'tail_profile' not in existing):
                return None
        except Exception:
            return None
    rng=np.random.default_rng(2026)
    target=ROOT/'data'/'SYNTHETIC_vnd_baseline.csv'
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(FEATURES));w.writeheader()
        for _ in range(420):
            q=int(rng.choice([1,1,1,1,2,2,3,4]))
            unit=int(rng.choice([89000,99000,150000,175000,210000,235000,290000,675000]))
            amount=q*unit
            w.writerow(dict(quantity=q,unit_price_avg=unit,amount=amount,
                            transaction_hour=int(rng.integers(8,22)),frequency=int(rng.choice([1,1,1,2,2,3])),
                            customer_avg_amount=round(max(30000.,float(amount*rng.uniform(.75,1.25))),2)))
    report=train_site_model(target)
    return {'training':'SYNTHETIC DEMO BASELINE ONLY',**report}


if __name__=='__main__':print(prepare_demo_model())
