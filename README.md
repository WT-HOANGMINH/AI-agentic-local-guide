# 🌴 Agentic AI Local Guide - Khám Phá Đà Nẵng

> Hệ thống trợ lý du lịch địa phương thông minh cho thành phố Đà Nẵng, kết hợp mô hình phân loại và xếp hạng Scikit-learn với Ollama cục bộ cho chat, tìm kiếm điểm đến (POI), dự báo thời tiết và lập lịch trình tự động.

---

## 📌 Mục lục
1. [Giới thiệu & Tính năng chính](#-giới-thiệu--tính-năng-chính)
2. [Kiến trúc công nghệ](#-kiến-trúc-công-nghệ)
3. [Cấu trúc thư mục](#-cấu-trúc-thư-mục)
4. [Yêu cầu hệ thống](#-yêu-cầu-hệ-thống)
5. [Hướng dẫn cài đặt & Chạy dự án (Từng bước)](#-hướng-dẫn-cài-đặt--chạy-dự-án-từng-bước)
6. [Tài khoản mẫu để kiểm thử](#-tài-khoản-mẫu-để-kiểm-thử)
7. [Tài liệu API & Kiểm thử (Swagger / Postman)](#-tài-liệu-api--kiểm-thử-swagger--postman)
8. [Các cơ chế dự phòng thông minh (Fallback Resilience)](#-các-cơ-chế-dự-phòng-thông-minh-fallback-resilience)

---

## 🌟 Giới thiệu & Tính năng chính

* **Bản đồ tương tác thời gian thực**: Sử dụng **Leaflet.js**, ghim vị trí (Pin SVG màu theo danh mục), đồng bộ 2 chiều giữa danh sách thẻ địa điểm và điểm ghim trên bản đồ, tích hợp GPS định vị và liên kết chỉ đường Google Maps.
* **Tìm kiếm & Bộ lọc linh hoạt**: Tìm kiếm theo tên/mô tả, lọc danh mục (*Điểm tham quan, Ẩm thực, Quán cà phê, Mua sắm*), mức giá (₫ - ₫₫₫₫₫).
* **Xác thực người dùng an toàn**: Đăng nhập/Đăng ký modal HTML5 native, cấp phát **JWT Bearer Token**, băm mật khẩu bảo mật cao bằng **Bcrypt**.
* **Chat AI hybrid cục bộ**: mô hình Scikit-learn phân loại ý định, TF-IDF xếp hạng địa điểm và Ollama diễn đạt câu trả lời; luồng này không gọi API AI bên ngoài.
* **Địa điểm gần vị trí hiện tại**: Chat chỉ xin quyền GPS khi câu hỏi cần tìm quanh người dùng; các POI có tọa độ hợp lệ được xếp theo khoảng cách Haversine, tối đa 5 kết quả trong bán kính mặc định 5 km (mở rộng tới 10 km). Nếu quyền bị từ chối, có thể nhập tên khu vực để tìm thủ công. Có thể chỉnh bán kính ban đầu bằng `NEARBY_SEARCH_RADIUS_KM` trong `.env`.
* **Dự báo thời tiết**: Planner lấy dữ liệu dự báo từ Open-Meteo để tư vấn lịch trình, giờ nghỉ và hoạt động ngoài trời.
* **Lập lịch trình chuyến đi (Trip Itinerary API)**:
  * Lập kế hoạch du lịch chi tiết theo từng ngày (sáng, trưa, chiều, tối).
  * **AI Smart Generator**: Tự động sinh lịch trình tối ưu 1 - 7 ngày dựa trên các địa điểm thực tế tại Đà Nẵng.
* **Quản trị POI dành riêng cho Admin (POI Management)**:
  * Thống kê tổng quan số lượng POI và phân bổ danh mục.
  * Thêm, sửa, xóa (soft delete / permanent) và bật/tắt nhanh hiển thị địa điểm.

---

## 🛠 Kiến trúc công nghệ

| Thành phần | Công nghệ sử dụng |
| :--- | :--- |
| **Backend** | Python 3.10+, FastAPI, Uvicorn, SQLAlchemy 2.0 |
| **AI / Agent** | Mô hình intent Scikit-learn đã huấn luyện, TF-IDF ranker, Ollama cục bộ và planner nội bộ |
| **Bảo mật** | JWT (python-jose), Bcrypt |
| **Cơ sở dữ liệu** | PostgreSQL bắt buộc cho production; SQLite mặc định khi chạy local |
| **Frontend** | Vanilla HTML5/CSS3, JavaScript ES Modules (Kiến trúc Module hóa) |
| **Bản đồ** | Leaflet.js, OpenStreetMap Tiles |

---

## 📁 Cấu trúc thư mục

```text
agentic-ai-local-guide/
├── backend/
│   ├── models/             # SQLAlchemy ORM Models (User, Place, Preference, Itinerary)
│   ├── routes/             # FastAPI Routers (auth, users, places, preferences, recommendations, itineraries)
│   ├── schemas/            # Pydantic Schemas (Validation dữ liệu đầu vào & đầu ra)
│   ├── services/           # Business logic (auth_service, etc.)
│   ├── agent.py            # LangGraph ReAct AI Agent với công cụ tra cứu địa điểm & thời tiết
│   ├── auth_utils.py       # Middleware xác thực JWT, phân quyền get_current_user & require_admin
│   ├── database.py         # PostgreSQL production; SQLite local
│   └── main.py             # Entrypoint khởi tạo FastAPI, CORS, Exception Handlers & Seeder
├── frontend/
│   ├── css/                # CSS tách module (base.css, topbar.css, search.css, map.css, modal.css, toast.css)
│   ├── js/                 # JS ES Modules (config.js, utils.js, api.js, auth.js, map.js, places.js, app.js)
│   ├── index.html          # Trang giao diện chính
│   └── style.css           # File tổng hợp nạp các CSS module
├── .env.example            # Mẫu cấu hình biến môi trường
├── requirements.txt        # Danh sách thư viện Python cần cài đặt
├── postman_collection.json # File Postman Collection đầy đủ 27 API endpoints
└── README.md               # Tài liệu hướng dẫn sử dụng
```

---

## 💻 Yêu cầu hệ thống

* **Hệ điều hành**: Windows 10/11, macOS, hoặc Linux.
* **Python**: Phiên bản `3.10` trở lên (Đã kiểm thử hoạt động hoàn hảo trên Python 3.11 & Python 3.13).
* **Trình duyệt**: Chrome, Edge, Firefox, Brave phiên bản mới nhất.
* *(Tùy chọn)*: MySQL cho môi trường local nếu đã cài driver và cấu hình `DATABASE_URL`.

---

## 🚀 Hướng dẫn cài đặt & Chạy dự án (Từng bước)

### Bước 1: Mở Terminal tại thư mục dự án
Mở **Command Prompt**, **PowerShell**, hoặc **VS Code Terminal** tại thư mục gốc của dự án:
```bash
cd C:\Users\Administrator\Downloads\agentic-ai-local-guide
```

---

### Bước 2: Tạo và kích hoạt môi trường ảo Python (Virtual Environment)

* **Trên Windows (PowerShell / Command Prompt)**:
  ```bash
  # Tạo môi trường ảo .venv
  python -m venv .venv

  # Kích hoạt môi trường ảo trên PowerShell:
  .venv\Scripts\Activate.ps1

  # Hoặc kích hoạt trên Command Prompt (cmd):
  .venv\Scripts\activate.bat
  ```

* **Trên macOS / Linux**:
  ```bash
  python3 -m venv .venv
  source .venv/bin/activate
  ```

*(Khi kích hoạt thành công, bạn sẽ thấy tiền tố `(.venv)` hiển thị ở đầu dòng lệnh).*

---

### Bước 3: Cài đặt các thư viện cần thiết

Cài đặt toàn bộ các gói phụ thuộc từ `requirements.txt`:
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

---

### Bước 4: Cấu hình biến môi trường (`.env`)

Sao chép file `.env.example` thành `.env`:
```bash
# Trên Windows (cmd / powershell):
copy .env.example .env

# Trên macOS / Linux:
cp .env.example .env
```

Mở file `.env` và cập nhật các thông số (nếu có):
```ini
# Ollama (không cần API key)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:1.7b

# Local mặc định dùng SQLite khi không có DATABASE_URL.
# Nếu đã đặt DATABASE_URL nhưng kết nối lỗi, ứng dụng dừng thay vì âm thầm chuyển về SQLite.
# Production bắt buộc dùng PostgreSQL bền vững qua biến môi trường trên Render.
# DATABASE_URL=postgresql://...

# Khóa bí mật mã hóa JWT
SECRET_KEY=
```

> [!NOTE]
> Chat chính `/api/ai-guide/chat-stream` truy vấn POI qua database và chỉ đề xuất bản ghi có địa chỉ Đà Nẵng; Hội An/Quảng Nam ngoài phạm vi POI được hỗ trợ. Hỏi số lượng địa điểm/nhà hàng sẽ đếm trực tiếp bản ghi đang hoạt động, không dùng dữ liệu mẫu trong mã. Giá theo ngân sách chỉ lọc được khi database có mức giá VND kèm nguồn và ngày xác minh; nếu chưa có dữ liệu giá, chatbot sẽ nói rõ thay vì suy đoán. Dùng `GET /api/health/database` để xem loại database và các số đếm trực tiếp (tổng bản ghi, POI Đà Nẵng đang hoạt động, nhà hàng, điểm tham quan, tọa độ hợp lệ, POI có bản ghi giá). Endpoint trả `503` khi không thể truy vấn database. Lịch trình do chat tạo có thể lưu vào trang **Lịch trình của tôi**. Tài khoản và lịch sử chat đã đăng nhập được lưu trong database; phiên đăng nhập có hiệu lực 7 ngày; production phải dùng PostgreSQL bền vững qua `DATABASE_URL`.

#### Đăng nhập

Người dùng có thể đăng ký và đăng nhập bằng email, Google hoặc Facebook. Nếu email đã có tài khoản DaNangGuide, đăng nhập vào tài khoản hiện có trước, bấm tên tài khoản rồi chọn nhà cung cấp để liên kết. Sau đó các lần đăng nhập OAuth dùng định danh đã liên kết.

Khi chạy local, dùng cùng hostname cho trang, API và callback. Có thể mở `http://127.0.0.1:8000/app/login.html` và thiết lập callback theo `.env.example`. Đăng ký đúng từng URL callback trong Google Cloud Console và Meta for Developers.

#### Cấu hình production trên Render

Đặt `APP_ENV=production`, `DATABASE_URL` của Neon PostgreSQL và `SECRET_KEY` ngẫu nhiên trong **Environment** của web service. Startup production kiểm tra schema bằng câu lệnh đọc. Chuẩn bị và kiểm tra schema trên database thử trước mọi thay đổi production đã được duyệt.

Trước deploy, xác nhận Neon có bảng `oauth_identities` với khóa chính `(provider, subject)`, khóa duy nhất `(user_id, provider)` và khóa ngoại `users(id)` với `ON DELETE CASCADE`. Nếu thiếu bảng và ứng dụng dùng schema `public`, áp dụng thủ công [migration tạo bảng](backend/migrations/001_create_oauth_identities.sql) sau khi được duyệt. Tài khoản database của Render cần quyền đọc và ghi bảng. Migration giữ nguyên tài khoản và dữ liệu lịch trình.

Nếu FastAPI phục vụ web và API cùng origin, đặt cả `FRONTEND_URL` và `PUBLIC_ORIGIN` thành origin HTTPS của dịch vụ. Khi tách dịch vụ, `FRONTEND_URL` là origin HTTPS của frontend và `PUBLIC_ORIGIN` là origin HTTPS của backend. Định nghĩa `window.LOCAL_GUIDE_API_BASE` với origin backend trước khi tải `js/config.js` ở frontend. Chỉ dùng dịch vụ backend chạy đúng bản đã duyệt.

Trong Render Environment, đặt `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `FACEBOOK_APP_ID` và `FACEBOOK_APP_SECRET`. Với web và API cùng chạy ở `https://danang-guide.onrender.com`, dùng `https://danang-guide.onrender.com/auth/google/callback` cho `GOOGLE_REDIRECT_URI` và `https://danang-guide.onrender.com/auth/facebook/callback` cho `FACEBOOK_REDIRECT_URI`. Khai báo đúng các URL này ở từng nhà cung cấp. Kiểm tra app Meta đã cho phép đối tượng dùng thử hoặc người dùng công khai tương ứng với cách phát hành.

Production mặc định giữ `FACEBOOK_ALLOW_EMAILLESS_SIGNUP=false`. Người dùng Facebook không chia sẻ email vẫn có thể đăng nhập bằng email/mật khẩu rồi liên kết Facebook. Muốn tạo tài khoản mới trực tiếp khi Facebook thiếu email, kiểm tra và duyệt riêng thay đổi cho `users.email` cho phép nhiều giá trị `NULL` nhưng vẫn giữ tính duy nhất của email thật. Xác nhận bản rollback cũng đọc được tài khoản có email `NULL`.

Web service dùng nhánh `hiep`. Khi push lên nhánh này, GitHub Actions chạy kiểm thử và Render tự deploy sau khi CI đạt. Trên service hiện có, kiểm tra **Settings → Deploy → Auto-Deploy** đang đặt là **After CI Checks Pass**. Bỏ `[skip render]` khỏi thông điệp commit nếu muốn tự deploy.

Kiểm tra `/api/health/database` trả HTTP 200 với dialect PostgreSQL và số lượng POI hợp lý sau khi deploy. Nếu cần trả lời bằng Ollama, cấu hình địa chỉ `OLLAMA_BASE_URL` có thể truy cập từ Render và model đã cài.

---

### Bước 5: Khởi chạy Backend FastAPI

Chạy máy chủ Uvicorn:
```bash
python -m uvicorn backend.main:app --host localhost --port 8000 --reload
```

### Huấn luyện lại model chat

Chat sử dụng bộ dữ liệu trong `training/data/` và lưu model tại
`training/models/intent_classifier.joblib`. Sau khi cài requirements, chạy:

```bash
python training/src/train_intent_v2.py --final
```

Lệnh này huấn luyện đủ tám intent; Ollama có thể dùng tùy chọn để hiểu ngữ cảnh và diễn đạt, không bắt buộc để trả lời bằng dữ liệu cục bộ.

### Nhập giá có nguồn xác minh

`backend/data/place_prices.csv` là mẫu chỉ có header; không điền giá ước đoán. Mỗi dòng cần có tên địa điểm khớp duy nhất với database, loại giá, khoảng giá VND, đơn vị, URL nguồn HTTP(S) và ngày kiểm chứng (`YYYY-MM-DD`). Sau khi thêm dữ liệu có nguồn vào CSV, từ thư mục gốc chạy:

```bash
python -m backend.services.place_price_import
```

Có thể truyền đường dẫn CSV riêng làm tham số. Importer kiểm tra toàn bộ file trước khi lưu và cập nhật cùng một mặt hàng/đơn vị thay vì tạo bản ghi trùng. Chi tiết địa điểm và API địa điểm trả về giá kèm nguồn/ngày kiểm chứng; khi chưa có giá đã xác minh, chatbot sẽ nói rõ thay vì suy đoán.

Khi khởi động thành công, màn hình terminal sẽ hiển thị:
```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
Database tables initialized successfully.
[Seeder] Da khoi tao tai khoan mau va du lieu dia diem Da Nang!
```

---

### Bước 6: Khởi chạy Giao diện Frontend

Bạn có thể mở giao diện bằng 1 trong các cách sau:

#### Cách 1: Sử dụng Python HTTP Server (Khuyên dùng)
Mở một cửa sổ Terminal mới và chạy:
```bash
python -m http.server 5500 --directory frontend
```
Sau đó mở trình duyệt và truy cập: **`http://localhost:5500/`**

#### Cách 2: Truy cập trực tiếp qua Backend static mount
Do Backend đã tích hợp sẵn thư mục frontend, bạn có thể truy cập thẳng vào:
👉 **`http://localhost:8000/app/index.html`**

#### Cách 3: Sử dụng VS Code Live Server
Mở file `frontend/index.html` trong VS Code, nhấp chuột phải chọn **"Open with Live Server"** (Port mặc định `5500`).

Khi frontend chạy ở localhost (ví dụ cổng `5500`) và backend ở cổng `8000`, cấu hình sẽ tự gửi API tới backend. Khi frontend được phục vụ từ chính ứng dụng FastAPI, API dùng cùng origin. Có thể đặt `window.LOCAL_GUIDE_API_BASE` trước `js/config.js` để chỉ định backend khác.

---

## 👤 Tài khoản mẫu để kiểm thử

Hệ thống đã tự động gieo sẵn (auto-seed) tài khoản Quản trị viên và dữ liệu địa điểm Đà Nẵng:

| Vai trò | Email đăng nhập | Mật khẩu | Quyền hạn |
| :--- | :--- | :--- | :--- |
| **Quản trị viên (Admin)** | `admin@localguide.vn` | `admin123` | Quản trị toàn quyền: Thống kê POI, Thêm, Sửa, Xóa, Ẩn/Hiện địa điểm |
| **Người dùng (User)** | Tự đăng ký trực tiếp trên modal | Tùy chọn | Tìm kiếm, xem bản đồ, lưu sở thích, tạo lịch trình cá nhân |

---

## 📖 Tài liệu API & Kiểm thử (Swagger / Postman)

### 1. Swagger UI & ReDoc
Backend cung cấp tài liệu API tương tác trực tiếp:
* **Interactive Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
* **ReDoc Format**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

### 2. Sử dụng Postman Collection
Dự án đi kèm file **`postman_collection.json`** với 27 API endpoints đã được cấu hình sẵn biến môi trường:
1. Mở ứng dụng **Postman**.
2. Nhấn nút **Import** ở góc trên bên trái.
3. Chọn file [`postman_collection.json`](postman_collection.json) trong thư mục gốc.
4. Chạy request **`1. Authentication > Đăng nhập Admin`**: Hệ thống sẽ tự động lưu JWT Token vào biến `{{token}}` cho tất cả các request phía sau.

### 3. Kiểm thử và huấn luyện AI

Từ thư mục gốc dự án, trong PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
python -m pytest -q tests
python -m compileall -q backend training tests
```

Để huấn luyện lại bộ trích thông tin trên Windows (đảm bảo console dùng UTF-8):

```powershell
python -X utf8 training\src\export_place_names.py
python -X utf8 training\src\generate_slots.py
python -X utf8 training\src\train_slots.py
```

CI và Render cũng sinh hai mô hình AI trong quá trình build. Bộ phân loại Scikit-learn, trích thông tin, truy vấn địa điểm, TF-IDF ranker và lập lịch trình chạy cục bộ. Khi Ollama khả dụng, endpoint SSE có thể xử lý câu hỏi tự do hoặc diễn đạt câu trả lời dựa trên dữ liệu đã kiểm chứng và stream từng token; các bước suy nghĩ nội bộ không được gửi ra giao diện. Khi Ollama không khả dụng hoặc cần hỏi làm rõ, ứng dụng trả kết quả dialogue cục bộ qua sự kiện `result` và UI vẫn hiển thị các lựa chọn gợi ý. Lịch trình có cấu trúc được lưu qua `/itineraries/from-chat` và hiển thị lại sau khi tải trang.

---

## 🛡 Các cơ chế dự phòng thông minh (Fallback Resilience)

Hệ thống được thiết kế theo tiêu chuẩn công nghiệp với khả năng chịu lỗi cao:

1. **Database Fallback**:
   Khi chạy local, nếu không cấu hình `DATABASE_URL`, [`backend/database.py`](backend/database.py) dùng **SQLite** tại `local_guide.db` trong thư mục dự án, không phụ thuộc thư mục khởi chạy. Production yêu cầu `DATABASE_URL` PostgreSQL; hãy trỏ tới database bền vững, không dùng ổ đĩa ephemeral của web service để giữ tài khoản và lịch sử chat qua redeploy.
2. **Chat AI nội bộ**:
   [`backend/routes/agent.py`](backend/routes/agent.py) dùng LangGraph ReAct với Ollama cục bộ. Luồng chat chính kết hợp Scikit-learn, Ollama và planner cục bộ.
3. **Frontend Mock Fallback**:
   Nếu Backend tạm thời ngắt kết nối, [`frontend/js/places.js`](frontend/js/places.js) sẽ tự động nạp danh sách 10 địa điểm nổi tiếng Đà Nẵng từ mock data để bản đồ và giao diện vẫn hiển thị sinh động.
4. **Bảo vệ mã hóa Console Windows**:
   Mọi log lỗi hệ thống đều được lọc mã ký tự ASCII trước khi xuất console, triệt tiêu hoàn toàn lỗi `UnicodeEncodeError (charmap / CP1252)` trên hệ điều hành Windows.

---

🎉 *Chúc bạn có trải nghiệm tuyệt vời khi phát triển và sử dụng Agentic AI Local Guide!*
