> **Lưu ý:** Hướng dẫn khởi động hiện hành ở [README.md](../README.md): chỉ một `START_ALL.bat`, không có cửa sổ điều khiển Tkinter phụ; hỗ trợ Python 3.13–3.15 (không hỗ trợ 3.16).

# Cách mở không cần Terminal (khuyên dùng)

Giải nén dự án, nhấp đúp **`START_ALL.bat`** trong File Explorer. Trình khởi động tự tìm Python 3.13–3.15 (bao gồm `py`, Python Install Manager và `.venv`), cài đặt gói cần thiết, mở website tại `http://127.0.0.1:5000/setup` (lần đầu) hoặc `/shop`, rồi chạy tiến trình phụ để chuẩn bị mô hình AI demo, dữ liệu nghiên cứu và Kafka (nếu Docker Desktop đang bật).

---

# Step-by-step Windows / PyCharm runbook

## One-click launch

1. Open the extracted `StreamGuard/` folder in PyCharm.
2. Install **Python 3.13, 3.14, or 3.15** (no need to install SQLite separately).
3. Double-click **`START_ALL.bat`** in Explorer (or execute it from the PyCharm terminal using `cmd /c START_ALL.bat`). The launcher creates `.venv`, installs Flask and Waitress first, opens the browser immediately, and runs `start_addons.py` in the background for AI/demo baseline, dataset verification/import only, and optional Docker/Kafka.
4. On first run, open `http://127.0.0.1:5000/setup` (loopback only) to create the Admin account and optionally seed 8 demo products with high stock. Enter your own **demo seller password** (10+ characters) and sign in using `seller-demo@localhost.test`; no hard-coded password exists.
5. After setup, browse `http://127.0.0.1:5000/shop`.
6. Register a Customer account. Place orders, then login as Seller to see and resolve alerts. Login as Admin to view the global monitoring pages. **Admin cannot resolve Seller alerts.**

If Docker Desktop is installed and running, `start_addons.py` starts the Kafka broker and local `producer`/`consumer` workers automatically. Without Docker, StreamGuard runs in local `inline` mode, which is **not Kafka streaming**.

## Manual commands (optional, no second .bat file)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe manage.py init-db
.venv\Scripts\python.exe manage.py create-admin
.venv\Scripts\python.exe app.py
```

To run Kafka after Docker Desktop is ready:

```powershell
docker compose up --build -d kafka web publisher consumer
docker compose ps
docker compose logs --tail=80 publisher consumer web
```

Run **one** web-server mode at a time. Stop local Flask before starting Compose to avoid port-5000 collisions. Stop containers with `docker compose down` (without `-v` to keep data).

## Verify genuine streaming

1. Start all four Compose services.
2. Register and login as a Customer, place a fresh order; the initial transaction is persisted as `pending` and enters the outbox.
3. The publisher sends that exact transaction ID to Kafka and marks it `published_via=kafka`.
4. The consumer commits processing, stores an AI score and creates a Seller alert if needed.
5. Find the `TX-...` in Seller/ Admin transaction lists.
6. Run `python verify_stream.py --transaction-id TX-...` from the project directory. A local inline event with `published_via=inline` **cannot pass**.
7. Inspect `reports/stream_verification.json`, Kafka logs, and optional `docker stats --no-stream` for measured CPU/RAM.

If the consumer fails, check Kafka startup logs, Docker virtualization, port 5000, and whether the model file exists. Run `python stream_metrics.py` for measured database end-to-end latency. It is **not** a replacement for live Kafka proof.

## Dataset installation and research

Place the exact files in `data/kaggle/online_retail/data.csv`, `data/kaggle/creditcard/creditcard.csv`, `data/kaggle/cosmetics/2019-Oct.csv`. Kaggle downloads may require free login. You may use `python download_datasets.py` after `kaggle auth login`, or download ZIPs and extract manually; Cosmetics can be several GB.

Startup uses `report_worker.py --prepare-only` to verify/import the original archives, without running model comparisons or tests. To run the full offline research and generate the report, explicitly run `python report_worker.py`; alternatively run `python research.py --full --out reports/research`. If a dataset is missing, the report marks **MISSING**. Set `STREAMGUARD_RESEARCH_MAX_ROWS=0` to process whole input files, acknowledging larger CPU, RAM and time cost. Please read `RESEARCH_METHOD.md` before interpreting scores.

## Testing

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q
```

The HTTP test group (`tests/test_http.py`) requires Flask. Tests should be run on the actual Windows setup after requirements are installed. Also validate real user journeys manually in Chrome/Edge and review browser/mobile layout.


> Để dùng AI nên chạy Python 3.13–3.15 đã được xác minh thư viện.
