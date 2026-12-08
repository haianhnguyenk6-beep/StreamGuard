# NCKH methodology and results guide

## Goals

Study unsupervised anomaly detection in transaction streams, compare Isolation Forest with LOF and One-Class SVM under a chronological split, track data distribution changes (PSI, KS), and evaluate Fixed, Periodic and Drift-triggered adaptation policies without future-data leakage.

## Three independent datasets

| Dataset | Source / columns | Meaningful results | What must not be claimed |
|---|---|---|---|
| Online Retail | Kaggle `carrie1/ecommerce-data`; InvoiceNo, Quantity, InvoiceDate, UnitPrice, CustomerID | Invoices grouped into purchase transactions; unsupervised flagged rate, drift | **No fraud labels**, so F1/Recall are N/A. Timestamps often minute-level. GBP values are not VND |
| Credit Card Fraud Detection | Kaggle `mlg-ulb/creditcardfraud`; Time, Amount, V1–V28, Class | Precision, Recall, F1, FPR with published `Class` benchmark | No customer ID, so cannot check 5 purchases from one user in 60 seconds |
| Cosmetics Shop | Kaggle `mkechinov/ecommerce-events-history-in-cosmetics-shop`; event_time, event_type, user_id, user_session, price | Purchase-event frequency, drift and unsupervised statistics | The dataset has no verified order ID; session-second groups are **proxies**, not verified independent orders |

Each dataset uses its own feature domain and its own model; values and units are never silently pooled. The website production/demo model uses VND only.

## Algorithm comparison

1. Inspect input schema and preprocess with explicit counters for excluded rows.
2. Split **chronologically**, earliest 70% for model fitting and later 30% for evaluation. Test windows are never included in baseline training.
3. Use the same capped baseline/train subset for Isolation Forest, Local Outlier Factor (novelty=True) and One-Class SVM; StandardScaler fitted only on baseline.
4. Where the Credit Card data contain a label, filter the baseline to known normal examples (semi-supervised **normal-only baseline**); only then calculate precision/recall/F1/FPR on held-out labeled rows. The filtering is disclosed and is not a purely label-blind training protocol.
5. For Online Retail and Cosmetics, leave all supervised metrics **null**, rather than guessing.
6. Compare anomaly rate, fit/prediction time, PSI/KS drift flags and prequential adaptive policies. Under prequential evaluation, a window is predicted **before** it is allowed to update the model.
7. Check statistical reliability over multiple seeds/periods before making strong conclusions. Current CLI comparison provides descriptive metrics, not guaranteed confidence intervals or a proof of superiority.

Default research cap is **200,000 raw rows per file**, chosen to keep a student computer responsive. This marks `truncated=true` and the overall status `research_complete=false`. To scan the entire data file explicitly, use `set STREAMGUARD_RESEARCH_MAX_ROWS=0` in Windows CMD or `$env:STREAMGUARD_RESEARCH_MAX_ROWS='0'` in PowerShell, then run `python research.py`. The model fit and test subsets remain capped at 2,500 and 6,000 rows respectively; thus even full-source processing is not an exhaustive model evaluation.

## Files produced

```text
reports/research/
  RUN_STATUS.md
  RUN_STATUS.json
  retail/evidence.json
  retail/model_comparison.csv
  retail/model_comparison.svg
  retail/drift_windows.csv
  retail/adaptation_policies.csv
  credit/...
  cosmetics/...
```

Every dataset result records its exact input SHA-256; missing files are marked **MISSING**, and errors are **ERROR**, not fabricated success. Generated SVG charts show real F1 for labeled Credit Card or flagged rate for unlabeled sources, with explicit labels.

## Velocity (5 transactions / 60 seconds)

For **real site orders**, each `order_id` / `transaction_id` is distinct and counted per customer in SQLite. Repeated Kafka events do not add a transaction twice. For Cosmetics, events may include multiple product lines per purchase and no reliable order number; the proxy groups by `(user, session, second)` and must not be reported as an exact order-velocity ground truth.

## Reporting caveats

- A raw Isolation Forest score **is not fraud probability**.
- Increased anomaly rate after drift does not automatically mean improved fraud detection.
- F1 is not available for data lacking validated labels.
- Docker/Kafka throughput and CPU/RAM must come from measured deployments; local offline prediction time is not a Kafka latency claim.
- Adaptive updates learn only past normal website transactions and are auditable; this does not guarantee that they improve performance in every scenario.

## Chế độ báo cáo chính thức và bản thảo Word

Để đọc toàn bộ CSV gốc, dùng `python research.py --full --out reports/research`, sau đó `python acceptance.py` và `python build_research_report.py`. Lưu ý: "PROCESSED" chỉ có nghĩa **tệp cục bộ** vượt qua kiểm tra cấu trúc/dung lượng và không bị cắt; SHA-256 giúp phát hiện tệp thay đổi, **không xác thực được nguồn Kaggle**. Ngay cả khi cả ba nguồn được xử lý, cần kiểm chứng chức năng website và Kafka trên máy thật trước khi nghiệm thu.

## Deep audit evidence restrictions (08/12/2026)

- Cosmetics data distributed by Kaggle spans Oct 2019 to Feb 2020. The code now evaluates all five monthly CSVs when present; otherwise the default October file remains **SCOPE_LIMITED**, even when all its rows are read. A five-file SHA-256 manifest hash binds names and file content, not authenticity.
- Credit Card Class=1 scoring windows without positives do not have an interpretable Recall/F1 value; use N/A, with `test_positive_count=0`.
- `verify_stream.py` now requires BOTH producer publish via Kafka and Kafka consumer-specific `analysis_via=kafka`. This reduces false positives from prior inline processing. It is still not independently authenticated broker evidence.
- `stream_metrics.py` records SQLite arrival rate separately; verified Kafka throughput and load-test CPU/RAM remain N/A without a real instrumented run.
