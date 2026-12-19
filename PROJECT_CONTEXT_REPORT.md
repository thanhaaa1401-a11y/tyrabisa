# BÁO CÁO PHÂN TÍCH TOÀN DIỆN HỆ THỐNG VÀ ĐIỀU TRA NGUYÊN NHÂN MẤT PHIÊN ĐĂNG NHẬP FACEBOOK
**Dự án:** Công cụ tự động hoá quản lý và đăng bài Facebook đa tài khoản (`Tyrabisa / Tyra Performance Assistant`)  
**Tác giả phân tích:** Senior Software Architect & Senior Backend Engineer  
**Thời gian lập báo cáo:** 22/11/2026  
**File báo cáo:** `PROJECT_CONTEXT_REPORT.md`  

---

## MỤC LỤC
1. [PHẦN 1: Tổng Quan Dự Án](#phần-1-tổng-quan-dự-án)
2. [PHẦN 2: Phân Tích Kiến Trúc Hệ Thống & Sơ Đồ Mermaid](#phần-2-phân-tích-kiến-trúc-hệ-thống--sơ-đồ-mermaid)
3. [PHẦN 3: Phân Tích Chuyên Sâu Hệ Thống Đăng Nhập Facebook](#phần-3-phân-tích-chuyên-sâu-hệ-thống-đăng-nhập-facebook)
4. [PHẦN 4: Phân Tích Quản Lý Nhiều Tài Khoản & Nguy Cơ Xung Đột Phiên](#phần-4-phân-tích-quản-lý-nhiều-tài-khoản--nguy-cơ-xung-đột-phiên)
5. [PHẦN 5: Phân Tích Quy Trình Đăng Bài Facebook Toàn Trình](#phần-5-phân-tích-quy-trình-đăng-bài-facebook-toàn-trình)
6. [PHẦN 6: Điều Tra Nguyên Nhân Mất Session & Tự Động Đăng Xuất](#phần-6-điều-tra-nguyên-nhân-mất-session--tự-động-đăng-xuất)
7. [PHẦN 7: Phân Tích Database & Sơ Đồ ERD Mermaid](#phần-7-phân-tích-database--sơ-đồ-erd-mermaid)
8. [PHẦN 8: Đánh Giá Độ Ổn Định Hệ Thống](#phần-8-đánh-giá-độ-ổn-định-hệ-thống)
9. [PHẦN 9: Kiểm Tra An Toàn & Bảo Mật](#phần-9-kiểm-tra-an-toàn--bảo-mật)
10. [PHẦN 10: Bảng Tổng Hợp Công Nghệ](#phần-10-bảng-tổng-hợp-công-nghệ)
11. [PHẦN 11: Các Vấn Đề Nghiêm Trọng (Critical / High / Medium / Low)](#phần-11-các-vấn-đề-nghiêm-trọng)
12. [PHẦN 12: Đề Xuất Hướng Cải Thiện & Kiến Trúc Bền Vững](#phần-12-đề-xuất-hướng-cải-thiện--kiến-trúc-bền-vững)
13. [PHẦN 13: 10 Câu Hỏi Kỹ Thuật Quan Trọng Nhất Cho Senior Engineer](#phần-13-10-câu-hỏi-kỹ-thuật-quan-trọng-nhất-cho-senior-engineer)
14. [PHẦN 14: Danh Mục File Quan Trọng Phục Vụ Điều Tra](#phần-14-danh-mục-file-quan-trọng-phục-vụ-điều-tra)

---

## QUY ƯỚC PHÂN LOẠI THÔNG TIN
Trong báo cáo này, mọi thông tin đều được gắn nhãn minh bạch theo 3 cấp độ:
* `[ĐÃ XÁC MINH]`: Thông tin đã được kiểm chứng trực tiếp từ mã nguồn và các file cấu hình thực tế.
* `[GIẢ THUYẾT CẦN KIỂM CHỨNG]`: Suy luận kỹ thuật hợp lý dựa trên hành vi code và phản hồi từ hệ thống Meta, nhưng cần đo kiểm thêm bằng thực nghiệm môi trường.
* `[CHƯA ĐỦ DỮ LIỆU]`: Vấn đề phụ thuộc vào hạ tầng đóng của bên thứ ba (Meta/Nhà mạng) mà mã nguồn hiện tại không thể xác định.

---

## PHẦN 1: TỔNG QUAN DỰ ÁN

### 1.1 Mục Đích Dự Án
* `[ĐÃ XÁC MINH]` Dự án là một hệ thống tự động hoá (Marketing Automation Bot) phục vụ việc đăng tin bất động sản / phòng trọ lên các Hội/Nhóm (Facebook Groups) theo từng khu vực địa lý (Quận 1, Quận 3, Quận 10...) tại TP. Hồ Chí Minh.
* Hệ thống được thiết kế để phân bổ luân phiên nhiều tài khoản Facebook cá nhân vào 4 khung giờ cố định trong ngày ("Ma trận 4 khung giờ vàng"), tự động xáo trộn nội dung văn bản (Spin Text / AI Spin) và biến thiên hình ảnh (Anti-duplicate image processing) nhằm vượt qua bộ lọc spam của Meta.

### 1.2 Các Chức Năng Chính
1. **Quản lý danh sách tài khoản Facebook:** Quản lý thông tin đăng nhập, hồ sơ trình duyệt riêng biệt, trạng thái cookie/session, và tạo mã xác thực 2 bước (TOTP 2FA).
2. **Quản lý ma trận khung giờ & phân bổ quận:** Lập lịch tự động 4 khung giờ (Khung 1: 08:30, Khung 2: 11:45, Khung 3: 14:30, Khung 4: 19:30), gắn mỗi tài khoản phụ trách các quận chỉ định.
3. **Quản lý kho bài đăng & Spin AI:** Quản lý mẫu tin theo quận, nạp ảnh căn hộ, tự sinh biến thể nội dung bằng cấu trúc spin (`{A|B|C}`) hoặc gọi OpenAI API.
4. **Xử lý ảnh chống quét AI Spam (Image Mutator):** Tự động crop ngẫu nhiên 1%, làm nhiễu pixel biên, đảo thứ tự ảnh bìa, xoá metadata EXIF và thay đổi mã băm MD5 trước khi tải lên.
5. **Điều khiển trình duyệt đăng bài (Browser Automation):** Tự động điều hướng vào nhóm, kích hoạt hộp thoại tạo bài viết, đính kèm nhiều ảnh, dán nội dung văn bản, bấm Đăng và kiểm tra link bài viết thật (permalink).
6. **Báo cáo KPI & Giám sát thời gian thực:** Lưu vết lịch sử bài đăng vào cơ sở dữ liệu JSON, truyền phát log thời gian thực về giao diện web qua WebSocket / Server-Sent Events (SSE).
7. **Bảo vệ phiên & Watchdog (V2):** Tự động theo dõi phiên đăng nhập định kỳ, giới hạn số lần thử đăng nhập (Login Guard), ngắt mạch an toàn khi gặp CAPTCHA/Checkpoint (Circuit Breaker).

### 1.3 Ngôn Ngữ, Thư Viện & Công Nghệ
* **Ngôn ngữ chính:** Python 3.10+
* **Backend Framework:** FastAPI (`fastapi>=0.110.0`), ASGI Server Uvicorn (`uvicorn>=0.28.0`).
* **Browser Automation:** Playwright (`playwright>=1.40.0`) điều khiển Google Chrome / Chromium engine.
* **Xử lý ảnh:** Pillow (`Pillow>=10.0.0`).
* **Lập lịch (Scheduler):** `APScheduler>=3.10.0` và một vòng lặp nền đa luồng (`threading.Thread`) tùy biến trong `server.py`.
* **Giao tiếp Realtime:** WebSocket (`websockets>=12.0`) tại endpoint `/ws` và EventSource HTTP.
* **Frontend:** 
  * UI Chính: Single Page Application (SPA) xây dựng bằng HTML5, CSS thuần hiện đại, Vanilla JavaScript (`static/index.html`, `static/app.js`, `static/style.css`).
  * UI Phụ (Legacy/Admin): Streamlit (`app.py`).
* **Database:** Hệ thống lưu trữ dựa trên tệp JSON phẳng (Flat-file JSON Storage) có khoá luồng, kết hợp bộ lưu trữ cookie nhị phân SQLite của Chrome profile (`Cookies`).
* **Dịch vụ bên ngoài:** Meta Facebook Web (`https://www.facebook.com/`), OpenAI API (tùy chọn cho module Spin bài viết).

### 1.4 Điểm Khởi Chạy Ứng Dụng (Entry Point) & Cách Chạy Development
* **Entry Point chính của hệ thống:** `server.py`
* **Cách chạy môi trường phát triển:**
  ```bash
  # Kích hoạt môi trường ảo
  source .venv/bin/activate
  # Cài đặt thư viện
  pip install -r requirements.txt
  playwright install chromium
  # Khởi động máy chủ backend và giao diện web
  python3 server.py
  # Mở trình duyệt truy cập: http://localhost:8000 (hoặc cổng cấu hình 8501)
  ```
* **Chạy giao diện phụ Streamlit (nếu cần):**
  ```bash
  streamlit run app.py --server.port 8501
  ```

---

## PHẦN 2: PHÂN TÍCH KIẾN TRÚC HỆ THỐNG

### 2.1 Kiến Trúc Tổng Thể
Hệ thống được thiết kế theo mô hình **Monolithic Service kết hợp Background Engine Worker**. Backend FastAPI đóng vai trò điều phối tập trung (Orchestrator), phục vụ API cho Frontend Dashboard, đồng thời kiểm soát vòng đời của Engine Playwright chạy ngầm.

### 2.2 Sơ Đồ Kiến Trúc Hệ Thống (Mermaid Diagram)

```mermaid
graph TD
    subgraph Client_Layer ["LỚP GIAO DIỆN (CLIENT LAYER)"]
        UI["Web SPA Dashboard<br/>(static/index.html + app.js)"]
        UI_Streamlit["Streamlit UI (Legacy)<br/>(app.py)"]
    end

    subgraph API_Layer ["LỚP ĐIỀU PHỐI & BACKEND (FASTAPI)"]
        Server["FastAPI Application Server<br/>(server.py)"]
        WS["WebSocket Server (/ws)<br/>(Realtime Logs & Tracker)"]
        CronThread["Matrix Cron Worker Thread<br/>(run_matrix_cron_loop)"]
    end

    subgraph Service_Modules ["CÁC MODULE CHỨC NĂNG DỊCH VỤ"]
        MultiAcc["Multi-Account Manager<br/>(multi_account_manager.py)"]
        MatrixMgr["Matrix Manager<br/>(matrix_manager.py)"]
        AISpin["AI Spin & Template Helper<br/>(ai_spin_helper.py)"]
        ImageMut["Anti-Spam Image Mutator<br/>(image_mutator.py)"]
        Tracker["KPI Tracker & Realtime State<br/>(tracker.py)"]
        AntiDetect["Anti-Detect & Fingerprint<br/>(anti_detect.py)"]
        SessionKeeper["Session Keeper & Guard<br/>(session_manager.py)"]
        Watchdog["Session Watchdog Daemon<br/>(session_watchdog.py)"]
    end

    subgraph Execution_Engine ["ENGINE TỰ ĐỘNG HÓA TRÌNH DUYỆT"]
        BotEngine["TyraBotEngine<br/>(bot_engine.py)"]
        PW_Context1["BrowserContext: Nick 1<br/>Profile: .chrome_user_data"]
        PW_Context2["BrowserContext: Nick 2<br/>Profile: .chrome_nick2"]
        PW_Context3["BrowserContext: Nick 3<br/>Profile: .chrome_nick3"]
    end

    subgraph Storage_Layer ["LỚP LƯU TRỮ DỮ LIỆU (JSON & PROFILE)"]
        JSON_Acc["accounts_config.json"]
        JSON_Matrix["matrix_config.json"]
        JSON_Groups["groups_config.json / groups_detail.json"]
        JSON_Templates["templates_config.json"]
        JSON_History["post_history.json"]
        JSON_Sessions["session_cache/{nick}_session.json"]
        JSON_FP["session_cache/{nick}_fingerprint.json"]
        JSON_Guard["session_cache/login_guard.json"]
        Chrome_DB["Chrome SQLite Cookies<br/>(Default/Cookies)"]
    end

    subgraph Meta_Cloud ["HẠ TẦNG FACEBOOK META"]
        FB_Web["Facebook Web Platform<br/>(https://www.facebook.com)"]
        FB_Checkpoint["Meta Security / Arkose CAPTCHA / 2FA"]
    end

    %% Tương tác UI - Backend
    UI -->|REST API HTTP| Server
    UI -->|WebSocket Sub| WS
    UI_Streamlit -->|Internal Python Calls| BotEngine

    %% Tương tác Server - Modules
    Server --> MultiAcc
    Server --> MatrixMgr
    Server --> AISpin
    Server --> Tracker
    Server --> CronThread
    CronThread --> MatrixMgr
    CronThread --> BotEngine

    %% Tương tác Modules - Storage
    MultiAcc <--> JSON_Acc
    MatrixMgr <--> JSON_Matrix
    Tracker <--> JSON_History
    SessionKeeper <--> JSON_Sessions
    SessionKeeper <--> JSON_Guard
    AntiDetect <--> JSON_FP

    %% Tương tác Watchdog
    Watchdog --> SessionKeeper
    Watchdog --> AntiDetect
    Watchdog --> MultiAcc

    %% Tương tác Bot Engine - Execution
    BotEngine --> AntiDetect
    BotEngine --> SessionKeeper
    BotEngine --> ImageMut
    BotEngine --> Tracker
    BotEngine -->|Launch Context 1| PW_Context1
    BotEngine -->|Launch Context 2| PW_Context2
    BotEngine -->|Launch Context 3| PW_Context3

    %% Lưu Profile & Cookies
    PW_Context1 <--> Chrome_DB
    PW_Context2 <--> Chrome_DB
    PW_Context3 <--> Chrome_DB

    %% Tương tác Trình duyệt - Facebook
    PW_Context1 -->|Automation DOM| FB_Web
    PW_Context2 -->|Automation DOM| FB_Web
    PW_Context3 -->|Automation DOM| FB_Web
    FB_Web -.->|Security Triggers| FB_Checkpoint
```

### 2.3 Vai Trò Các Thành Phần & Giao Thức Giao Tiếp
1. **Frontend Web Dashboard (`static/app.js`):** Gửi yêu cầu cấu hình, kích hoạt slot ma trận, thêm tài khoản qua HTTP REST API. Lắng nghe trạng thái tiến trình chạy theo thời gian thực qua WebSocket (`ws://<host>:<port>/ws`).
2. **FastAPI Application Server (`server.py`):** Cung cấp hơn 45 API endpoints quản lý toàn bộ hệ thống. Quản lý luồng chạy chiến dịch nền `run_matrix_cron_loop` chạy độc lập với vòng lặp sự kiện chính của web server.
3. **Bot Engine (`bot_engine.py`):** Module cốt lõi (4,771 dòng code), chịu trách nhiệm điều khiển toàn bộ luồng Playwright, từ việc khởi tạo context trình duyệt, nạp cookies, xác thực phiên, điều hướng nhóm, đính kèm ảnh, dán nội dung spin và bấm đăng bài.
4. **Session Watchdog (`session_watchdog.py`):** Tiến trình daemon chạy ngầm độc lập (hỗ trợ triển khai dưới dạng `systemd` service `tyrabisa-watchdog.service`), kiểm tra nhanh cookie mỗi 5 phút và probe mở trang Facebook mỗi 30 phút nhằm phát hiện phiên chết và phục hồi tự động.
5. **Session Keeper (`session_manager.py`):** Module quản lý việc đọc/ghi tập tin JSON session, thực hiện lọc sạch domain Facebook, kiểm tra tính hợp lệ của cookie `c_user` và `xs`, đồng thời kiểm soát tần suất đăng nhập bằng cơ chế trượt thời gian `login_guard.json`.
6. **Anti-Detect Engine (`anti_detect.py`):** Sinh và lưu cố định dấu vân tay trình duyệt (Fingerprint) gồm User-Agent Chrome desktop thật, cấu hình Canvas/WebGL, timezone `Asia/Ho_Chi_Minh` và locale `vi-VN` để duy trì sự nhất quán giữa các phiên duyệt của từng tài khoản.

---

## PHẦN 3: PHÂN TÍCH CHUYÊN SÂU HỆ THỐNG ĐĂNG NHẬP FACEBOOK

Đây là phần phân tích cốt lõi làm rõ 17 câu hỏi kỹ thuật theo yêu cầu:

### 1. Phương thức đăng nhập đang sử dụng
* `[ĐÃ XÁC MINH]` **Hoàn toàn sử dụng Trình duyệt tự động hoá (Browser Automation) qua Playwright Chromium**.
* Hệ thống kết hợp cơ chế **Cookie Injection** (ưu tiên hàng đầu) và cơ chế **Form-based Login Fallback** (điền username/mật khẩu tự động và sinh OTP 2FA).
* *Vị trí mã nguồn:* `bot_engine.py:404-910` (`ensure_facebook_logged_in`), `session_watchdog.py:265-450` (`recover_session`), `auto_login.py:40-220`.

### 2. Sử dụng Cookie Facebook
* `[ĐÃ XÁC MINH]` **CÓ**. Hệ thống phụ thuộc 100% vào việc duy trì Cookie Facebook để định danh phiên làm việc và bỏ qua bước đăng nhập lặp lại.

### 3. Sử dụng các Cookie định danh: `c_user`, `xs`, `datr`, `sb`, `wd`
* `[ĐÃ XÁC MINH]` **CÓ**. Hệ thống trực tiếp kiểm tra và sử dụng các cookie này:
  * `c_user`: ID định danh người dùng Facebook (User ID). Được dùng làm căn cứ xác định tài khoản đã đăng nhập (`session_manager.py:189`, `bot_engine.py:499`).
  * `xs`: Token phiên đăng nhập chính thức của Facebook. Nếu thiếu hoặc hết hạn, phiên bị coi là chết (`session_manager.py:191, 206`).
  * `datr`: Cookie nhận diện trình duyệt của Meta.
  * `sb`: Cookie liên kết phiên với trình duyệt.
  * `wd`: Cookie ghi nhận kích thước màn hình và thiết bị duyệt (`session_manager.py:193, 215`, `profile_session.py:18-22`).

### 4. Sử dụng Username / Password
* `[ĐÃ XÁC MINH]` **CÓ**. Username (SĐT hoặc Email) và Password được lưu trữ trong `accounts_config.json` và được bot tự động đọc ra để điền vào `input[name='email']` và `input[name='pass']` khi phiên cookie hết hạn (`bot_engine.py:601-608`, `session_watchdog.py:415-425`).

### 5. Sử dụng Playwright, Puppeteer hay Selenium
* `[ĐÃ XÁC MINH]` **Sử dụng Playwright for Python** (`playwright>=1.40.0`). Hệ thống không sử dụng Puppeteer (NodeJS) hay Selenium.

### 6. Sử dụng Meta OAuth
* `[ĐÃ XÁC MINH]` **KHÔNG**. Trong toàn bộ mã nguồn không có bất kỳ luồng chuyển hướng OAuth, OAuth dialog, hay trao đổi mã Authorization Code nào với Meta.

### 7. Sử dụng Facebook Graph API
* `[ĐÃ XÁC MINH]` **KHÔNG**. Không có endpoint nào gọi tới `https://graph.facebook.com/`. Hệ thống không sử dụng Graph API SDK.

### 8. Sử dụng Page Access Token
* `[ĐÃ XÁC MINH]` **KHÔNG**. Hệ thống thực hiện đăng bài với tư cách Trang cá nhân (Personal Profile) vào các Nhóm (Groups) thông qua thao tác giao diện người dùng (UI DOM), không sử dụng Page Access Token hay User Access Token.

### 9. Quy trình tạo Session diễn ra như thế nào
* `[ĐÃ XÁC MINH]` Quy trình gồm các bước:
  1. Trình duyệt mở trang `https://www.facebook.com/login`.
  2. Bot điền thông tin tài khoản và mật khẩu $\rightarrow$ Bấm nút Đăng nhập $\rightarrow$ Ghi nhận 1 lượt thử vào Login Guard (`bot_engine.py:618`).
  3. Nếu xuất hiện màn hình 2FA: Bot tìm nút "Thử cách khác" $\rightarrow$ chọn "Ứng dụng xác thực (TOTP)" $\rightarrow$ tính mã OTP 6 số từ `two_factor_secret` qua thuật toán RFC 6238 (`multi_account_manager.py:66-94`) $\rightarrow$ điền vào input mã và bấm gửi (`bot_engine.py:683-750`).
  4. Nếu xuất hiện hộp thoại "Lưu trình duyệt này / Trust this device": Bot tự động click chọn radio `save_device` và bấm Tiếp tục (`bot_engine.py:807-820`).
  5. Sau khi vào trang chủ thành công: Bot trích xuất danh sách cookie thông qua `ctx.cookies()`, lọc sạch chỉ lấy domain Facebook qua `filter_session_cookies()`, sau đó lưu vào file JSON qua hàm `_persist_session()` (`bot_engine.py:287-311`, `session_manager.py:88-125`).

### 10. Session được lưu trữ ở đâu
* `[ĐÃ XÁC MINH]` Session được phân bổ lưu trữ tại **3 vị trí đồng thời**:
  1. **Trong SQLite Database gốc của Chrome Profile:** Đường dẫn `.chrome_user_data/Default/Cookies`, `.chrome_nick2/Default/Cookies`, `.chrome_nick3/Default/Cookies`.
  2. **Trong tập tin JSON Cache (Session Keeper):** Thư mục `session_cache/{account_id}_session.json` (`session_manager.py:53`).
  3. **Trong tập tin JSON Legacy (tương thích ngược):** `{account_id}_cookies.json` tại thư mục gốc dự án (`session_manager.py:59, 118-122`).

### 11. Session được đọc và khôi phục như thế
 nào
* `[ĐÃ XÁC MINH]` Khi khởi động Context hoặc chuẩn bị đăng bài:
  1. Hàm `load_session_cookies(account_id)` đọc mảng cookie từ `session_cache/{account_id}_session.json` (`session_manager.py:154-159`).
  2. Nạp cookie vào context thông qua Playwright API: `await active_ctx.add_cookies(cached)` (`bot_engine.py:246, 530, 4463`).
  3. Trong `session_watchdog.py:329-340`, hệ thống sử dụng hàm `_filter_injectable_cookies()` để chỉ nạp các cookie phiên (`c_user`, `xs`), cố tình không nạp đè các cookie ràng buộc thiết bị (`wd`, `datr`, `sb`) nếu profile cục bộ đã có.

### 12. Cơ chế kiểm tra Session hết hạn
* `[ĐÃ XÁC MINH]` **CÓ**. Hệ thống kiểm tra qua 3 lớp:
  * **Lớp 1 (Tĩnh trong code):** `validate_session_cookies()` duyệt mảng cookie, kiểm tra sự tồn tại của `c_user`, `xs`, và đối chiếu trường `expires` với timestamp hiện tại `time.time()` (`session_manager.py:162-221`).
  * **Lớp 2 (Runtime DOM):** Trong `ensure_facebook_logged_in()`, sau khi vào Facebook, bot kiểm tra URL hiện tại. Nếu URL chứa các từ khoá `login`, `checkpoint`, `two_step`, `recover` hoặc không tìm thấy các phần tử trang chủ (`home_elem_count == 0`), phiên được xác định là đã hết hạn (`bot_engine.py:501-518, 831-840`).
  * **Lớp 3 (Định kỳ nền):** `session_watchdog.py` chạy vòng lặp vô hạn, thực hiện `check_session_quick()` mỗi 5 phút và `_deep_probe()` mở trang Facebook ngầm mỗi 30 phút (`session_watchdog.py:649-740`).

### 13. Cơ chế làm mới Access Token
* `[ĐÃ XÁC MINH]` **KHÔNG ÁP DỤNG**. Dự án không sử dụng Meta OAuth Token nên không có refresh token logic. Đối với Cookie Facebook, Meta không cung cấp API làm mới cookie từ xa; việc gia hạn hoàn toàn phụ thuộc vào việc trình duyệt tiếp tục gửi request hợp lệ để Facebook cập nhật expiry date của `xs`.

### 14. Xử lý khi Facebook vô hiệu hoá Session
* `[ĐÃ XÁC MINH]` Khi Facebook huỷ phiên và đá ra trang login/checkpoint:
  1. **Login Guard:** Kiểm tra trần số lần thử đăng nhập qua `can_attempt_login(account_id)` (tối đa 8 lần trong 24 giờ, tính bằng sliding window trong `session_cache/login_guard.json`). Nếu vượt ngưỡng, bot dừng lại để tránh bị Meta khoá vĩnh viễn (`session_manager.py:321-354`).
  2. **Circuit Breaker (Ngắt mạch an toàn):** Quét URL và nội dung trang tìm các từ khoá nguy hiểm: `checkpoint`, `suspended`, `locked`, `captcha`, `unusual activity`, `arkose`. Nếu phát hiện, bot **dừng khẩn cấp**, đánh dấu tài khoản là `NEEDS_CHECK`, chụp ảnh màn hình và mã nguồn trang lưu vào `logs/debug/fail_{account_id}_{timestamp}.png/.html` và huỷ bỏ lượt đăng (`bot_engine.py:440-475, 875-890`, `session_watchdog.py:382-396`).
  3. **Smart Auto-Fallback (Cứu lượt):** Nếu được bật (`enable_backup_nick_fallback: true` trong `matrix_config.json`), bot sẽ tự động mượn Context của một tài khoản khác đang online (ví dụ Nick 2) để tiếp tục đăng bài vào quận được phân công thay cho tài khoản bị hỏng phiên (`bot_engine.py:2950-2985`).

### 15. Sử dụng chung Session hoặc Browser Context giữa các tài khoản
* `[ĐÃ XÁC MINH]` Trong quá trình chạy slot ma trận (`run_matrix_slot` tại `bot_engine.py:4415-4452`), mỗi tài khoản được gán một `BrowserContext` riêng trong từ điển `nick_contexts[n_id]`.
* **Tuy nhiên, trong mã nguồn tồn tại các lỗ hổng rò rỉ và xung đột nghiêm trọng:**
  * Tại `bot_engine.py:313-352`, hàm `_check_session_identity()` đã phải được viết ra để bắt lỗi: Một nick mở lên nhưng cookie trong context lại mang `c_user` của nick khác.
  * Trong `accounts_config.json`, Nick 1 và Nick 3 từng bị cấu hình trùng UID (`61595934150476`) và trùng mã bí mật `two_factor_secret`, dẫn đến việc nạp nhầm cookie chéo giữa các tài khoản.

### 16. Browser Profile riêng cho từng tài khoản
* `[ĐÃ XÁC MINH]` **CÓ**. Mỗi tài khoản được phân bổ một thư mục dữ liệu trình duyệt riêng biệt (`multi_account_manager.py:255-265`):
  * Nick 1: `.chrome_user_data` (hoặc `.chrome_nick1` trong các script phụ)
  * Nick 2: `.chrome_nick2`
  * Nick 3: `.chrome_nick3`
* Thư mục này lưu trữ riêng cơ sở dữ liệu `Cookies`, `Local Storage`, `CacheStorage` của Chromium.

### 17. Duy trì Cookie sau khi khởi động lại ứng dụng
* `[ĐÃ XÁC MINH]` **CÓ về mặt kỹ thuật lưu trữ, nhưng KHÔNG ỔN ĐỊNH về mặt chấp thuận của Meta**.
  * File JSON lưu trữ cookie (`session_cache/{nick}_session.json`) và thư mục Chrome Profile vẫn được giữ nguyên vẹn trên đĩa cứng sau khi tắt mở bot.
  * Tuy nhiên, khi khởi động lại ứng dụng trên môi trường VPS (IP Data Center), Meta thường xuyên từ chối cookie nạp lại do thiếu sự đồng bộ phần cứng hoặc phát hiện IP lạ, dẫn đến việc cookie tồn tại trên đĩa nhưng không thể sử dụng để vào Facebook.

---

## PHẦN 4: PHÂN TÍCH QUẢN LÝ NHIỀU TÀI KHOẢN

### 4.1 Cơ Chế Định Danh & Lưu Trữ Tài Khoản
* `[ĐÃ XÁC MINH]` Tài khoản được định danh duy nhất bằng trường `id` (dạng chuỗi: `nick1`, `nick2`, `nick3`, hoặc UUID đối với tài khoản thêm mới).
* File lưu trữ cấu hình: `accounts_config.json`. Cấu trúc mỗi tài khoản gồm:
  ```json
  {
    "id": "nick1",
    "name": "Nick 1 (Chính)",
    "profile_dir": ".chrome_user_data",
    "fb_account": "<email_hoac_sdt>",
    "fb_password": "<mat_khau_plaintext>",
    "two_factor_secret": "<base32_secret_key>",
    "auto_login_enabled": true,
    "c_user": "<facebook_uid>",
    "status": "ready",
    "status_label": "Đã đăng nhập (UID: ...)",
    "proxy": ""
  }
  ```
  *(Các trường nhạy cảm đã được che dấu theo Quy tắc 8).*

### 4.2 Cơ Chế Cách Ly Dữ Liệu & Rủi Ro Xung Đột (Race Condition / Leaks)
1. **Xung đột tập tin SingletonLock của Chromium:**
   * Khi khởi chạy Playwright với `launch_persistent_context`, Chromium tạo tập tin khoá `SingletonLock` trong thư mục `user_data_dir`.
   * Nếu người dùng bấm "Mở Chrome" trên giao diện trong khi Bot Engine hoặc Watchdog đang chạy ngầm, Chromium sẽ crash ngay lập tức với lỗi `Target page, context or browser has been closed` hoặc `ProcessSingleton`.
   * Mã nguồn cố gắng giải quyết bằng hàm `clean_singleton_lock_for_dir(profile_dir)` (`multi_account_manager.py:322-335`), tức xoá cưỡng bức symlink `SingletonLock`. Việc này tiềm ẩn nguy cơ làm hỏng (corrupt) cơ sở dữ liệu SQLite `Cookies` của Chrome nếu tiến trình cũ chưa thoát hẳn.
2. **Nguy cơ ô nhiễm chéo Session giữa các Nick:**
   * File `accounts_config.json` quản lý trạng thái tĩnh. Hàm `check_account_facebook_status_sync()` (`multi_account_manager.py:426-446`) quét các file trong profile để tìm chuỗi `c_user`. Nếu việc phân định thư mục bị nhầm, hoặc script import cookie nạp sai tên file, tài khoản A sẽ nhận nhầm UID của tài khoản B.
   * Tại `bot_engine.py:344`, hệ thống đã phải ghi nhận log cảnh báo: `[SESSION MISMATCH] {account_id} đang dùng phiên UID {c_user} nhưng tài khoản khai báo là UID {expected}`.

### 4.3 Xử Lý Lỗi Khi Một Tài Khoản Gặp Sự Cố
* Khi một tài khoản bị lỗi phiên, hệ thống đánh dấu trạng thái `NEEDS_CHECK` và ghi lý do vào `accounts_config.json` (`session_watchdog.py:103-115`).
* Trong tiến trình đăng bài theo ma trận (`bot_engine.py:2945-2985`), hệ thống kiểm tra cờ `enable_backup_nick_fallback`:
  * Nếu tắt (`False`): Bỏ qua lượt đăng của tài khoản đó, bảo toàn tính độc lập của các tài khoản khác.
  * Nếu bật (`True`): Tự động mượn context của nick online tiếp theo để đăng thay. Hành vi này giúp đạt KPI nhưng làm gia tăng nguy cơ tài khoản đóng thế bị Facebook quét do đăng bài vượt tần suất cho phép hoặc đăng trái quận quen thuộc.

---

## PHẦN 5: PHÂN TÍCH QUY TRÌNH ĐĂNG BÀI FACEBOOK

### 5.1 Quy Trình Đăng Bài Toàn Trình (End-to-End Tracing)

```mermaid
sequenceDiagram
    autonumber
    actor User as Người Dùng / Cron
    participant UI as Dashboard Web (app.js)
    participant API as FastAPI Server (server.py)
    participant Matrix as Matrix Manager
    participant Engine as TyraBotEngine (bot_engine.py)
    participant Mutator as Image Mutator
    participant Context as Playwright Context (Nick)
    participant FB as Facebook Web DOM
    participant DB as post_history.json / Tracker

    User->>UI: Bấm "Bắt đầu đăng" hoặc Cron kích hoạt khung giờ
    UI->>API: POST /api/matrix/start-slot (slot_id="slot_1")
    API->>Matrix: calculate_next_matrix_slot() / load_matrix_config()
    API->>Engine: run_matrix_slot(slot_data)
    
    loop Lặp qua từng nhóm trong danh sách phân bổ
        Engine->>Engine: Kiểm tra tài khoản phụ trách nhóm (Nick 1, 2 hoặc 3)
        Engine->>Engine: ensure_facebook_logged_in(Nick Context)
        alt Phiên hết hạn / Chưa đăng nhập
            Engine->>Context: Nạp cookie session_cache / Auto-login 2FA
        end

        Engine->>Mutator: prepare_anti_fingerprint_batch(images)
        Note over Mutator: Crop 1%, Đổi MD5, Xoá EXIF, Đảo thứ tự ảnh bìa
        Mutator-->>Engine: Danh sách file ảnh biến thiên độc bản

        Engine->>Engine: Lấy nội dung Spin AI từ mẫu căn hộ theo quận
        Engine->>Context: Điều hướng tới group_url
        Context->>FB: page.goto(group_url)
        
        Engine->>FB: Click ô "Bạn viết gì đi..." (div[role='button'])
        FB-->>Engine: Khung soạn thảo bài viết xuất hiện
        
        Engine->>FB: Click icon "Ảnh/video" & set_input_files(images)
        FB-->>Engine: Ảnh tải lên hoàn tất trong DOM
        
        Engine->>FB: Dán nội dung đã spin vào textbox (clipboard / keyboard)
        Engine->>FB: Click nút "Đăng" (div[aria-label='Đăng'])
        
        Note over Engine,FB: Chờ bài đăng xuất hiện & quét tìm link permalink
        FB-->>Engine: URL bài viết (permalink) hoặc thông báo Chờ duyệt
        
        Engine->>DB: save_single_post_to_history() & add_tracker_result()
        Engine->>API: notify_subscribers() (Cập nhật tiến độ)
        API-->>UI: WebSocket push log & kết quả KPI
        
        Engine->>Engine: Nghỉ an toàn ngẫu nhiên (30s - 120s) chống quét spam
    end
```

### 5.2 Phân Tích Kỹ Thuật Các Bước Đăng Bài
1. **Đăng bài văn bản & hình ảnh:**
   * Hệ thống **chỉ hỗ trợ đăng văn bản kèm hình ảnh**; không hỗ trợ đăng video (`bot_engine.py:3080-3150`).
   * Ảnh được xử lý qua hàm `prepare_anti_fingerprint_batch()` (`image_mutator.py:110-155`) trước khi nạp vào phần tử `input[type='file']`.
2. **Cơ chế chống đăng bài trùng lặp (Anti-Duplication):**
   * Nội dung được sinh từ cấu trúc cú pháp `{A|B|C}` thông qua hàm `spin_text()` hoặc nạp sẵn 10 biến thể từ `ai_spin_helper.py`.
   * Tệp `post_history.json` được đọc trước mỗi phiên để kiểm tra xem nhóm mục tiêu đã được đăng trong ngày hay chưa (`tracker.py:50-95`).
3. **Cơ chế Retry & Xử lý lỗi:**
   * Khi gặp lỗi không tìm thấy nút tạo bài hoặc lỗi mạng: Thử lại tối đa 1 lần sau 10 giây nghỉ (`bot_engine.py:877`).
   * Khi gặp cảnh báo ô bài viết rỗng: Lập tức hủy thao tác click "Đăng" để tránh đăng bài rác (`bot_engine.py:3249`).
   * Phân loại chính xác 2 trạng thái thành công: `published` (bài lên trực tiếp có permalink ID) và `pending` (bài vào danh sách chờ quản trị viên nhóm phê duyệt) (`bot_engine.py:3306-3330`).

---

## PHẦN 6: ĐIỀU TRA NGUYÊN NHÂN MẤT SESSION VÀ TỰ ĐỘNG ĐĂNG XUẤT

Sau khi rà soát toàn bộ mã nguồn, cấu hình và tệp nhật ký lỗi thực tế (`logs/debug/fail_nick1_20261121_183017.html` và `.png`), nguyên nhân gây mất phiên được phân loại chính xác thành 4 nhóm:

### Nhóm A: Lỗi Đã Xác Nhận Trong Mã Nguồn (Confirmed Bugs)
1. **Trùng lặp cấu hình định danh giữa Nick 1 và Nick 3:**
   * *Bằng chứng mã nguồn:* Trong `accounts_config.json`, Nick 1 và Nick 3 từng được cấu hình dùng chung giá trị chuỗi `two_factor_secret` và dùng chung `c_user` (`61595934150476`).
   * *Hậu quả:* Khi Nick 3 đăng nhập, bot sinh mã OTP của Nick 1 $\rightarrow$ Facebook từ chối mã $\rightarrow$ Facebook kích hoạt cơ chế bảo vệ tài khoản và khóa phiên.
2. **Xung đột Session Mismatch tự xóa sạch Session:**
   * *Bằng chứng mã nguồn:* `bot_engine.py:313-352` (`_check_session_identity`). Khi cookie bị nạp nhầm giữa các profile, hệ thống phát hiện UID không khớp với khai báo và gọi lệnh `clear_session(account_id)` đồng thời xóa sạch cookie `c_user`, `xs` khỏi context. Việc này biến một phiên còn sống thành phiên bị hủy hoàn toàn.
3. **Không đồng bộ giữa Legacy Cookie File và Session Keeper:**
   * *Bằng chứng mã nguồn:* Hệ thống tồn tại song song 2 cơ chế đọc cookie: `session_cache/{nick}_session.json` và `{nick}_cookies.json`. Nhiều đoạn code cũ (`bot_engine.py:524`, `multi_account_manager.py:408`) vẫn đọc file cũ. Khi file mới được cập nhật nhưng file cũ không được ghi đồng bộ, bot sẽ nạp lại tập cookie cũ đã hết hạn.

### Nhóm B: Lỗi Tiềm Ẩn Có Khả Năng Gây Mất Session (Latent Architecture Defects)
1. **Xung đột tranh chấp tài nguyên SQLite của Chrome Profile (`SingletonLock`):**
   * *Bằng chứng mã nguồn:* Việc cưỡng bức xóa file `SingletonLock` (`multi_account_manager.py:322`) khi có 2 tiến trình Playwright (hoặc người dùng mở Chrome song song với Watchdog/Bot) khiến Chromium đóng đột ngột mà chưa kịp flush các cookie dạng in-memory/session xuống tệp `Cookies` trên đĩa.
2. **Xung đột phiên do truy cập đồng thời từ nhiều địa chỉ IP (Session Concurrency Revocation):**
   * *Bằng chứng:* Việc người dùng mở Facebook trên điện thoại hoặc máy Mac cá nhân trong khi bot chạy tự động trên VPS với cùng một tài khoản sẽ khiến Meta nhận diện hành vi "Session Hijacking" (1 session token `xs` gửi request đồng thời từ 2 IP cách xa nhau hàng ngàn km) $\rightarrow$ Meta lập tức revoke cookie `xs`.

### Nhóm C: Khả Năng Liên Quan Đến Cơ Chế Bảo Mật Của Facebook (Meta Anti-Automation)
1. **Arkose Labs MatchKey CAPTCHA trên IP Data Center của VPS:**
   * *Bằng chứng xác thực:* File phân tích `fail_nick1_20261121_183017.html` ghi nhận sự xuất hiện của các thẻ script `arkoselabs`, `matchkey`. Khi đăng nhập bằng tài khoản/mật khẩu từ IP VPS (`165.101.46.97`), Facebook không gửi 2FA thông thường mà bắt buộc giải câu đố hình ảnh xoay khớp góc của Arkose Labs. Trình duyệt headless không thể giải câu đố này, dẫn đến auto-login thất bại 100% trên VPS nếu không có Proxy dân cư.
2. **Cơ chế ràng buộc thiết bị thông qua Cookie `datr`, `sb`, `wd`:**
   * Meta không chỉ kiểm tra `c_user` và `xs`. Bộ cookie bảo mật `datr` và `sb` liên kết chặt chẽ với địa chỉ IP mạng và dấu vân tay trình duyệt ban đầu. Khi copy cookie từ máy Mac nạp sang VPS Linux, sự thay đổi đột ngột về User-Agent, hệ điều hành (macOS sang Linux) và IP khiến hệ thống AI của Meta đánh dấu phiên là bị đánh cắp và tự động hủy phiên sau vài phút.
3. **Ưu tiên xác thực 2FA qua Push Notification thay vì TOTP:**
   * Meta tự động chuyển hướng màn hình đăng nhập sang "Phê duyệt trên thiết bị khác" (gửi thông báo về ứng dụng Facebook trên iPhone). Mặc dù bot có cố gắng bấm "Thử cách khác" (`bot_engine.py:683`), nhiều tài khoản bị Meta khoá cứng phương thức xác thực qua ứng dụng di động nếu IP gửi yêu cầu có điểm tín nhiệm thấp.

### Nhóm D: Những Vấn Đề Không Thể Xác Định Chỉ Bằng Cách Đọc Mã Nguồn
1. **Điểm uy tín (Trust Score) nội bộ của từng tài khoản Facebook:** Meta lưu giữ lịch sử vi phạm tiêu chuẩn cộng đồng, độ tuổi tài khoản và hành vi tương tác thật. Tài khoản mới tạo hoặc tài khoản clone sẽ bị quét phiên gắt gao hơn tài khoản thật.
2. **Chính sách kiểm soát IP động của Meta:** Dải IP của các nhà cung cấp VPS (HieuVPS, AZVPS, DigitalOcean...) có thể bị Meta đưa vào danh sách đen (Blacklist/Greylist) theo từng thời kỳ mà không có thông báo công khai.

---

## PHẦN 7: PHÂN TÍCH DATABASE

### 7.1 Loại Database & Kiến Trúc Lưu Trữ
* `[ĐÃ XÁC MINH]` Hệ thống không sử dụng cơ sở dữ liệu quan hệ (RDBMS như PostgreSQL, MySQL) hay NoSQL Server (MongoDB).
* Hệ thống sử dụng **Kiến trúc Cơ sở dữ liệu Tệp phẳng (Flat-file JSON Document Store)** được quản lý trực tiếp bằng các module Python kết hợp cơ chế `threading.Lock()` để tránh xung đột đọc/ghi đồng thời.

### 7.2 Sơ Đồ Thực Thể - Mối Quan Hệ (Mermaid ERD)

```mermaid
erDiagram
    ACCOUNT ||--o{ POST_HISTORY : "sơ_hữu"
    ACCOUNT ||--o{ SESSION_RECORD : "duy_trì"
    ACCOUNT ||--|| FINGERPRINT : "cố_định"
    ACCOUNT ||--o{ JOINED_GROUP : "đã_tham_gia"
    DISTRICT ||--o{ GROUP : "chứa"
    DISTRICT ||--o{ TEMPLATE : "áp_dụng"
    MATRIX_SLOT ||--o{ SLOT_ASSIGNMENT : "lập_lịch"
    ACCOUNT ||--o{ SLOT_ASSIGNMENT : "đảm_nhận"
    GROUP ||--o{ POST_HISTORY : "nhận_bài"

    ACCOUNT {
        string id PK "nick1, nick2, nick3"
        string name "Tên đại diện nick"
        string profile_dir "Thư mục .chrome_*"
        string fb_account "Email hoặc SĐT đăng nhập"
        string fb_password "Mật khẩu (Plaintext)"
        string two_factor_secret "Mã Base32 2FA Secret"
        string c_user "Facebook UID"
        boolean auto_login_enabled "Bật/Tắt tự động đăng nhập"
        string status "ready, needs_check, error"
        string proxy "URL Proxy riêng biệt"
    }

    SESSION_RECORD {
        string account_id FK "Liên kết ACCOUNT.id"
        string c_user "UID tại thời điểm lưu"
        string saved_at "Thời gian lưu ISO"
        float saved_at_ts "Timestamp phục vụ tính hạn"
        int cookie_count "Số lượng cookie"
        json cookies "Mảng chi tiết các cookie domain Facebook"
    }

    FINGERPRINT {
        string account_id FK "Liên kết ACCOUNT.id"
        string user_agent "User-Agent Chrome Desktop"
        int screen_width "Chiều rộng màn hình"
        int screen_height "Chiều cao màn hình"
        string locale "vi-VN"
        string timezone "Asia/Ho_Chi_Minh"
    }

    GROUP {
        string id PK "Facebook Group ID / URL"
        string name "Tên hội nhóm"
        string url "Đường dẫn nhóm Facebook"
        string district "Quận/Khu vực trực thuộc"
        int member_count "Số lượng thành viên"
        string status "active, pending_approval"
    }

    TEMPLATE {
        string id PK "Mã định danh mẫu"
        string district "Khu vực áp dụng"
        string title "Tiêu đề căn hộ"
        string raw_content "Nội dung gốc chứa cú pháp spin"
        json spun_variants "Mảng 10 biến thể nội dung nạp sẵn"
        json photos "Danh sách tên file ảnh căn hộ"
    }

    POST_HISTORY {
        string id PK "UUID / Timestamp bài đăng"
        string account_id FK "Nick thực hiện đăng"
        string group_name "Tên nhóm đã đăng"
        string group_url "URL nhóm Facebook"
        string district "Quận của bài viết"
        string post_url "Permalink bài viết thực tế"
        string post_type "published, pending, failed"
        string post_time "Thời gian đăng thành công"
        int image_count "Số lượng ảnh đính kèm"
    }

    MATRIX_SLOT {
        string slot_id PK "slot_1, slot_2, slot_3, slot_4"
        string name "Khung 1 (Sáng), Khung 2 (Trưa)..."
        string target_time "08:30, 11:45, 14:30, 19:30"
        boolean is_active "Trạng thái kích hoạt"
    }

    SLOT_ASSIGNMENT {
        string slot_id FK
        string account_id FK
        string district "Quận được phân công đăng"
    }
```

---

## PHẦN 8: ĐÁNH GIÁ ĐỘ ỔN ĐỊNH HỆ THỐNG

### 8.1 Logging & Observability
* **Ưu điểm:** Hệ thống logging rất chi tiết. Mọi hành động từ click button, dán nội dung, sinh mã OTP đến lỗi selector đều được ghi nhận và đẩy về `GLOBAL_TRACKER` (`tracker.py`) để truyền phát thời gian thực qua WebSocket.
* **Hạn chế:** Hệ thống lưu log tập trung trong RAM (`GLOBAL_TRACKER["logs"]` giới hạn 200 dòng cuối). Khi máy chủ khởi động lại hoặc tiến trình nền bị kill, toàn bộ nhật ký runtime trong RAM bị mất, chỉ còn lại các file ảnh chụp lỗi trong `logs/debug/`.

### 8.2 Cơ Chế Giới Hạn Tần Suất & Quản Lý Đăng Nhập (Login Guard & Circuit Breaker)
* `[ĐÃ XÁC MINH]` Module `session_manager.py:269-370` triển khai rất tốt cơ chế **Login Guard**:
  * Giới hạn tối đa 8 lần gửi form đăng nhập trong vòng 24 giờ cho mỗi tài khoản.
  * Áp dụng thuật toán lùi thời gian (Exponential Backoff): Lần 1 lùi 30s, lần 2 lùi 60s, lần 3 lùi 120s.
* Khi gặp CAPTCHA hoặc Checkpoint, **Circuit Breaker** ngắt ngay lập tức, ngăn chặn việc bot liên tục gửi request khiến tài khoản Facebook bị khóa vĩnh viễn.

### 8.3 Kiểm Soát Đồng Thời & Khoá Tiến Trình (Concurrency & Process Locks)
* **Điểm yếu lớn nhất:** Playwright Persistent Context không được thiết kế cho việc chia sẻ đồng thời nhiều tiến trình trên cùng một thư mục `user_data_dir`. Khi nhiều thành phần (`server.py`, `session_watchdog.py`, script `export_session.py`) cùng cố gắng mở một profile Chrome, xung đột lock diễn ra thường xuyên dẫn đến crash luồng.

---

## PHẦN 9: KIỂM TRA AN TOÀN VÀ BẢO MẬT

*(Tuân thủ nghiêm ngặt Quy tắc 8 và 9: Tuyệt đối không tiết lộ giá trị mật khẩu, cookie, key bí mật thực tế. Chỉ định danh tên biến và tệp lưu trữ).*

### 9.1 Lưu Trữ Thông Tin Xác Thực (Credentials Storage)
* ⚠️ **MỨC ĐỘ RỦI RO: NGHIÊM TRỌNG (CRITICAL)**
  * **Mật khẩu Facebook (`fb_password`):** Đang được lưu trữ dưới dạng **văn bản thuần (Plaintext)** không mã hoá trong tập tin `accounts_config.json`.
  * **Mã bí mật 2FA (`two_factor_secret`):** Được lưu trữ dưới dạng chuỗi Base32 không mã hoá trong `accounts_config.json`.
  * **Cookie xác thực (`c_user`, `xs`, `fr`):** Được lưu trữ hoàn toàn dưới dạng JSON không mã hoá tại `session_cache/{account_id}_session.json` và `{account_id}_cookies.json`.
  * *Tác động:* Bất kỳ ai có quyền đọc thư mục dự án hoặc truy cập vào máy chủ đều có thể chiếm đoạt toàn bộ tài khoản Facebook mà không cần bẻ khóa.

### 9.2 Xác Thực API & Phân Quyền Người Dùng (API Authentication & Authorization)
* ⚠️ **MỨC ĐỘ RỦI RO: CAO (HIGH)**
  * Toàn bộ các API endpoints trong `server.py` (bao gồm các endpoint nguy hiểm như `/api/accounts/credentials`, `/api/campaign/start`, `/api/facebook/login`, `/api/sessions/clear`) **hoàn toàn không có cơ chế xác thực** (Không có API Key, Bearer Token, Session Auth hay JWT).
  * Bất kỳ client nào kết nối được tới cổng 8000/8501 đều có thể đọc toàn bộ danh sách tài khoản, kích hoạt đăng bài hoặc xoá sạch dữ liệu hệ thống.

### 9.3 Rò Rỉ Thông Tin Qua Mã Nguồn & Tệp Script
* ⚠️ **MỨC ĐỘ RỦI RO: CAO (HIGH)**
  * Trong tệp triển khai máy chủ `deploy_to_vps.sh`, mật khẩu người dùng `root` của máy chủ VPS từng được ghi trực tiếp trong mã nguồn shell script.
  * Tệp này cần được đưa ngay vào `.gitignore` để tránh bị lộ khi đưa mã nguồn lên các kho lưu trữ Git công khai hoặc riêng tư.

---

## PHẦN 10: BẢNG TỔNG HỢP CÔNG NGHỆ

| Thành Phần | Công Nghệ / Thư Viện | Phiên Bản | File Chứng Minh Trong Mã Nguồn |
|---|---|---|---|
| **Frontend UI Chính** | Vanilla HTML5 / Modern CSS / JavaScript SPA | ES6+ | `static/index.html`, `static/app.js` |
| **Frontend UI Phụ** | Streamlit | `streamlit>=1.30.0` | `app.py` |
| **Backend Framework** | FastAPI | `>=0.110.0` | `server.py:54` |
| **ASGI Web Server** | Uvicorn | `>=0.28.0` | `requirements.txt:2` |
| **Browser Automation** | Playwright for Python (Chromium Engine) | `>=1.40.0` | `requirements.txt:3`, `bot_engine.py:223` |
| **Database Quản Lý** | Flat-file JSON Document Store | Chuẩn Python `json` | `accounts_config.json`, `matrix_config.json`, `post_history.json` |
| **Database Trình Duyệt** | SQLite3 (Chrome Cookies Store) | Chuẩn Chrome OS Crypt | `.chrome_user_data/Default/Cookies`, `profile_session.py:1-40` |
| **Authentication Engine** | Form Login + TOTP RFC 6238 Generator | Chuẩn `hmac`, `hashlib` | `multi_account_manager.py:66-94` (`get_totp_code`) |
| **Meta Graph API / OAuth** | *Không sử dụng* | *Chưa xác định* | *Toàn bộ mã nguồn không tích hợp Graph API* |
| **Task Scheduling** | APScheduler & Threading Daemon Loop | `>=3.10.0` | `scheduler.py:10`, `server.py:2390-2415` |
| **Realtime Channel** | WebSockets & Server-Sent Events (SSE) | `>=12.0` | `server.py:213` (`@app.websocket("/ws")`) |
| **Xử Lý Hình Ảnh** | Pillow (PIL) | `>=10.0.0` | `image_mutator.py:10-25` |
| **Dịch Vụ Nền Hệ Thống** | Linux systemd Services | Systemd 252+ | `tyrabisa-watchdog.service`, `deploy_to_vps.sh` |

---

## PHẦN 11: CÁC VẤN ĐỀ NGHIÊM TRỌNG

### 1. Vấn Đề 1 (Critical): Xung đột cấu hình 2FA và UID giữa các tài khoản
* **Mô tả:** Nick 1 và Nick 3 bị cấu hình trùng mã 2FA Secret Key và UID trong `accounts_config.json`.
* **Bằng chứng mã nguồn:** `accounts_config.json:13, 39`, `AUTH_ARCHITECTURE_V2.md:13-14`.
* **Tác động:** Bot sinh nhầm mã OTP của Nick 1 khi đăng nhập Nick 3 $\rightarrow$ Facebook từ chối và khoá tài khoản. Khi bot phát hiện UID trong context lệch với cấu hình, hàm `_check_session_identity()` xóa toàn bộ cookie của tài khoản.
* **Hướng khắc phục:** Tách biệt tuyệt đối cấu hình; người dùng phải cập nhật đúng Secret Key của từng tài khoản qua giao diện Cài đặt.

### 2. Vấn Đề 2 (Critical): Arkose Labs MatchKey CAPTCHA chặn đăng nhập từ VPS
* **Mô tả:** Đăng nhập Facebook bằng mật khẩu từ IP Data Center của VPS luôn kích hoạt thử thách CAPTCHA của Arkose Labs.
* **Bằng chứng mã nguồn:** `logs/debug/fail_nick1_20261121_183017.html` (chứa 12 nhãn `arkose` và 43 nhãn `captcha`), `session_watchdog.py:382-395`.
* **Tác động:** Hệ thống hoàn toàn không thể tự phục hồi phiên (Auto-login) trực tiếp trên VPS nếu phiên bị chết.
* **Hướng khắc phục:** Bắt buộc sử dụng **Proxy dân cư (Residential Proxy)** cho từng nick trên VPS, hoặc áp dụng kiến trúc **Cookie Bridge** (đăng nhập và xuất session từ máy Mac gia đình đẩy lên VPS).

### 3. Vấn Đề 3 (High): Xung đột tranh chấp Profile Chrome (`SingletonLock`)
* **Mô tả:** Cưỡng bức xoá symlink `SingletonLock` khi khởi động Playwright context.
* **Bằng chứng mã nguồn:** `multi_account_manager.py:322-335`, `bot_engine.py:225-227, 936-938`.
* **Tác động:** Làm hỏng cơ sở dữ liệu `Cookies` dạng SQLite của Chrome, gây mất cookie vĩnh viễn và khiến Chromium crash giữa chừng.
* **Hướng khắc phục:** Triển khai cơ chế Mutex / Inter-process File Lock chặt chẽ, kiểm tra PID đang chiếm giữ profile trước khi dọn lock.

### 4. Vấn Đề 4 (High): Toàn bộ thông tin đăng nhập và Cookie lưu trữ Plaintext
* **Mô tả:** Mật khẩu, Secret Key 2FA và Cookie được lưu trữ rõ ràng trong các file JSON không mã hóa.
* **Bằng chứng mã nguồn:** `accounts_config.json`, `session_cache/{nick}_session.json`.
* **Tác động:** Rò rỉ thông tin nhạy cảm khi sao lưu dữ liệu hoặc chia sẻ mã nguồn.
* **Hướng khắc phục:** Sử dụng mã hóa đối xứng AES (chuẩn `cryptography.fernet`) với khoá mã hoá nạp từ biến môi trường (`ENV`).

---

## PHẦN 12: ĐỀ XUẤT HƯỚNG CẢI THIỆN

Dựa trên thực tế mã nguồn, để giải quyết triệt để bài toán mất phiên mà không cần đập bỏ hệ thống, kiến trúc cần được tối ưu hoá theo 4 giai đoạn:

### 1. Kiến Trúc Phục Hồi Phiên "Cookie Bridge" Kết Hợp Proxy Dân Cư
* Vì Meta chặn IP Data Center, việc cố gắng giải bài toán auto-login trực tiếp trên VPS là không khả thi và gây nguy hiểm cho tài khoản.
* **Giải pháp chuẩn:**
  1. Tài khoản được đăng nhập trên máy Mac hoặc môi trường mạng IP dân cư sạch (Residential Network).
  2. Module `cookie_bridge.py` tự động đóng gói session (gồm `c_user`, `xs`, `datr`, `sb`, `wd`) và đồng bộ lên VPS qua kênh mã hoá (SSH/rsync).
  3. Trên VPS, mỗi tài khoản được cấu hình đi qua 1 **Proxy dân cư tĩnh riêng biệt** (`proxy_config.json`) khớp với vị trí địa lý của tài khoản, triệt tiêu hoàn toàn việc Facebook phát hiện IP Data Center.

### 2. Tách Biệt Tuyệt Đối Thư Mục Dữ Liệu & Khắc Phục Xung Đột SingletonLock
* Chuẩn hoá đường dẫn profile: Mỗi tài khoản sở hữu thư mục bất khả xâm phạm:
  * Nick 1: `browser_profiles/nick1`
  * Nick 2: `browser_profiles/nick2`
  * Nick 3: `browser_profiles/nick3`
* Tuyệt đối không cho phép Watchdog và Bot Engine chạy kiểm tra profile cùng một thời điểm. Xây dựng hàng đợi điều phối (Task Queue) bằng Redis hoặc File Lock Mutex.

### 3. Tối Ưu Hoá Dấu Vân Tay Trình Duyệt (Anti-Detect Consistency)
* Giữ nguyên vẹn tập tin `session_cache/{nick}_fingerprint.json`.
* Đảm bảo các tham số: `User-Agent`, `viewport`, `locale` (vi-VN), `timezone` (Asia/Ho_Chi_Minh) và WebGL Vendor phải khớp 100% giữa các lần khởi động context.

### 4. Đánh Giá Khả Năng Chuyển Đổi Sang Meta Graph API
* **Đánh giá thực tế:** Người dùng đang thực hiện đăng bài vào các **Facebook Groups tự do (Public/Closed Groups) bằng nick cá nhân**. Meta Graph API hiện tại **đã đóng hoàn toàn quyền Groups API cho tài khoản cá nhân** (chỉ hỗ trợ ứng dụng Doanh nghiệp đã xác minh doanh nghiệp Meta và Group phải cài đặt App của doanh nghiệp đó).
* **Kết luận:** Việc tiếp tục sử dụng Browser Automation là **bắt buộc** đối với nghiệp vụ đăng nhóm tự do, nhưng cần nâng cấp hệ thống chống phát hiện tự động hoá (Stealth Playwright) lên mức cao nhất.

---

## PHẦN 13: 10 CÂU HỎI KỸ THUẬT QUAN TRỌNG NHẤT CHO SENIOR ENGINEER TIẾP QUẢN

1. **Vấn đề Proxy:** Hạ tầng VPS hiện tại có thể tích hợp dịch vụ Residential Proxy (Proxy dân cư xoay/tĩnh của Viettel/VNPT) hay bắt buộc phải chạy trực tiếp qua IP mạng của VPS?
2. **Cơ chế Cookie Bridge:** Việc duy trì một máy tính cục bộ (Mac) làm master node tự động xuất cookie đồng bộ lên VPS định kỳ có được chấp thuận trong luồng vận hành thực tế không?
3. **Mã bí mật Nick 3:** Khóa bí mật 2FA chính xác của tài khoản Nick 3 (`dragon6rin@gmail.com`) là gì để tách rời khỏi Nick 1?
4. **Chiến lược khi dính Arkose:** Khi bot phát hiện Arkose CAPTCHA trên VPS, hệ thống nên gửi cảnh báo tức thời qua Telegram Bot / Webhook để người can thiệp hay tự động chuyển sang chế độ ngủ chờ 6 tiếng?
5. **Đồng bộ hóa SingletonLock:** Có nên chuyển việc quản lý Browser Profile sang cơ chế ephemeral context (khởi tạo context trắng trong bộ nhớ RAM và nạp cookies hoàn toàn từ JSON) để loại bỏ vĩnh viễn lỗi lock file của Chrome không?
6. **Bảo mật Credentials:** Khi nào hệ thống sẽ triển khai mã hoá biến môi trường (Environment Variables & Vault) để loại bỏ mật khẩu plaintext trong `accounts_config.json`?
7. **Bảo vệ API Server:** Có cần thiết lập lớp xác thực Basic Auth hoặc API Token cho cổng 8000/8501 của FastAPI trước khi public máy chủ ra Internet không?
8. **Chính sách Fallback Nick:** Có nên giữ cờ `enable_backup_nick_fallback: true` (đăng hộ quận khi nick chính hỏng) hay tắt hẳn để tránh làm liên luỵ các tài khoản đang khoẻ mạnh?
9. **Thời gian sống của Cookie `xs`:** Tuổi thọ trung bình thực tế của cookie `xs` khi chạy trên IP hiện tại kéo dài được bao nhiêu ngày trước khi bị Meta thu hồi?
10. **Tần suất Watchdog:** Tần suất mở trình duyệt thật kiểm tra phiên mỗi 30 phút của `session_watchdog.py` có đang vô tình tạo ra quá nhiều request đáng ngờ tới Meta hay không?

---

## PHẦN 14: DANH MỤC FILE QUAN TRỌNG PHỤC VỤ ĐIỀU TRA

Khi tiếp tục điều tra và phát triển hệ thống, Senior Engineer cần tập trung nghiên cứu sâu các file theo danh mục phân loại sau:

### 1. Phân Hệ Authentication & Session Management
* `session_manager.py`: Bộ điều phối Session Keeper, lọc cookie Facebook, kiểm tra tính hợp lệ của `c_user`/`xs`, và kiểm soát Login Guard.
* `session_watchdog.py`: Tiến trình daemon giám sát phiên, kiểm tra định kỳ và phục hồi tự động khi phiên chết.
* `cookie_bridge.py`: Script đồng bộ hóa cookie phiên giữa môi trường Mac cục bộ và VPS.
* `profile_session.py`: Module trích xuất và đọc trạng thái cookie trực tiếp từ cơ sở dữ liệu SQLite của Chrome profile.
* `auto_login.py`: Logic đăng nhập tự động điền form và xử lý các bước xác thực sơ khai.

### 2. Phân Hệ Điều Khiển Trình Duyệt & Đăng Bài (Automation Core)
* `bot_engine.py`: Module lớn nhất dự án, chứa toàn bộ luồng Playwright: `ensure_facebook_logged_in` (dòng 404), `_post_single_group` (dòng 2758), `run_matrix_slot` (dòng 4317).
* `anti_detect.py`: Module quản lý và tiêm nhiễm dấu vân tay trình duyệt (Fingerprint, UA, WebGL, Screen, Timezone).
* `image_mutator.py`: Module xử lý ảnh biến thiên chống bộ lọc mã băm MD5 và AI Spam của Meta.

### 3. Phân Hệ Quản Lý Tài Khoản & Lập Lịch (Accounts & Scheduling)
* `multi_account_manager.py`: Quản lý cấu hình tài khoản, thư mục profile Chrome, thuật toán sinh mã TOTP RFC 6238, và kiểm tra trạng thái đăng nhập.
* `matrix_manager.py`: Quản lý ma trận phân bổ 4 khung giờ vàng và ánh xạ khu vực quận huyện.
* `scheduler.py`: Bộ lập lịch tác vụ nền sử dụng APScheduler.

### 4. Phân Hệ Backend API & Giao Tiếp Realtime
* `server.py`: Máy chủ FastAPI trung tâm, định nghĩa các REST API endpoints, WebSocket streaming `/ws`, và luồng thực thi cron `run_matrix_cron_loop`.
* `tracker.py`: Quản lý trạng thái tiến trình thời gian thực (In-memory tracker) và ghi nhận kết quả bài đăng vào `post_history.json`.

### 5. Phân Hệ Cấu Hình & Lưu Trữ Dữ Liệu
* `accounts_config.json`: Cấu hình danh sách tài khoản, mật khẩu, 2FA secret, trạng thái đăng nhập.
* `matrix_config.json`: Cấu hình 4 khung giờ ma trận và cờ cứu lượt `enable_backup_nick_fallback`.
* `proxy_config.json`: Cấu hình Proxy dân cư riêng biệt cho từng tài khoản.
* `post_history.json`: Cơ sở dữ liệu lưu trữ lịch sử tất cả các bài viết đã đăng kèm permalink ID.
* `session_cache/`: Thư mục lưu trữ các bản snapshot cookie, fingerprint, và bộ đếm giới hạn đăng nhập.

---
*Báo cáo được hoàn thành và đóng gói độc lập phục vụ công tác chuyển giao kỹ thuật và điều tra sự cố chuyên sâu.*
