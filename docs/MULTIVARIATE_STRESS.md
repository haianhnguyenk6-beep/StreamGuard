# Multivariate-gated hybrid stress tests — 2026-12-10

Exploratory synthetic experiment; not independent real-world validation. No change to the deployed model. Original IEEE-CIS and later explorations remain recorded.

Marginal maximum KS statistic and maximum absolute change in Pearson correlation matrix are calibrated using the first half of validation as reference and 40 resampled windows from the second half (99th empirical percentiles, OR gate). These are heuristic thresholds, not a controlled 1% false-alarm probability. On drift, apply bounded featurewise translation and rolling score-threshold adaptation; otherwise reset to initial coordinates and threshold. Score each block before updating. No holdout labels enter decisions. Correlation detection does not directly correct covariance; anomaly-pattern changes can also trigger the gate.

48 generated streams: six scenarios, seeds 220–227, eight windows of 400 rows (153,600 test transactions across scenarios/seeds). Normal-only training 2,500 rows, labeled validation 2,500 rows each. Identical fitted model/validation threshold for all policies. Mean F1 and mean FPR (percent; rounded):

| Scenario | Fixed F1 | Hybrid rolling F1 | Hybrid guarded F1 | Multivariate gated F1 | Fixed FPR | Gated FPR | Gated updates (mean) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stationary | 93.35 | 92.52 | 93.26 | 93.26 | 0.36 | 0.37 | 0.25 |
| Sparse location | 70.93 | 86.87 | 70.11 | 88.43 | 3.26 | 0.94 | 5.12 |
| Scale | 50.00 | 52.09 | 51.01 | 52.96 | 5.88 | 4.84 | 5.12 |
| Correlation | 89.77 | 89.53 | 90.09 | 89.97 | 0.73 | 0.72 | 5.12 |
| Recurring | 80.67 | 80.84 | 80.12 | 82.05 | 1.81 | 1.32 | 4.12 |
| Anomaly-only | 53.20 | 55.59 | 53.46 | 55.51 | 0.36 | 0.54 | 5.12 |

Paired seed-bootstrap 95% intervals for F1 difference (gated minus fixed; proportions, rounded):
stationary [-0.0028, 0], sparse [0.1479, 0.1994], scale [0.0166, 0.0426], correlation [-0.0045, 0.0080], recurring [-0.0015, 0.0288], anomaly-only [0.0092, 0.0391].
These descriptive intervals use eight seeds per scenario without multiplicity adjustment. Positive intervals on selected synthetic conditions do not establish general superiority; anomaly-only raises FPR, stationary slightly lowers F1. Mean gate hits in stationary windows 0.125 of 7 eligible windows (and mean state changes 0.25). Four focused local tests passed. Python 3.13.5, NumPy 2.3.5, pandas 2.2.3, scikit-learn 1.8.0, SciPy 1.17.0.

Reproduce all individual runs and traces:
    python multivariate_stress.py

## Freeze candidate before fresh real data

Selected candidate: multivariate_stress.gated_predict, as implemented in this commit series, because it reduced unnecessary updates in stationary simulations and improved F1/FPR under sparse and scale drift. Retain fixed model as comparator. No further modification to controller, drift thresholds, or selection rule after seeing the new dataset. Future real evaluation: 55/15/30 chronological split, timestamp ties kept within partitions; normal-only initial fit, training-only imputation and feature selection specified before accessing the dataset; same fitted model and validation-selected quantile; 4,000-row windows, calibration seed 710 and 40 draws; paired block bootstrap per independent_benchmark.paired_block_interval. At least 10 test blocks, both labels in validation/test, actual adaptive updates, lower 95% F1 difference bound > 0 and upper FPR difference bound <= 0.002 required. Report results regardless of outcome. No fresh dataset loaded in this experiment; dataset schema/source/permission and adapter still need to be confirmed before data inspection. Existing IEEE-CIS and ULB are development data only. PyCharm manual verification still pending.

Candidate is experimental, not production-approved. No claim of formal preregistration, third-party validation, or concept drift correction.

## Additional exploratory IEEE-CIS check

After freezing the candidate above, applied it without controller changes to the previously inspected IEEE-CIS holdout, not a fresh independent dataset. SHA-256 verified again on uploaded archive member train_transaction.csv: 3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642. Same 55/15/30 chronological partition (177,162 holdout rows), quantile 0.05, window 4,000, and identical fixed predictions to earlier evidence.

| Policy | TP | FP | TN | FN | F1 | FPR |
|---|---:|---:|---:|---:|---:|---:|
| Fixed | 640 | 8835 | 162202 | 5485 | 0.08205128205128205 | 0.051655489747832344 |
| Multivariate gated | 653 | 8804 | 162233 | 5472 | 0.08381465793864716 | 0.05147424241538381 |

Gate thresholds KS=0.09655147888913972, correlation=0.8897731642590004. 29 gate-active windows of 44 eligible; 37 state changes including resets. F1 difference 95% paired block bootstrap interval [-0.0000684607912474374, 0.0046020357896816785]; FPR difference [-0.001035090146460932, 0.0006488782446893877]; 45 blocks, 5,000 valid draws. Criterion NOT MET (F1 lower bound not positive). Improvement is numerical only; previous independent negative result remains unchanged. No data committed.

Reproduce this exploratory check locally with a lawfully acquired CSV, using the frozen controller:

```python
import pandas as pd
from adaptive_full_benchmark import fit, sample_history, metrics, threshold, QUANTILES
from independent_benchmark import prepare, FEATURES, paired_block_interval
from multivariate_stress import gated_predict

frame = pd.read_csv("data/kaggle/ieee_cis/train_transaction.csv",
                    usecols=["TransactionID", "TransactionDT", "isFraud", *FEATURES])
x,y,a,b,info = prepare(frame)
raw = sample_history(x[:a][y[:a]==0])
model,scores = fit(raw)
vs = model.score_samples(x[a:b])
vy = y[a:b]
q = max(QUANTILES, key=lambda z: (metrics(vy,vs<threshold(scores,z))["f1"],
                                 -metrics(vy,vs<threshold(scores,z))["fpr"], -z))
gated,trace,gates = gated_predict(model,scores,raw,x[a:b],x[b:],q,4000)
fixed = model.score_samples(x[b:]) < threshold(scores,q)
print(metrics(y[b:],fixed),metrics(y[b:],gated))
print(paired_block_interval(y[b:],fixed,gated,4000))
```

A possible external source for later evaluation is Fraud ecommerce (https://www.kaggle.com/vbinh002/fraud-ecommerce), included in Amazon Science FDB (https://github.com/amazon-science/fraud-dataset-benchmark#data-sources). FDB lists no source license; verify lawful research use and real-data provenance before loading it. Do not redistribute its personal identifiers or raw data. No files from this source were accessed in this experiment.
