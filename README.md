# StreamGuard

Hệ thống thương mại điện tử tích hợp phát hiện bất thường trên luồng giao dịch và nghiên cứu thích nghi với sự thay đổi phân phối dữ liệu.

## Chức năng

- Customer: đăng ký, đăng nhập, giỏ hàng, đặt hàng, lịch sử.
- Seller: quản lý sản phẩm, đơn hàng, doanh thu và cảnh báo.
- Admin: giám sát toàn hệ thống; không xử lý cảnh báo thay Seller.
- Isolation Forest chạy trực tiếp với Adaptive Learning; Local Outlier Factor và One-Class SVM phục vụ benchmark; kết hợp luật 5 giao dịch/60 giây và số lượng lớn.
- SQLite, Flask/Waitress, Kafka (khi broker sẵn sàng); xử lý inline khi Kafka không khả dụng.
- Thực nghiệm ngưỡng, drift, adaptive learning và đối chứng mô hình cố định.

Cảnh báo bất thường không phải kết luận gian lận. Hệ thống không tự hủy đơn hoặc khóa tài khoản.

## Khởi động

1. Cài một bản CPython 3.13, 3.14 hoặc 3.15 (khuyến nghị 3.13). Python 3.16 không được hỗ trợ.
2. Trên Windows, mở thư mục dự án và nhấp đúp `START_ALL.bat`. Có thể mở cùng thư mục bằng PyCharm. Không cần nhập lệnh Terminal để mở website.
3. Lần đầu, thiết lập Admin tại http://127.0.0.1:5000/setup. Nếu tạo cửa hàng mẫu, chọn mật khẩu Seller tối thiểu 10 ký tự; email mẫu là `seller-demo@localhost.test`.
4. Sau khi đã có Admin, START_ALL mở http://127.0.0.1:5000/login. Admin có thể đăng nhập riêng tại http://127.0.0.1:5000/admin/login; quyền được kiểm tra từ database. Docker Desktop là tùy chọn; nếu Docker Engine sẵn sàng, launcher sẽ thử khởi chạy Kafka.

Launcher tự chuẩn bị môi trường ảo và thư viện web; phần AI và nghiên cứu chạy riêng. Website sử dụng Isolation Forest với Adaptive Learning tự động khi đủ điều kiện; không có chế độ Fixed Learning để người dùng lựa chọn. Đối chứng Fixed/Adaptive được giữ riêng cho nghiên cứu ngoại tuyến, không tự chạy khi mở website. Tiến trình nền chỉ tự chuẩn bị dữ liệu (`report_worker.py --prepare-only`); không tự chạy benchmark, pytest hoặc tạo báo cáo Word khi mở demo. Lần đầu có thể cần Internet. Không tự cài Python/Docker, không yêu cầu quyền quản trị. Nhấp lại launcher khi website đang hoạt động sẽ mở lại trang hiện có.

Nếu quên email hoặc mật khẩu Admin, chạy `START_ALL.bat --admin-recovery` trong thư mục dự án. Chức năng chỉ chạy cục bộ, liệt kê email Admin và cho phép đặt mật khẩu mới theo xác nhận; không đọc được mật khẩu cũ. Không chia sẻ database hoặc đưa thông tin tài khoản lên GitHub.

## Cấu trúc

| Thành phần | Mục đích |
|---|---|
| `app.py`, `templates/`, `static/` | Website |
| `storage.py`, `*_service.py`, `purchase_monitor.py` | Dữ liệu và nghiệp vụ |
| `ml_engine.py`, `adaptive_online.py` | Phát hiện bất thường, thích nghi |
| `kafka_worker.py`, `stream_metrics.py` | Streaming |
| `research.py`, `adaptive_full_benchmark.py`, `controlled_drift.py`, `credit_sensitivity.py`, `independent_benchmark.py`, `frozen_external.py` | Thực nghiệm |
| `START_ALL.bat`, `start_all.py`, `start_addons.py`, `python_compat.py` | Khởi động và môi trường |
| `tests/`, `.github/workflows/` | Kiểm thử và CI |
| `docs/` | Kiến trúc, đặc tả và phương pháp |
| `data/`, `models/`, `reports/` | Dữ liệu, mô hình và kết quả cục bộ |

## Dữ liệu nghiên cứu

Giữ ba ZIP gốc trong thư mục Downloads hoặc cùng thư mục chứa thư mục StreamGuard. Khi mở `START_ALL.bat`, hệ thống tự tìm, kiểm tra SHA-256 và sao chép vào `data/incoming/` (chấp nhận tên có hậu tố `(1)`, `(2)`...). Không cần giải nén hoặc ghép các ZIP. Nếu dữ liệu thiếu/sai, website vẫn có thể mở nhưng benchmark không chạy; xem `reports/desktop/EXTRAS_STATUS.json` và `research.log`. Các ZIP hợp lệ đã có được giữ nguyên.

