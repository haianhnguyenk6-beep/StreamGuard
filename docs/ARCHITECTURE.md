# Architecture and technology decisions

## Basis and unresolved design points

Source documents: `reference/Dac_ta_yeu_cau_phan_mem.docx` and `reference/Prompt_xay_dung_website.docx`. The user had previously established a Windows/PyCharm, Python/Flask, SQLite, Isolation Forest, Kafka workflow. This independent project adopts that previously discussed stack, *not* an undocumented new requirement. The original second Word file asks to propose technology and discuss trade-offs before choosing it; the trade-offs are listed here.

| Layer | Choice | Reason / limitation |
|---|---|---|
| Frontend | Jinja templates + CSS + minimal JavaScript | Small dependency set, approachable for students; less interactive than a SPA |
| Backend | Flask + Waitress | Easy routes, forms, RBAC, Windows-friendly; Flask's dev server is not deployed |
| Data | SQLite with foreign keys, WAL, server-side transaction and unique IDs | Simple one-file DB; limited high-concurrency write scalability |
| ML | scikit-learn Isolation Forest | Unsupervised primary model; decision score is NOT fraud probability |
| Model comparator | LOF (novelty) + One-Class SVM | Same chronological train/test split; CPU-heavy on large datasets |
| Live streaming | Kafka publisher + consumer, persistent outbox | Real event path without Spark/Flink; less scalable than distributed stream processing |
| Distribution monitoring | PSI and KS; automatic retraining gated by past normal examples | Conservative adaptation; not proof of improved F1 without labeled studies |
| Launch | START_ALL.bat, optional Docker Compose | Friendly Windows workflow; Docker Desktop may require administrator/WSL setup |

## Live data-flow diagram

```mermaid
flowchart TD
  A[Customer submits checkout] --> B[SQLite order and transaction committed]
  B --> C{Kafka ready / configured?}
  C -->|Inline mode| F[Isolation Forest + velocity and high-quantity rules]
  C -->|Kafka mode| D[Transactional outbox]
  D --> E[Kafka publisher and broker]
  E --> G[Kafka consumer]
  G --> F
  F --> H[Persist result and model score]
  H --> I{Anomaly?}
  I -->|Yes| J[Create Seller alert]
  I -->|No| K[Normal or unscored]
  J --> L[Seller investigates and marks resolved]
  H --> M[Admin can monitor only]
  L -.-> N[Order lifecycle remains independent]
```

### Producer, consumer and idempotency

The order is persisted BEFORE a Kafka message is emitted. The outbox row contains an exact transaction ID, with `published_via` tracking Kafka versus local processing. The publisher confirms Kafka acknowledgement before marking published. The consumer records `transactions.analysis_via='kafka'` and commits its offset only after the result and alert have been saved. Historical transactions migrated from an older database keep `analysis_via='unknown'`; the verifier will NOT count them as Kafka evidence. A repeated message finds a non-pending transaction and cannot generate a duplicate alert (`alerts.transaction_id` is unique).

### Customer to order model

One checkout can contain items from different stores. It creates a separate order and transaction **for each store**, keeping Seller permissions strict. Each order has stable line items with the purchase-time price, so future catalog edits do not rewrite historical sales data.

### Velocity feature

The rule counts prior persisted transactions for the same `customer_id` inside `[time-60s, time]` plus the current transaction. `VELOCITY_THRESHOLD=5` and `VELOCITY_WINDOW_SECONDS=60` are configurable. This is a **rule-based anomaly signal** combined with the model prediction; it is not a fraud verdict. Multiple lines in the same store order count once.

### High-quantity rule

Mặc định từ 100 sản phẩm trên một giao dịch, kể cả số tiền bằng 0 hoặc Isolation Forest cho điểm bình thường. Yêu cầu vượt tồn kho được ghi nhận riêng mà không tạo đơn thành công. Luật dùng chung cho inline/Kafka; khi khởi tạo SQLite, rà soát các giao dịch cũ bị phân loại normal/unscored sai theo ngưỡng, giữ điểm AI, đơn hàng và tồn kho. Seller xử lý cảnh báo của cửa hàng; Admin giám sát.

### Model adaptation

For the online VND model, processing uses all 6 features; the current transaction is predicted and persisted **before** any retraining. Automatic PSI checks are periodic, use recent past transactions marked normal and retrain only after a drift threshold. The Admin interface is strictly monitoring-only. Model updates are logged in `model_updates`. The online controller uses amount PSI >= 0.25 and checks every 20 scored-normal records once at least 80 are available. LOF/OC-SVM, fixed comparison and improved hybrid/multivariate controllers are separate research experiments, not parallel live detectors. Startup prepares datasets only; run offline benchmarks explicitly.

### Out of scope and open decisions

The two source documents do not finalize payment gateways, shipping carrier integration, refund workflows or logistics, and explicitly exclude automatic fraud blocking, internal store staff roles and model retraining through Admin. Therefore payments are **demo-only**, shipping is a manual order status, and there is no destructive fraud automation. These choices need fresh approval before a public commercial deployment.
