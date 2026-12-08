# StreamGuard

Hệ thống thương mại điện tử tích hợp phát hiện bất thường trên luồng giao dịch và nghiên cứu thích nghi với sự thay đổi phân phối dữ liệu.

## Chức năng

- Customer: đăng ký, đăng nhập, giỏ hàng, đặt hàng, lịch sử.
- Seller: quản lý sản phẩm, đơn hàng, doanh thu và cảnh báo.
- Admin: giám sát toàn hệ thống; không xử lý cảnh báo thay Seller.
- Isolation Forest, Local Outlier Factor, One-Class SVM; luật tần suất 5 giao dịch/60 giây và giám sát số lượng mua lớn.
- SQLite, Flask/Waitress, Kafka (khi broker sẵn sàng); xử lý inline khi Kafka không khả dụng.
- Thực nghiệm ngưỡng, drift, adaptive learning và đối chứng mô hình cố định.

Cảnh báo bất thường không phải kết luận gian lận. Hệ thống không tự hủy đơn hoặc khóa tài khoản.

## Khởi động

1. Cài một bản CPython 3.13, 3.14 hoặc 3.15 (khuyến nghị 3.13). Python 3.16 không được hỗ trợ.
2. Trên Windows, mở thư mục dự án và nhấp đúp `START_ALL.bat`. Có thể mở cùng thư mục bằng PyCharm. Không cần nhập lệnh Terminal để mở website.
3. Lần đầu, thiết lập Admin tại http://127.0.0.1:5000/setup. Nếu tạo cửa hàng mẫu, chọn mật khẩu Seller tối thiểu 10 ký tự; email mẫu là `seller-demo@localhost.test`.
4. Sau khi đã có Admin, START_ALL mở http://127.0.0.1:5000/login. Admin có thể đăng nhập riêng tại http://127.0.0.1:5000/admin/login; quyền được kiểm tra từ database. Docker Desktop là tùy chọn; nếu Docker Engine sẵn sàng, launcher sẽ thử khởi chạy Kafka.

Launcher tự chuẩn bị môi trường ảo và thư viện web; phần AI và nghiên cứu chạy riêng. Lần đầu có thể cần Internet. Không tự cài Python/Docker, không yêu cầu quyền quản trị. Nhấp lại launcher khi website đang hoạt động sẽ mở lại trang hiện có.

Nếu quên email hoặc mật khẩu Admin, chạy `START_ALL.bat --admin-recovery` trong thư mục dự án. Chức năng chỉ chạy cục bộ, liệt kê email Admin và cho phép đặt mật khẩu mới theo xác nhận; không đọc được mật khẩu cũ. Không chia sẻ database hoặc đưa thông tin tài khoản lên GitHub.

## Cấu trúc

| Thành phần | Mục đích |
|---|---|
| `app.py`, `templates/`, `static/` | Website |
| `storage.py`, `*_service.py`, `purchase_monitor.py` | Dữ liệu và nghiệp vụ |
| `ml_engine.py`, `adaptive_online.py` | Phát hiện bất thường, thích nghi |
| `kafka_worker.py`, `stream_metrics.py` | Streaming |
| `research.py`, `adaptive_full_benchmark.py`, `controlled_drift.py`, `credit_sensitivity.py` | Thực nghiệm |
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
```

Docker Compose (môi trường thử nghiệm cục bộ):

```bash
docker compose up -d --build --wait
docker compose exec -T web python demo_data.py
docker compose ps
```

CI trên GitHub Actions được cấu hình cho Windows/Linux, Python 3.13–3.15 và kiểm thử Kafka/HTTP thật. Chưa có kết quả chạy CI cho repository này. Không dùng test bị skip hoặc health check đơn lẻ để chứng nhận nghiệm thu.

## Nhật ký và tài liệu

- `reports/desktop/`: startup, cài thư viện, web, Kafka.
- `reports/research/`: số liệu benchmark, manifest và đối chứng.
- `reports/acceptance/`: báo cáo kiểm chứng.
- [Kiến trúc](docs/ARCHITECTURE.md) · [Triển khai](docs/DEPLOYMENT.md) · [Ma trận yêu cầu](docs/REQUIREMENTS_MATRIX.md) · [Phương pháp nghiên cứu](docs/RESEARCH_METHOD.md) · [An toàn và giới hạn](docs/SECURITY_AND_LIMITATIONS.md).

Sao lưu dữ liệu cục bộ trước khi nâng cấp. Khuyến nghị repository private cho đến khi xác nhận quyền công bố đặc tả và tài nguyên. Không có bằng chứng đủ để khẳng định Adaptive Learning vượt mô hình cố định trên dữ liệu giao dịch thật hoặc nghiệm thu toàn bộ Windows/PyCharm/Kafka.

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

Workflow `StreamGuard - Real Dataset Benchmark` chỉ chạy khi chọn Run workflow trong Actions; nó tải LFS, xác minh SHA-256, nhập đủ bảy CSV, chạy benchmark và lưu artifact. CI thông thường không tải các ZIP LFS. Git LFS có hạn mức lưu trữ/băng thông; kiểm tra billing và ngân sách trước khi chạy lặp lại. Manifest là bằng chứng đồng nhất với lần benchmark trước, không xác thực độc lập nguồn Kaggle.

### Replace local administrator
Stop the old website, then run `START_ALL.bat --replace-admin`. Confirm with `REPLACE` and enter the new administrator credentials. The previous administrators are removed or locked if referenced by history, and a local SQLite backup is saved. Run `START_ALL.bat` normally afterward. Never commit the database or its backup.
