# Adaptive score threshold exploration — 2026-12-10

Scope: previously inspected IEEE-CIS holdout. This is an exploratory comparison, not fresh independent evidence. No production changes or raw competition data committed. The prior negative external result and featurewise results remain intact.

The score controller uses the same fixed Isolation Forest, training-selected score bounds, and validation-selected quantile 0.05. After each full window, use the last three unlabeled score windows to estimate a threshold at the historical validation flagged rate (0.05186213747869182). Smooth halfway toward the target and clip the target to training score quantiles q/2 and min(2q,0.1). The drift-gated policy additionally requires KS statistic >= 0.1 relative to validation scores; the guarded policy also requires historical validation F1 not below baseline and FPR <= baseline + 0.002. Predictions are made before updating. All three policies are reported.

| Policy | TP | FP | FN | TN | F1 | FPR | Updates |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed | 640 | 8835 | 5485 | 162202 | 0.08205128205128205 | 0.051655489747832344 | 0 |
| Rolling | 629 | 8492 | 5496 | 162545 | 0.08251344614980978 | 0.049650075714611455 | 43 |
| Drift-gated | 651 | 8897 | 5474 | 162140 | 0.08307280035730237 | 0.05201798441272941 | 1 |
| Guarded | 640 | 8835 | 5485 | 162202 | 0.08205128205128205 | 0.051655489747832344 | 0 |

Guard rejected one proposal. Maximum score KS = 0.10180211049773652. Paired block bootstrap, 45 blocks and 5000 valid draws:

| Policy | F1 difference 95% interval | FPR difference 95% interval |
|---|---|---|
| Rolling | [-0.0012916537, 0.0024096612] | [-0.0033053806, -0.0007310959] |
| Drift-gated | [-0.0001343213, 0.0027883026] | [0.0000818629, 0.0006788828] |
| Guarded | [0, 0] | [0, 0] |

Rolling reduces FP by 343 (3.88% relative) but misses 11 additional frauds; drift-gated detects 11 more frauds at the cost of 62 extra FP. Neither has a positive lower F1 difference bound. No statistical superiority established; do not replace the deployed model on this evidence. Intervals are descriptive after prior holdout inspection, not confirmatory. No changes to original benchmark protocol.

Input: user-supplied IEEE-CIS train_transaction.csv, same archive as prior independent test; 177162 holdout rows. Baseline reproduced locally using Python 3.13.5, NumPy 2.3.5, pandas 2.2.3 and scikit-learn 1.8.0. Four focused controller assertions passed locally. To reproduce with the lawfully acquired CSV:

    python threshold_exploration.py --input data/kaggle/ieee_cis/train_transaction.csv

Next: select a candidate and freeze it before inspecting a new external dataset; separately complete PyCharm and final research review.
