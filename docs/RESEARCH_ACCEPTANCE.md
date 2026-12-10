# StreamGuard — Hồ sơ nghiệm thu nghiên cứu (10/12/2026)

## Phạm vi và kết luận
Sản phẩm kỹ thuật đã qua CI Windows/Ubuntu, Flask HTTP và Docker/Kafka. Nghiên cứu đã triển khai, thực nghiệm và so sánh các cơ chế thích nghi. Chưa chứng minh giả thuyết ưu thế trên giao dịch thực độc lập; không tuyên bố nghiệm thu cuối thay cho hội đồng/giáo viên. Không thay mô hình production bằng ứng viên thử nghiệm.

## Bằng chứng
- CI at commit 88979879e58fc1ab933f0f434f04cb2746a5cb43: https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48497790100 — 7/7 jobs, 252 tests per environment (1512 executions), zero failures/errors/skips. HTTP/Kafka verified a 166666-item zero-price order and high-quantity alert. Subsequent requirements synchronization requires a separate CI run; this is historical verified evidence, not a claim of approval of future commits.
- CI Run #9 (commit b7655dfe860e809068a09cbe657c84b8f5ac1aaa): https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48487824627 — 7/7 job; 241 test PASS mỗi môi trường Windows/Ubuntu Python 3.13, 3.14, 3.15; 1.446 lượt, không lỗi hoặc skip. Sáu job Python không có warning trong log.
- Real Dataset Benchmark: https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48460704807 — 7 CSV, 21.519.556 dòng đầu vào; lấy mẫu cho huấn luyện/đánh giá trong benchmark chính. Không gọi tất cả các dòng là giao dịch có nhãn.
- [IEEE-CIS original external experiment](IEEE_CIS_EVIDENCE.md): 590.540 dòng, 177.162 holdout; Fixed và Adaptive F1 8,2051%, 0 update. Kết quả âm giữ nguyên.
- [Featurewise](FEATUREWISE_EXPLORATION.md), [Threshold](THRESHOLD_EXPLORATION.md), [Hybrid](HYBRID_EXPLORATION.md), [Multivariate](MULTIVARIATE_STRESS.md): khám phá sau khi xem IEEE-CIS; không phải kiểm chứng độc lập mới. 50 mô phỏng controlled drift trước đó và 48 mô phỏng stress mới, không gộp thành 98 phép thử thống kê cùng giao thức.
- Ứng viên Multivariate-gated đã cố định, chưa được phê duyệt production.

## Bổ sung: đối chứng ULB đã quan sát (không phải independent)

Nguồn: Credit Card Fraud Detection.zip do người dùng cung cấp, CSV SHA-256 76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89; 284.807 dòng. Giữ 29 đặc trưng Amount/V1–V28, sắp theo Time ổn định theo thứ tự nguồn khi trùng timestamp, không dùng Time làm feature. Phân chia theo thời gian, giữ timestamp ties trong cùng partition: 156.643/42.721/85.443, số fraud 350/34/108; q=0,01. Không điều chỉnh controller, 4.000 dòng mỗi window, cập nhật sau dự đoán. Python 3.13.5 / NumPy 2.3.5 / pandas 2.2.3 / scikit-learn 1.8.0 / SciPy 1.17.0. Các module local đã đối chiếu blob: multivariate_stress.py 8d06a78523fbb420bb26088c9221abe9b994a99d, featurewise_exploration.py b8aa5dbcab1572db98085108e61ba23ee0abdc91, hybrid_exploration.py cf45c95e292ce5f3d1307969d42b979d9e78684a, independent_benchmark.py cd509ee2e2f028d5597cfbdfec8ee1239e013a84, adaptive_full_benchmark.py 69c5ffbb8ac4b3b6d7a7958b2a6451cdc7ed602c, research.py 249a6bfb7d784330ba9af3be670cdcfff40e50c5, controlled_drift.py 4baf285df9a054403225ed4d241531d82f82aa4f.

