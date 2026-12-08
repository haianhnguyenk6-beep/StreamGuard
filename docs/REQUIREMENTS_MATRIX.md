# Requirement-to-implementation matrix

Basis: **Dac_ta_yeu_cau_phan_mem.docx** (SRS chapters 1–10) and **Prompt_xay_dung_website.docx** (sections 1–10). "Implemented" means source-code coverage, **not** that a full Windows/Kafka runtime has been independently certified.

| Source | Requirement | Implementation location | Verification status |
|---|---|---|---|
| SRS Ch.2; Brief §2 | Three user roles: Customer, Seller, Admin | `storage.py`, `app.py`, `templates/base.html` | Implemented; HTTP tests supplied, not executed here |
| SRS Ch.3; Brief §2.1 | Customer registration, login/logout, profile | `app.py`: register/login/logout/account/password; `templates/auth.html`, `profile.html` | Implemented |
| SRS Ch.3 | Product catalog/search/detail | `app.py`: shop/product; `templates/shop.html`, `product.html` | Implemented |
| SRS Ch.3; Brief §2.1 | Cart and checkout, order history/status | `app.py`: cart, checkout, my_orders, detail | Implemented; transaction safety via SQLite |
| SRS Ch.4.1; Brief §2.2 | Seller overview, product/order/revenue/alert cards | `seller_dashboard`, `templates/dashboard.html` | Implemented |
| SRS Ch.4.2–4.4 | Seller products/orders/transactions, search and detail | `app.py` seller routes | Implemented; store ID scope |
| SRS Ch.4.5 | Seller receives alert, sees score/features and resolves | `analysis_service.py`, seller alerts and alert_history routes | Implemented; seller-only resolution |
| SRS Ch.4.6 | Daily/monthly completed-order revenue charts | `seller_revenue`, `templates/revenue.html` | Implemented using historical recorded order totals |
| SRS Ch.4.7 | Store profile, password change | `seller_settings`, `change_password` | Implemented; no employee management |
| SRS Ch.5.1–5.5 | Admin aggregate overview, lock users/stores, moderate products, review orders | `app.py` admin routes and `templates/admin_manage.html` | Implemented |
| SRS Ch.5.6; Brief §2.3 | Admin global transactions, filters, score/features, daily/monthly monitoring | `admin_transactions`, transaction detail, `admin_models` | Implemented; no resolve/train routes |
| SRS Ch.6; Brief §3 | Isolation Forest live analysis and raw score | `ml_engine.py`, `analysis_service.py` | Implemented; synthetic or user-trained model required |
| SRS Ch.6.4 | LOF and One-Class SVM comparison on same data | `research.py` | Implemented with chronological split and sampling disclosure |
| SRS Ch.1.3; Brief §1 | Anomaly ≠ fraud, no automatic cancel or account locking | `analysis_service.py`; separate Seller order workflow | Tested by offline domain tests |
| SRS Ch.7; Brief §4 | Relational schema, features, alerts and action history | `storage.py` | Implemented with FKs and uniqueness constraints |
| SRS Ch.8; Brief §5 | Modern role-specific responsive UI | `templates/`, `static/style.css` | Templates syntax-checked; full browser QA not done here |
| SRS Ch.9 | Password hashing, RBAC, CSRF, input checks | `security.py`, `app.py` | Implemented; security audit pending |
| SRS Ch.10 | Functional acceptance tests | `tests/` | 38 offline tests pass; HTTP acceptance pending Flask installation |
| Brief §8 | Vietnamese / English, persistent preference | `translations.py`, `/language/<lang>`, templates | Implemented for UI chrome; seller-written text stays original |
| Brief §9 | Actual website→Kafka→ML→DB→Seller alert pipeline | `kafka_worker.py`, `outbox`, `verify_stream.py`, Docker Compose | Code implemented; **live Kafka not verified here** |
| Brief §9.4 | Throughput, detection latency, CPU/RAM | `stream_metrics.py`, Docker `stats`, research comparison | Instrumentation available; live numbers not yet collected |
| Research continuity | Transaction velocity 5 in 60 seconds | `analysis_service.py`, SQLite past transactions | Offline test passed |
| Research continuity | Concept drift / adaptive model update | `adaptive_online.py`, `model_updates`, `research.py` | Implemented; live performance not proven |
| Research continuity | 3 Kaggle dataset studies | `research.py`, `download_datasets.py` | Pipelines unit-tested; original Kaggle datasets NOT downloaded here |
| Brief §7 and §10 | Sequential planning and explicit approval | `ARCHITECTURE.md`, this matrix, runbook | Architectural choices and assumptions documented; user requested full delivery in one step |

## Explicit boundaries

The source brief leaves payments and delivery processes undecided. They are demo-only/manual. It explicitly forbids Admin-side training and automated fraud punishment, so no such features are present. Spark and Flink were listed as technologies to **consider**, not mandatory; Kafka + Python consumer was chosen to avoid unnecessary complexity.

## Additional research handoff deliverables

- `acceptance.py`: test and evidence audit with dataset hash cross-check, safe status gates, offline HTML dashboard and JSON manifest.
- `report_worker.py`: single-start research orchestration; launches research, acceptance audit and editable Word draft without blocking Flask.
- `build_research_report.py`: derives tables only from evidence whose current CSV SHA-256 matches the run status; rejects stale files; missing values remain N/A.
- `technical_checks.py`: validates 17 Jinja templates, referenced endpoint names, 174 bilingual translation keys and eight product images. Static test does NOT replace live browser QA.
