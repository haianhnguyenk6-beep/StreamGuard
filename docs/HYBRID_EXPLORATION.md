# Hybrid Adaptive Learning exploration — 2026-12-10

Exploratory, not a new independent holdout. The original negative IEEE-CIS result and all earlier comparisons are retained. No production changes or raw competition data committed.

Same chronological split and Isolation Forest as IEEE_CIS_EVIDENCE.md; 177,162 holdout rows. Bounded featurewise correction (0.5 IQR gate, maximum 2 IQR) combined with a rolling score threshold (last 3 completed windows, historical validation flagged rate, half-step smoothing and training quantile bounds). Historical raw windows are rescored under the proposed shift so the score distribution uses a consistent coordinate system. Predictions precede updates. The guarded policy accepts the shift/threshold pair atomically only if validation F1 is no lower than the initial baseline and validation FPR no more than baseline + 0.002.

| Policy | TP | FP | TN | FN | F1 | FPR | Updates |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed | 640 | 8835 | 162202 | 5485 | 0.0820512821 | 0.0516554897 | 0 |
| Hybrid rolling | 635 | 8503 | 162534 | 5490 | 0.0832077573 | 0.0497143893 | 44 |
| Hybrid guarded | 648 | 8930 | 162107 | 5477 | 0.0825320003 | 0.0522109251 | 7 |

Guard rejected 37 proposals. Paired block bootstrap (45 blocks, 5000 valid draws):
- Rolling F1 difference [-0.0011814634, 0.0043268533]; FPR difference [-0.0032502455, -0.0006619762].
- Guarded F1 difference [-0.0003044256, 0.0016158968]; FPR difference [0.0003741547, 0.0007488530].

Neither F1 interval excludes zero. Rolling reduces FP by 332 but misses five additional frauds; guarded detects eight additional frauds at the cost of 95 extra false alarms. Guard constraints apply to historical validation, not future outcomes. Do not claim statistical superiority or automatic deployment. Four focused tests passed locally.

CSV SHA-256: 3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642. Local Python 3.13.5, numpy 2.3.5, pandas 2.2.3, scikit-learn 1.8.0. Local preprocessing and featurewise helpers reconstructed from GitHub behavior, not full byte-identical modules; baseline exactly reproduced. Full CI required. Reproduce with lawfully acquired CSV:

    python hybrid_exploration.py --input data/kaggle/ieee_cis/train_transaction.csv

Next: freeze one candidate and evaluation criterion before seeing a fresh labeled dataset; report all outcomes and preserve negative findings. PyCharm manual verification remains separate.
