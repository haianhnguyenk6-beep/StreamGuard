# IEEE-CIS independent dataset experiment — 2026-12-10

Status: experiment executed successfully; superiority not established. This is a retrospective external-dataset evaluation conducted by the project assistant, not third-party validation or production acceptance.

## Reproducibility

- Source: user-uploaded ieee-fraud-detection.zip; member train_transaction.csv. Origin has not been independently authenticated.
- CSV SHA-256: `3a5c83ab6b3cc13dcabe5ffa9f522307fd5f7f7b6e6f6a60c32284ca6283d642`
- Code: main commit `11861face194c992786a116a213a95ed2f05c110`; independent_benchmark.py blob `cd509ee2e2f028d5597cfbdfec8ee1239e013a84`, controlled_drift.py blob `4baf285df9a054403225ed4d241531d82f82aa4f`, adaptive_full_benchmark.py blob `69c5ffbb8ac4b3b6d7a7958b2a6451cdc7ed602c`, research.py blob `249a6bfb7d784330ba9af3be670cdcfff40e50c5`. All four blobs matched the executed files.
- Runtime: Python 3.13.5, NumPy 2.3.5, pandas 2.2.3, scikit-learn 1.8.0. Local analysis execution, not a GitHub Actions IEEE-CIS run.
- 590,540 rows, 20,663 positives, 30 features. Selected CSV member read to EOF with ZIP CRC validation; full archive not independently authenticated.
- Chronological split (rows, positives): fit 324,797 / 11,001; validation 88,581 / 3,537; holdout 177,162 / 6,125.
- Normal-only fit, training-only median imputation, validation-selected score quantile 0.05, 4,000-row windows. Same Isolation Forest and threshold in both policies; no holdout labels used for model decisions.

## Results

| Metric | Fixed | Adaptive |
|---|---:|---:|
| TP | 640 | 640 |
| FP | 8835 | 8835 |
| TN | 162202 | 162202 |
| FN | 5485 | 5485 |
| Precision | 0.06754617414248021 | 0.06754617414248021 |
| Recall | 0.10448979591836735 | 0.10448979591836735 |
| F1 | 0.08205128205128205 | 0.08205128205128205 |
| FPR | 0.051655489747832344 | 0.051655489747832344 |
| Flagged rate | 0.05348212370598661 | 0.05348212370598661 |
| Adaptation updates | 0 | 0 |

45 holdout blocks; 5,000 valid paired bootstrap draws; F1 difference 95% interval [0, 0]; FPR difference 95% interval [0, 0]. No update was triggered. Prespecified FPR margin 0.002; superiority criterion false. Conclusion: SUPERIORITY_NOT_ESTABLISHED.

The dataset is now inspected: further tuning on it is exploratory and must not be reported as a fresh independent holdout. Masked feature point-in-time availability is unverified; paired block bootstrap is approximate. This negative result is retained without threshold changes or cherry-picking. No raw competition data is included. Remaining: PyCharm GUI acceptance, new untouched evaluation if developing an improved adaptive method, data provenance/licensing review and final research review.

Reproduce locally with the officially acquired CSV (do not commit it):

```bash
python independent_benchmark.py --input data/kaggle/ieee_cis/train_transaction.csv
```
