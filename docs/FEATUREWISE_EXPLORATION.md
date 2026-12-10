# Featurewise adaptive exploration — 2026-12-10

Scope: exploratory analysis on the previously inspected IEEE-CIS holdout. This is not a new independent experiment, a production model change, or a confirmation of superiority. The original negative independent result remains unchanged in IEEE_CIS_EVIDENCE.md.

The global median shift statistic remained zero in the 44 eligible windows. Individual feature threshold hits (0.5 training IQR): C1=19, C2=24, C5=1, C13=1, C14=1, D10=1. These are counts relative to the initial reference, not counts of applied updates.

Two bounded featurewise location-correction policies were compared with the same fixed Isolation Forest and threshold (quantile 0.05). Corrections are bounded by two training IQRs; degenerate-IQR features are not shifted. Each window is predicted before adaptation. Guarded corrections require validation F1 no lower than baseline and validation FPR no more than 0.002 above baseline. No holdout label enters update decisions.

| Policy | TP | FP | FN | TN | F1 | FPR | Updates |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed | 640 | 8835 | 5485 | 162202 | 0.08205128205128205 | 0.051655489747832344 | 0 |
| Featurewise | 641 | 8820 | 5484 | 162217 | 0.08225330424740152 | 0.05156778942567982 | 28 |
| Guarded featurewise | 640 | 8826 | 5485 | 162211 | 0.08209864665512154 | 0.05160286955454083 | 8 |

Guard rejected 19 proposals. Paired block bootstrap (45 blocks, 5000 draws) descriptive F1 differences: featurewise [0.0000279061, 0.0005008115]; guarded [0.0000118871, 0.0000912359]. FPR differences: featurewise [-0.0001552733, -0.0000292100]; guarded [-0.0001034728, -0.0000118933]. These intervals are exploratory and do not establish independent statistical superiority after method development on inspected data. Absolute gains are very small.

Input: same user-supplied IEEE-CIS CSV, SHA-256 3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642. 177162 holdout transactions; no raw data committed. Local Python 3.13.5 analysis. Four focused unit tests passed locally.

Reproduce with the officially acquired CSV: 

    python featurewise_exploration.py --input data/kaggle/ieee_cis/train_transaction.csv

A fresh untouched labeled dataset and a frozen evaluation protocol are required for further confirmation. Do not deploy this research candidate automatically or claim that it improves real-world fraud detection at scale.