- `Online Retail.zip` ([nguồn](https://www.kaggle.com/datasets/carrie1/ecommerce-data))
- `Credit Card Fraud Detection.zip` ([nguồn](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud))
- `Cosmetics Shops.zip` ([nguồn](https://www.kaggle.com/datasets/mkechinov/ecommerce-events-history-in-cosmetics-shop))

Cosmetics có thể dùng đủ năm CSV từ tháng 10/2019 đến tháng 02/2020. Ba ZIP gốc trong `data/incoming/` được phép commit qua Git LFS sau khi xác nhận quyền phân phối; CSV đã giải nén, database, mô hình huấn luyện, khóa phiên, cache và log không được commit. CSV `SYNTHETIC_vnd_baseline.csv` chỉ phục vụ demo, không phải dữ liệu Kaggle.

## Kiểm thử và nghiên cứu

Luật số lượng lớn mặc định từ 100 sản phẩm mỗi giao dịch, không phụ thuộc số tiền hoặc điểm AI. Giao dịch cũ bị bỏ sót được rà soát khi khởi tạo cơ sở dữ liệu. Không hủy đơn, không tạo cảnh báo trùng. Ngưỡng `HIGH_QUANTITY_THRESHOLD` dùng chung trong Docker web/publisher/consumer.

Các lệnh dưới đây dành cho nhà phát triển, không bắt buộc để mở website bằng START_ALL.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python strict_tests.py
python inline_http_smoke.py
python research.py --full
python adaptive_full_benchmark.py
python controlled_drift.py
python acceptance.py
# Hoặc chạy cả quy trình nghiên cứu và tạo báo cáo:
python report_worker.py
```

Docker Compose (môi trường thử nghiệm cục bộ):

```bash
docker compose up -d --build --wait
docker compose exec -T web python demo_data.py
docker compose ps
```

### Bằng chứng kiểm thử ngày 10/12/2026

- [CI đã xác minh](https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48497790100), commit `8897987`: 7/7 job PASS; 252 test PASS, 0 FAIL, 0 ERROR, 0 SKIP trên mỗi môi trường Python 3.13–3.15 Windows/Ubuntu (1.512 lượt). Bản đồng bộ requirements sau commit này cần lượt CI riêng. Flask loopback HTTP, Windows START_ALL và Docker/Kafka end-to-end đã chạy thực tế trong CI.
- [Real Dataset Benchmark](https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48460704807): xác minh ba ZIP, nhập đủ bảy CSV, xử lý 21.519.556 dòng đầu vào, tái lập đối chứng Credit Card và 50 phép thử drift mô phỏng. Benchmark chính vẫn lấy mẫu khi huấn luyện/đánh giá; không đồng nghĩa mọi mô hình được huấn luyện trên tất cả dòng.
- [Artifact benchmark](https://github.com/haianhnguyenk6-beep/StreamGuard/actions/runs/48460704807/artifacts/16361226858). Artifact phụ thuộc thời hạn lưu giữ GitHub.
- Không còn cảnh báo Node.js 20 trong log của sáu job Python ở lượt CI đã xác minh. Không dùng test bị skip hoặc health check đơn lẻ để chứng nhận nghiệm thu.

### Nghiệm thu PyCharm (thực hiện trên máy Windows)

1. Mở thư mục repository bằng File > Open. Chọn Python 3.13–3.15 hoặc interpreter môi trường ảo do START_ALL tạo.
2. Chạy START_ALL.bat trong Terminal của PyCharm (PowerShell: `cmd /c START_ALL.bat`). Kiểm tra website, đăng nhập đúng vai trò, tạo đơn hàng và xem trạng thái phân tích.
3. Lưu ảnh phiên bản interpreter, giao diện website và giao dịch thử. Không chụp mật khẩu, token, dữ liệu cá nhân hoặc khóa phiên. Windows CI không thay thế kiểm thử IDE trực tiếp.

### Đối chứng độc lập IEEE-CIS

Tải riêng `train_transaction.csv` từ [nguồn chính thức](https://www.kaggle.com/competitions/ieee-fraud-detection/data) sau khi chấp nhận điều khoản. Không commit CSV hoặc ZIP này lên repository Public. Đặt CSV tại `data/kaggle/ieee_cis/train_transaction.csv` (đã nằm trong vùng Git ignore). Với môi trường đã cài requirements-dev, chạy:

```bash
python independent_benchmark.py --input data/kaggle/ieee_cis/train_transaction.csv
```

Kết quả tổng hợp tại `reports/research/independent_ieee/evidence.json`. Quy trình chia theo thời gian, chỉ tính tham số tiền xử lý từ tập huấn luyện, không đưa nhãn holdout vào dự đoán hoặc cập nhật. Tiêu chí đã cố định: có cập nhật thực sự, cận dưới khoảng tin cậy bootstrap theo block 95% của chênh lệch F1 lớn hơn 0, cận trên của chênh lệch FPR không vượt 0,002. Đây là tiêu chí của phép đối chứng này, không phải chuẩn chung. Không điều chỉnh theo kết quả holdout rồi tuyên bố độc lập.

**Trạng thái:** đối chứng IEEE-CIS đã chạy trên 590.540 dòng, với 177.162 giao dịch holdout; F1 cố định và adaptive ban đầu bằng nhau (8,2051%), không có cập nhật. [Bằng chứng IEEE-CIS](docs/IEEE_CIS_EVIDENCE.md). Dữ liệu IEEE-CIS và ULB hiện là dữ liệu phát triển, không được gọi là đối chứng mới cho các cải tiến tiếp theo.

### Kết luận nghiên cứu và nghiệm thu

[Hồ sơ tổng hợp nghiệm thu](docs/RESEARCH_ACCEPTANCE.md) phân biệt kết quả CI, dữ liệu thật, mô phỏng và giới hạn nghiên cứu. [Multivariate-gated Hybrid](docs/MULTIVARIATE_STRESS.md) cải thiện F1 trong một số kịch bản mô phỏng, nhưng trên IEEE-CIS đã quan sát chỉ cải thiện số học, trên ULB đã quan sát lại giảm F1. Chưa chứng minh ưu thế thống kê trên giao dịch thực độc lập. Không triển khai ứng viên này mặc định trên website.

Cổng đối chứng tiếp theo: `frozen_external.py`. Cần xác minh nguồn, giấy phép, nhãn thật, đặc trưng có sẵn tại thời điểm giao dịch và tập dữ liệu chưa từng sử dụng; đăng ký schema trước khi đọc dữ liệu. Không tải hoặc commit dữ liệu chưa rõ quyền sử dụng. Kết quả số học không tự xác nhận nguồn gốc hoặc nghiệm thu. Kiểm thử PyCharm trực tiếp và phê duyệt cuối của giáo viên vẫn cần thực hiện.

## Nhật ký và tài liệu

- `reports/desktop/`: startup, cài thư viện, web, Kafka.
- `reports/research/`: số liệu benchmark, manifest và đối chứng.
- `reports/acceptance/`: báo cáo kiểm chứng.
- [Kiến trúc](docs/ARCHITECTURE.md) · [Triển khai](docs/DEPLOYMENT.md) · [Ma trận yêu cầu](docs/REQUIREMENTS_MATRIX.md) · [Phương pháp nghiên cứu](docs/RESEARCH_METHOD.md) · [An toàn và giới hạn](docs/SECURITY_AND_LIMITATIONS.md).

Sao lưu dữ liệu cục bộ trước khi nâng cấp. Khuyến nghị repository private cho đến khi xác nhận quyền công bố đặc tả và tài nguyên. Đã có bằng chứng Windows START_ALL, Flask và Kafka trong CI; chưa kiểm thử PyCharm trực tiếp hoặc chứng minh Adaptive Learning vượt mô hình cố định trên dữ liệu thực độc lập.

## GitHub và Git LFS

Tạo repository Private `StreamGuard` trống (không khởi tạo README). Cài Git for Windows kèm Git LFS. Sau khi START_ALL tự chuẩn bị dữ liệu, kiểm tra và push:

```bash
python prepare_datasets.py
python verify_datasets.py
git lfs install
git init -b main
git add .
git lfs ls-files
git commit -m "Initial StreamGuard release with research datasets"
git remote add origin https://github.com/haianhnguyenk6-beep/StreamGuard.git
git push -u origin main
```

Chỉ push khi `git lfs ls-files` hiển thị đủ ba ZIP và đã xác nhận quyền lưu trữ/phân phối dữ liệu. Không tạo token trong dự án. Đăng nhập qua Git Credential Manager hoặc GitHub Desktop.

Workflow `StreamGuard - Real Dataset Benchmark` chạy khi chọn Run workflow trong Actions hoặc khi file workflow này thay đổi trên main; nó tải LFS, xác minh SHA-256, nhập đủ bảy CSV, chạy benchmark và lưu artifact. CI thông thường không tải các ZIP LFS. Git LFS có hạn mức lưu trữ/băng thông; kiểm tra billing và ngân sách trước khi chạy lặp lại. Manifest là bằng chứng đồng nhất với lần benchmark trước, không xác thực độc lập nguồn Kaggle.

### Replace local administrator
Stop the old website, then run `START_ALL.bat --replace-admin`. Confirm with `REPLACE` and enter the new administrator credentials. The previous administrators are removed or locked if referenced by history, and a local SQLite backup is saved. Run `START_ALL.bat` normally afterward. Never commit the database or its backup.