| Policy | TP | FP | TN | FN | F1 | FPR | Updates |
|---|---:|---:|---:|---:|---:|---:|---:|
| Fixed | 44 | 940 | 84395 | 64 | 0.08058608058608059 | 0.011015409855276263 | 0 |
| Multivariate-gated | 43 | 960 | 84375 | 65 | 0.0774077407740774 | 0.01124978027772895 | 21 |

20 gate hits; 21 state changes including resets; gates KS=0.09381245318352059, correlation=0.5463503511511765. Paired block bootstrap, 22 blocks, 5000 valid draws: F1 difference interval [-0.013645983661059222,0.0066912782512960605], FPR difference [-0.0007740922181803594,0.0012171961375221192]. F1 decreases, FP increases. No statistical superiority. All results are retained rather than tuning on the observed test set.

## Điều kiện đối chứng mới

- Fraud ecommerce (https://github.com/amazon-science/fraud-dataset-benchmark#data-sources): source license listed as None, original real-data provenance insufficiently verified; not downloaded.
- Xente (https://zindi.world/competitions/xente-fraud-detection-challenge): real e-commerce/payments, competition restrictions on reuse/redistribution; roughly 95,662 labeled rows (https://huggingface.co/datasets/mkbadeniyi/fraud-detection-benchmark describes count only, not an authorized acquisition route). Its 30% holdout is too small for ten 4,000-row blocks. Do not use a mirror to bypass terms.
- Public deployment logs (https://pubmed.ncbi.nlm.nih.gov/42662134/): proof-of-concept API submissions, not customer bank transactions; negative labels not individually reviewed, therefore excluded.
- No qualifying new source acquired. Need new time-ordered labeled transaction data with lawful research access and documented provenance, feature availability, and label origin. Avoid repeatedly optimizing on IEEE-CIS/ULB.

### Frozen external CLI
The controller hash and dependencies are checked. Register schema before accessing the new data. Example field names are placeholders, not a real dataset registration:

```json
{
  "source_url": "official source URL",
  "license_or_permission": "verified research permission",
  "label_origin": "verified ground truth",
  "feature_availability": "document when each feature becomes available",
  "independence_basis": "document why data is new and untouched",
  "data_kind": "real_labeled_transactions",
  "id": "transaction_id",
  "timestamp": "timestamp",
  "timestamp_kind": "iso",
  "label": "fraud_label",
  "features": ["amount", "another_predeclared_numeric_feature"]
}
```

Keep the real schema and data private if required. Save the registered schema SHA-256 before viewing raw data; PowerShell: `Get-FileHash .\schema.json -Algorithm SHA256`. Use:

```bash
python frozen_external.py --input data/kaggle/external/transactions.csv --schema schema.json --schema-sha256 REGISTERED_DIGEST
```

The runner checks exact known development CSV hashes, but changed copies or falsely attested metadata are not automatically detected. Verify independently. The criterion requires actual updates, F1 difference 95% lower bound >0 and FPR difference upper bound <=0.002, with at least ten test blocks and sufficient labels. No changes after viewing test results. Even a passing numerical criterion is conditional on provenance review, not production approval or third-party research acceptance.

## Nghiệm thu trực tiếp trên Windows/PyCharm
1. Pull latest main, back up local SQLite; use existing START_ALL.bat only. No new ZIP or launcher.
2. Open project folder in PyCharm; select the existing .venv interpreter after START_ALL prepares it.
3. Run START_ALL from Explorer or PyCharm terminal (`cmd /c START_ALL.bat`); show the interpreter version, health, normal login/setup and a new test checkout.
4. Verify Seller alert/analysis and Admin role separation. If claiming Kafka on the local machine, verify broker and analyzed transaction evidence. Save screenshots/logs with test accounts only; no credentials or customer data.
5. Reviewer records pass/fail for each action. No claim of manual acceptance without actual evidence.

## Verdict
- Technical automated acceptance: PASS for verified commit 8897987; subsequent changes need separate CI.
- Original research experiment and negative finding: completed.
- Improved adaptive candidate: implemented and tested; numerical superiority inconsistent, fresh independent validation blocked by qualifying data.
- Windows/PyCharm manual verification: pending.
- Final research acceptance: requires supervisor review; can report a negative hypothesis honestly if rubric permits.
