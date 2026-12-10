# Ma trận đối chiếu yêu cầu StreamGuard — 10/12/2026

**Tên đề tài:** Nghiên cứu và xây dựng hệ thống phát hiện bất thường trên luồng dữ liệu giao dịch có khả năng thích nghi với sự phân bố dữ liệu.

Căn cứ: tám nhóm requirements người thực hiện cung cấp ngày 10/12/2026, cùng đặc tả SRS và brief trong thư mục reference. Mỗi dòng dưới đây là phạm vi triển khai; không thay thế nghiệm thu trực tiếp hay kiểm toán bảo mật độc lập. Mã nguồn nền đã qua [CI Run #12](https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48497790100) tại commit 88979879e58fc1ab933f0f434f04cb2746a5cb43 (7/7 job, 252/252 test mỗi môi trường, 0 fail/error/skip). Thay đổi sau commit đó cần CI mới.

## 1. Xây dựng hệ thống website thương mại điện tử

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Website mô phỏng môi trường giao dịch thực tế | app.py, templates/, static/ | Flask/Waitress; thanh toán COD/bank demo, không có cổng thanh toán thật |
| Đăng ký, đăng nhập, phân quyền | app.py, security.py, storage.py | Customer/Seller đăng ký; Admin thiết lập riêng; RBAC, CSRF đã kiểm thử HTTP |
| Customer, Seller, Admin | app.py, templates/base.html | Ba nhóm chức năng riêng; Seller chỉ quản lý cửa hàng mình |
| Quản lý sản phẩm, giỏ hàng, đơn hàng, lịch sử, doanh thu | app.py, order_service.py, transaction_service.py | Đã triển khai; doanh thu từ đơn hoàn thành, trạng thái giao hàng mô phỏng |
| Giám sát cảnh báo bất thường | analysis_service.py, purchase_monitor.py, templates/transaction_detail.html | Seller xử lý cảnh báo của mình; Admin chỉ giám sát; yêu cầu vượt tồn kho ghi riêng, không giả lập đơn thành công |

## 2. Xây dựng hệ thống xử lý luồng dữ liệu

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Apache Kafka tiếp nhận và xử lý | kafka_worker.py, compose.yaml | Transactional outbox, producer acks=all, consumer xử lý rồi commit; CI Kafka thật đã PASS |
| Thu thập, tiền xử lý, phân tích | app.py, analysis_service.py, ml_engine.py, research.py | Sáu đặc trưng website và pipeline riêng theo dataset |
| Lưu SQLite | storage.py | Đơn, giao dịch, outbox, cảnh báo, lịch sử, model_updates |
| Dự phòng khi Kafka không khả dụng | app.py:stream_mode, pending_inline_ids, start_addons.py | START_ALL dùng STREAM_MODE=auto, chọn inline nếu thiếu worker/broker; thu hồi pending khi checkout inline. Compose đặt Kafka tường minh thì pending chờ broker khôi phục; chưa chứng minh failover tự động trong mọi chế độ |

## 3. Phát hiện bất thường bằng AI

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Isolation Forest | ml_engine.py, analysis_service.py | Mô hình chính trực tiếp; baseline demo huấn luyện dữ liệu mô phỏng VND, không giả danh mô hình Kaggle |
| Local Outlier Factor (LOF) | research.py, ml_engine.py:compare_models | Benchmark ngoại tuyến, không chạy đồng thời khi checkout |
| One-Class SVM | research.py, ml_engine.py:compare_models | Benchmark ngoại tuyến |
| Từ 5 giao dịch/60 giây | app.py, analysis_service.py | Đếm giao dịch đã ghi nhận theo customer_id; mặc định 5/60; một checkout nhiều cửa hàng tạo nhiều giao dịch |
| Số lượng mua lớn | analysis_service.py, storage.py, compose.yaml | Mặc định >=100 sản phẩm/giao dịch, bất kể số tiền hay điểm AI; hồi phục cảnh báo cũ; CI HTTP và Kafka đã thử 166666 sản phẩm giá 0 |
| Phân tích đặc trưng và hành vi | ml_engine.py:FEATURES | Quantity, UnitPrice, TotalAmount, Hour, Frequency, CustomerAverageAmount |
| Tự tạo cảnh báo để Seller xử lý | analysis_service.py, app.py, alerts/alert_history | OR giữa hai luật và Isolation Forest; lỗi/thiếu mô hình không làm mất cảnh báo luật; không tự hủy đơn |

## 4. Thích nghi với thay đổi phân bố dữ liệu

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Concept Drift | research.py, controlled_drift.py, multivariate_stress.py | PSI/KS theo dõi covariate shift, nghiên cứu drift; không coi tín hiệu phân phối là chứng minh concept drift |
| Adaptive Learning | adaptive_online.py | Mặc định bật; không có chế độ Fixed Learning riêng cho người dùng website |
| Cập nhật mô hình từ dữ liệu mới | adaptive_online.py, model_updates | Từ 80 giao dịch được chấm normal, kiểm tra mỗi 20, PSI amount >=0.25 thì fit lại từ tối đa 240 giao dịch normal đã lưu; dự đoán trước, cập nhật sau |
| Kịch bản có kiểm soát | controlled_drift.py, multivariate_stress.py | 50 controlled-drift + 48 synthetic stress runs theo hai giao thức riêng |
| Fixed Model vs Adaptive Model | adaptive_full_benchmark.py, independent_benchmark.py, research.py | Đối chứng bắt buộc cho nghiên cứu, tách khỏi startup website |
| Duy trì hiệu quả khi phân bố thay đổi | docs/IEEE_CIS_EVIDENCE.md, docs/MULTIVARIATE_STRESS.md, docs/RESEARCH_ACCEPTANCE.md | Cải thiện ở một số mô phỏng; kết quả thật không đồng nhất; chưa chứng minh ưu thế thống kê. Ứng viên nghiên cứu chưa triển khai production |

## 5. Dữ liệu thực tế

| Yêu cầu | Vị trí triển khai | Bằng chứng |
|---|---|---|
| Online Retail | prepare_datasets.py, dataset_manager.py, research.py | 541909 dòng, 1 CSV; nhóm invoice; không có nhãn fraud |
| Credit Card Fraud Detection | cùng pipeline | 284807 dòng, 1 CSV; có Class; không có customer ID để kiểm chứng velocity cá nhân |
| E-commerce Events History in Cosmetics Shop | cùng pipeline | 20692840 dòng, 5 CSV; nhóm sự kiện purchase ước tính; không có nhãn fraud |
| Tổng quy mô >21,5 triệu bản ghi/7 CSV | Git LFS manifest, workflow real-benchmark | 21519556 dòng đầu vào; [benchmark PASS](https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48460704807); không phải toàn bộ mẫu huấn luyện |
| Nghiên cứu hành vi, tần suất, bất thường, đánh giá | research.py | Riêng mỗi miền dữ liệu, không gộp đơn vị tiền; retail/cosmetics chỉ dùng chỉ số không nhãn, frequency proxy có giới hạn |

IEEE-CIS là đối chứng bổ sung (590540 bản ghi), không thay thế ba bộ yêu cầu và không công bố CSV cuộc thi. Nguồn và quyền phân phối phải được xác nhận trước khi chia sẻ dữ liệu.

## 6. Thực nghiệm và đánh giá

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| So sánh thuật toán ML | research.py | Isolation Forest, LOF, OC-SVM cùng chia tập theo thời gian; train/test có giới hạn mẫu |
| Fixed/Adaptive | adaptive_full_benchmark.py, controlled_drift.py, independent_benchmark.py | So sánh ngoại tuyến; lưu cả kết quả tốt và xấu |
| Mô phỏng giao dịch bất thường | demo_data.py, tests/, inline_http_smoke.py, kafka_live_smoke.py | Mô hình demo, kiểm thử số lượng lớn/velocity; dữ liệu mô phỏng không phải giao dịch thật |
| Thay đổi phân bố | controlled_drift.py, multivariate_stress.py | Stationary, abrupt, gradual, recurring, anomaly-only, sparse/scale/correlation |
| Precision, Recall, F1, FPR | research.py, adaptive_full_benchmark.py | Chỉ tính khi có nhãn phù hợp; N/A khi không xác định được |
| Quy trình benchmark và lưu kết quả | report_worker.py, research.py, .github/workflows/real-benchmark.yml | Chạy chủ động ngoài website; JSON, CSV, SVG, artifact, SHA-256; không chạy đối chứng tự động khi mở demo |

## 7. Bảo mật và quản trị

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Phân quyền Customer/Seller/Admin | app.py, storage.py | RBAC và store scope; HTTP role restriction PASS |
| Khởi tạo/thay thế Admin | storage.py, admin_recovery.py, START_ALL.bat | Setup một lần; thay thế có xác nhận, backup SQLite |
| Kiểm soát quyền truy cập | security.py, app.py | Hash mật khẩu, CSRF, truy vấn tham số; chưa kiểm toán bảo mật độc lập |
| Hạn chế đơn trùng | storage.py, app.py:checkout | Unique checkout_id/customer_id/store_id và transaction SQLite |
| Lịch sử cảnh báo | alert_history, app.py | Lưu tạo/xử lý cảnh báo; hồi phục luật số lượng lớn không tạo trùng hoặc mở lại cảnh báo đã xử lý |
| Không tự kết luận gian lận, khóa tài khoản hoặc hủy đơn | analysis_service.py, app.py | Cảnh báo tách biệt vòng đời đơn hàng; thao tác quản trị thủ công không do AI kích hoạt |

## 8. Đóng gói và triển khai

| Yêu cầu | Vị trí triển khai | Phạm vi/bằng chứng |
|---|---|---|
| Python, Flask, SQLite, Kafka | requirements.txt, app.py, storage.py, kafka_worker.py | Đã triển khai |
| Docker | Dockerfile, compose.yaml | CI real Kafka PASS |
| Python 3.13–3.15, ưu tiên 3.13 | python_compat.py, START_ALL.bat | 6 môi trường Windows/Ubuntu PASS; không hỗ trợ 3.16 |
| START_ALL.bat | START_ALL.bat, start_all.py | Một launcher; smoke Windows PASS |
| Tự tạo venv, cài thư viện | start_all.py, start_addons.py | Cài web trước, AI sau; yêu cầu Python đã cài, có Internet khi thiếu thư viện |
| Tự tìm và chuẩn bị dữ liệu nghiên cứu | prepare_datasets.py, dataset_manager.py, report_worker.py --prepare-only | Tìm ZIP cục bộ/Downloads, xác minh SHA-256, nhập 7 CSV; không tự chạy benchmark hoặc tải dữ liệu trái điều khoản |
| Mã nguồn GitHub | repository main, .gitattributes | Git LFS cho 3 ZIP; không commit SQLite/secret/CSV IEEE-CIS |
| GitHub Actions | .github/workflows/ | Kiểm thử tự động trên 6 môi trường và Kafka; benchmark riêng |

## Nghiệm thu trực tiếp

Chạy START_ALL.bat sau khi cập nhật main và dừng tiến trình cũ. Dùng tài khoản test để trình diễn Customer mua bình thường, mua >=100 sản phẩm có đủ tồn kho, 5 giao dịch/60 giây, Seller xử lý cảnh báo, Admin giám sát; nếu Docker bật thì đối chiếu TX ID với Kafka logs. Kiểm tra PyCharm, giao diện trình duyệt và nhật ký thực tế. Không trình bày mô hình có ưu thế thống kê khi chưa đủ bằng chứng.

Các yêu cầu bổ sung từ SRS: UI Việt/Anh, quản lý hồ sơ, phân trang/lọc giao dịch, đo thông lượng/độ trễ, thao tác quản trị thủ công. Instrumentation không đồng nghĩa có số đo tải production. Thanh toán, logistics, Spark/Flink và kiểm toán thương mại không thuộc phạm vi demo bắt buộc. Xem [kiến trúc](ARCHITECTURE.md), [triển khai](DEPLOYMENT.md), [phương pháp](RESEARCH_METHOD.md), [hồ sơ nghiệm thu](RESEARCH_ACCEPTANCE.md).
