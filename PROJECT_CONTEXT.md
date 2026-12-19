# 🏢 TÀI LIỆU KIẾN TRÚC HỆ THỐNG - TYRA FACEBOOK PERFORMANCE ASSISTANT (V2.0)

> **File:** `PROJECT_CONTEXT.md`  
> **Cập nhật lần cuối:** 19/11/2026  
> **Mục tiêu:** Cung cấp tài liệu tổng quan toàn bộ kiến trúc, luồng hoạt động giữa các module, cấu trúc file dữ liệu và danh sách tính năng đang trong quá trình phát triển (WIP) cho dự án Trợ lý Đăng bài BĐS Tyra.

---

## 📑 MỤC LỤC
1. [Tổng Quan Dự Án & Công Nghệ](#1-tổng-quan-dự-án--công-nghệ)
2. [Kiến Trúc Tổng Thể & Vai Trò Các File](#2-kiến-trúc-tổng-thể--vai-trò-các-file)
3. [Luồng Hoạt Động Giữa Các Module Chính](#3-luồng-hoạt-động-giữa-các-module-chính)
   - [3.1. Sự khác biệt giữa `app.py` và `server.py`](#31-sự-khác-biệt-giữa-apppy-và-serverpy)
   - [3.2. Luồng thực thi chi tiết (`server.py` ⇄ `bot_engine.py` ⇄ `tracker.py`)](#32-luồng-thực-thi-chi-tiết)
   - [3.3. Quy trình 7 bước đăng bài chuẩn](#33-quy-trình-7-bước-đăng-bài-chuẩn)
4. [Cấu Trúc Chi Tiết Các File Cấu Hình JSON](#4-cấu-trúc-chi-tiết-các-file-cấu-hình-json)
   - [`accounts_config.json`](#41-accounts_configjson)
   - [`config.json`](#42-configjson)
   - [`templates_config.json`](#43-templates_configjson)
   - [`matrix_config.json`](#44-matrix_configjson)
   - [`nick1_joined_groups.json`](#45-nick1_joined_groupsjson)
   - [`groups_config.json` & `groups_detail.json`](#46-groups_configjson--groups_detailjson)
5. [Danh Sách Các Tính Năng Đang Làm Dở (Work In Progress)](#5-danh-sách-các-tính-năng-đang-làm-dở-work-in-progress)
6. [Hướng Dẫn Vận Hành & Khắc Phục Sự Cố Trên macOS](#6-hướng-dẫn-vận-hành--khắc-phục-sự-cố-trên-macos)

---

## 1. TỔNG QUAN DỰ ÁN & CÔNG NGHỆ

Hệ thống **Tyra Facebook Performance Assistant** là phần mềm tự động hóa toàn diện quy trình Marketing BĐS (Căn hộ dịch vụ - CHDV tại TP.HCM), tích hợp:
- Tự động lấy nội dung spin bài viết từ nền tảng quản trị **Tyrahome**.
- Đăng bài vào các **Hội nhóm Facebook** được phân loại thông minh theo từng Quận (Quận 1, Quận 3, Bình Thạnh, Phú Nhuận, Tân Bình, Quận 10...).
- Tự động hóa quá trình **Báo bài ghi nhận KPI** ngược lại hệ thống Tyrahome.
- Cơ chế **Đa tài khoản (3 Nick Facebook độc lập)**, luân chuyển đăng xen kẽ chống thuật toán phát hiện spam của Meta.
- **Biến thiên hình ảnh chống AI (Anti-Fingerprint):** Cắt viền ngẫu nhiên (Smart Crop), xóa siêu dữ liệu EXIF, đổi mã băm MD5/SHA-256 để mỗi bài đăng là một bộ ảnh độc nhất vô nhị.

### Công nghệ sử dụng:
- **Backend:** Python 3.14, FastAPI, Uvicorn, WebSockets, Asyncio, Threading.
- **Tự động hóa trình duyệt:** Playwright (Chromium/Google Chrome engine).
- **Xử lý ảnh:** Pillow (PIL), ExifOps, ImageEnhance.
- **Giao diện người dùng:** Single Page Application (HTML5, Modern CSS, Vanilla JS, WebSocket client), phục vụ tối ưu nhất trên trình duyệt Safari macOS.

---

## 2. KIẾN TRÚC TỔNG THỂ & VAI TRÒ CÁC FILE

```mermaid
flowchart TD
    subgraph Frontend["Giao diện Người Dùng (Safari / macOS)"]
        UI["static/index.html + static/app.js<br/>(SPA 7 Tabs)"]
    end

    subgraph ServerLayer["Tầng API & Điều Phối (server.py)"]
        FastAPI["FastAPI REST Endpoints"]
        WS["WebSocket Hub /ws<br/>(ConnectionManager)"]
        CronThread["Background Scheduler<br/>(Matrix Cron 24/24)"]
    end

    subgraph DataConfigs["Tầng Dữ Liệu & Cấu Hình"]
        AC_CFG[("accounts_config.json")]
        CFG[("config.json")]
        TPL_CFG[("templates_config.json")]
        MTX_CFG[("matrix_config.json")]
        N1_GRP[("nick1_joined_groups.json")]
        GRP_CFG[("groups_config.json")]
        TPL_IMG[("template_images/<folder>")]
    end

    subgraph CoreEngine["Tầng Động Cơ Tự Động Hóa"]
        BOT["bot_engine.py<br/>(TyraFacebookBot)"]
        TRACKER["tracker.py<br/>(Global Tracker State Store)"]
        MAM["multi_account_manager.py<br/>(Quản lý 3 Chrome Profiles)"]
        MUTATOR["image_mutator.py<br/>(Chống quét AI ảnh)"]
        DISTRICT["district_helper.py<br/>(Regex lọc Quận)"]
        MTX_MGR["matrix_manager.py<br/>(Điều phối 4 Khung Giờ)"]
    end

    subgraph Browsers["Tầng Trình Duyệt Thực Tế"]
        CH_N1[("Chrome Profile Nick 1<br/>.chrome_user_data")]
        CH_N2[("Chrome Profile Nick 2<br/>.chrome_nick2")]
        CH_N3[("Chrome Profile Nick 3<br/>.chrome_nick3")]
        TYRA["Cổng Quản Trị Tyrahome"]
        FB["Facebook Groups Desktop"]
    end

    UI <-->|HTTP REST & WebSocket| ServerLayer
    ServerLayer <--> DataConfigs
    ServerLayer -->|Khởi chạy luồng Thread| BOT
    BOT <--> TRACKER
    TRACKER -->|Pub/Sub Event| WS
    BOT --> MAM
    BOT --> MUTATOR
    BOT --> DISTRICT
    ServerLayer --> MTX_MGR
    MAM --> CH_N1
    MAM --> CH_N2
    MAM --> CH_N3
    BOT --> TYRA
    BOT --> FB
```

### Bảng phân công nhiệm vụ các file:

| Tên File | Vai Trò & Chức Năng Chính |
| :--- | :--- |
| **`server.py`** | **Production Core Server (V2.0):** Khởi tạo FastAPI server cổng `8501`, cấp phát Static Files, xử lý mọi REST APIs (mẫu bài, ảnh, tài khoản, quét nhóm, ma trận), quản lý kênh WebSocket truyền trạng thái thời gian thực đến giao diện. |
| **`app.py`** | **Legacy UI (V1.0):** Giao diện Streamlit cũ trước đây. Hiện tại đã được thay thế hoàn toàn bởi `server.py` + giao diện web HTML5/JS hiện đại. |
| **`bot_engine.py`** | **Automation Engine:** Bộ não điều khiển Playwright tương tác với Facebook và Tyrahome. Thực hiện quy trình đăng 7 bước, báo KPI, quét nhóm Facebook thực tế, và cho nick phụ tự động tham gia nhóm. |
| **`multi_account_manager.py`** | **Quản trị đa tài khoản:** Quản lý 3 thư mục profile Chrome riêng rẽ, kiểm tra trạng thái đăng nhập qua SQLite cookies (tìm `c_user`), hỗ trợ hoán đổi nick (Swap), mở Chrome bằng lệnh macOS `/usr/bin/open`. |
| **`matrix_manager.py`** | **Ma trận tiếp thị:** Quản lý logic 4 khung giờ vàng (Sáng, Trưa, Chiều, Tối), tính toán lượt đăng xoay vòng xen kẽ 3 nick để phủ sóng 120 bài/ngày mà không chạm ngưỡng spam của Meta. |
| **`image_mutator.py`** | **Chống quét ảnh:** Xóa EXIF, Smart Crop viền ngẫu nhiên (0.5% - 1.5%), biến thiên màu sắc micro-jitter, đổi mã hash MD5 trước khi đính kèm ảnh vào Facebook. |
| **`district_helper.py`** | **Nhận diện địa lý:** Chứa từ điển Regex nhận diện quận/huyện từ tên nhóm, lọc nhóm theo quận của căn hộ, quản lý danh bạ 45 nhóm mẫu. |
| **`tracker.py`** | **State Store:** Quản lý trạng thái tiến độ thời gian thực (đang ở bước nào, tại Tyrahome hay Facebook, đếm ngược nghỉ an toàn, danh sách kết quả đăng bài). Áp dụng pattern Pub/Sub để bắn qua WebSocket. |
| **`static/index.html`** & **`static/app.js`** | **Giao diện Client (SPA):** Giao diện Dark mode gồm 7 tab: Studio Đăng bài, Ma trận 4 khung giờ, Quản lý 3 Nick FB, Quản lý Mẫu & Kho ảnh, Quản lý nhóm 45, Báo cáo KPI, Terminal nhật ký. |
| **`run.sh`** | **Script khởi động chuẩn:** Tự động định vị Python `.venv`, dọn tiến trình cũ, khởi chạy `uvicorn server:app --port 8501` và tự mở giao diện trên Safari. |
| **`vao_facebook_nickX.command`** | **Phím tắt macOS:** File thực thi 1-click trên màn hình Mac để mở nhanh từng cửa sổ Chrome của từng Nick khi cần kiểm tra hoặc chat Messenger. |

---

## 3. LUỒNG HOẠT ĐỘNG GIỮA CÁC MODULE CHÍNH

### 3.1. Sự khác biệt giữa `app.py` và `server.py`
- **`app.py` (Streamlit V1.0):**
  - Chạy bằng lệnh: `streamlit run app.py`.
  - Nhược điểm: Streamlit bị cơ chế tự động chạy lại toàn bộ script khi state thay đổi (re-run), khó kiểm soát luồng nền, không hỗ trợ đa kết nối thời gian thực mượt mà, giao diện khó tùy biến chuyên sâu.
- **`server.py` (FastAPI + WebSockets V2.0 - Hiện Tại):**
  - Chạy bằng lệnh: `.venv/bin/python3 -m uvicorn server:app --port 8501` (được đóng gói trong `run.sh`).
  - Ưu điểm: Tốc độ cao, tách bạch hoàn toàn Backend và Frontend, giao diện HTML5/JS phản hồi ngay lập tức, WebSocket phát tín hiệu mỗi mili-giây, quản lý nhiều luồng Thread song song độc lập mà không bao giờ lag giao diện.

### 3.2. Luồng thực thi chi tiết
1. **Khởi động:**
   - Người dùng bấm chạy `run.sh` ➔ Khởi động `server.py` cổng `8501` ➔ Safari tự động mở `http://127.0.0.1:8501`.
   - `static/app.js` khởi tạo kết nối WebSocket đến `ws://127.0.0.1:8501/ws`.
2. **Kích hoạt chiến dịch:**
   - Người dùng cấu hình thông số ở Tab 1 (hoặc Tab 2 Ma trận) và bấm **"Bắt đầu chiến dịch"**.
   - `app.js` gửi HTTP POST (ví dụ: `/api/campaign/start` hoặc `/api/matrix/start`) kèm payload JSON.
   - `server.py` dừng bot cũ nếu có, khởi tạo luồng chạy mới `threading.Thread(target=run_worker, daemon=True)` chứa `TyraFacebookBot()`.
3. **Phản hồi trạng thái (Feedback Loop):**
   - Trong quá trình chạy, `bot_engine.py` gọi hàm `update_tracker(...)` và `add_tracker_log(...)`.
   - `tracker.py` nhận thông tin mới ➔ Kích hoạt hàm callback `notify_subscribers()` ➔ `server.py` đóng gói thành JSON `{"type": "tracker_update", "data": ...}` ➔ Bắn qua WebSocket đến trình duyệt.
   - `static/app.js` nhận message ➔ Cập nhật ngay thanh tiến trình 7 bước, đồng hồ đếm ngược, và dòng nhật ký hiển thị mà không cần tải lại trang.

### 3.3. Quy trình 7 bước đăng bài chuẩn
Mỗi nhóm được bot xử lý qua một chu trình khép kín gồm 7 bước:
```
[Bước 1: 🏢 Chuẩn bị Tyra] 
  ➔ Tải mẫu từ Tyrahome (hoặc lấy mẫu cục bộ) + nạp album ảnh phòng vào bộ nhớ tạm.
[Bước 2: 🌐 Mở Nhóm FB] 
  ➔ Trình duyệt truy cập vào link nhóm Facebook tương ứng với Quận của căn hộ.
[Bước 3: 📷 Đính Kèm Ảnh] 
  ➔ Đưa ảnh qua bộ lọc 'image_mutator.py' (Smart Crop, xóa EXIF, đổi MD5) và nạp vào khung đính kèm.
[Bước 4: ✍️ Dán Bài Viết] 
  ➔ Dán văn bản mô tả căn phòng đã spin AI tự nhiên vào bài viết.
[Bước 5: 🚀 Đăng & Chờ Load] 
  ➔ Bấm nút 'Đăng' (Post) và chờ Facebook hoàn tất nạp bài, trích xuất ID/URL bài viết vừa đăng.
[Bước 6: 📊 Báo Bài KPI] 
  ➔ Trở về tab Tyrahome, dán link bài viết vào trường báo cáo KPI để ghi nhận chỉ tiêu hàng ngày.
[Bước 7: 😴 Nghỉ An Toàn] 
  ➔ Dừng nghỉ ngẫu nhiên (5-45 giây tùy cấu hình) để làm nguội tài khoản, chống checkpoint.
```

---

## 4. CẤU TRÚC CHI TIẾT CÁC FILE CẤU HÌNH JSON

### 4.1. `accounts_config.json`
Quản lý danh sách các hồ sơ trình duyệt Facebook độc lập trên máy Mac:
```json
[
  {
    "id": "nick1",                                     // Định danh tài khoản (nick1: Nick Chính)
    "name": "Nick 1 (Chính)",                          // Tên hiển thị trên giao diện
    "profile_dir": ".chrome_user_data",                // Thư mục chứa session & cookies của Nick 1
    "fb_account": "",                                  // Email/SĐT đăng nhập (tùy chọn)
    "status": "ready",                                 // 'ready' (Đã đăng nhập) | 'not_logged_in'
    "status_label": "Đã đăng nhập (UID: 10008928374)", // Nhãn hiển thị trạng thái và UID quét được
    "user_name": "",                                   // Tên Facebook của tài khoản
    "c_user": "10008928374"                            // ID tài khoản Facebook thực tế đọc từ cookie
  },
  {
    "id": "nick2",
    "name": "Nick 2 (Vệ tinh 1)",
    "profile_dir": ".chrome_nick2",                    // Profile độc lập hoàn toàn với nick1
    "fb_account": "",
    "status": "not_logged_in",
    "status_label": "Chưa đăng nhập",
    "user_name": "",
    "c_user": null
  },
  {
    "id": "nick3",
    "name": "Nick 3 (Vệ tinh 2)",
    "profile_dir": ".chrome_nick3",
    "fb_account": "",
    "status": "not_logged_in",
    "status_label": "Chưa đăng nhập",
    "user_name": "",
    "c_user": null
  }
]
```

### 4.2. `config.json`
Lưu thông tin đăng nhập tài khoản hệ thống Tyrahome và tài khoản phụ:
```json
{
  "tyra_email": "thanhvvv095@gmail.com",
  "tyra_password": "********************",
  "fb_account": "2351060033thanh@ou.edu.vn",
  "fb_password": "********************"
}
```

### 4.3. `templates_config.json`
Kho lưu trữ các mẫu bài viết căn hộ (được đồng bộ từ Tyrahome hoặc do người dùng tự tạo):
```json
[
  {
    "name": "TRẦN HƯNG ĐẠO, QUẬN 1",                  // Tên mẫu căn hộ
    "info": "Của tôi · 5 biến thể",                   // Thông tin số biến thể spin
    "full_text": "📍 ĐỊA CHỈ: TRẦN HƯNG ĐẠO, QUẬN 1 📍\n🌿 STUDIO BAN CÔNG...", // Nội dung mẫu phòng
    "district": "Quận 1",                             // Quận áp dụng (được tự động trích xuất)
    "photos": [                                       // Danh sách ảnh phòng cố định trên máy Mac
      "/Users/.../tyrabisa/template_images/TRAN_HUNG_DAO_abc/photo_1.jpg",
      "/Users/.../tyrabisa/template_images/TRAN_HUNG_DAO_abc/photo_2.jpg"
    ]
  }
]
```

### 4.4. `matrix_config.json`
Cấu hình Ma trận tiếp thị đa tài khoản 4 khung giờ vàng mỗi ngày:
```json
{
  "is_active": false,                       // Trạng thái bật/tắt toàn bộ ma trận
  "auto_cron_enabled": false,               // Bật/tắt tự động chạy ngầm 24/24 theo giờ
  "enable_anti_fingerprint": true,          // Bật cơ chế biến thiên ảnh chống AI
  "delay_interleaved_min": 25,              // Giãn cách an toàn tối thiểu giữa các lần đăng (giây)
  "delay_interleaved_max": 45,              // Giãn cách an toàn tối đa
  "target_groups_per_district": 10,         // Mục tiêu số nhóm mỗi quận trong 1 khung giờ
  "slots": [
    {
      "id": "morning",
      "time": "08:00",
      "label": "🌅 Sáng (08:00)",
      "name": "Khung Giờ Vàng Buổi Sáng",
      "enabled": true,
      "rotations": [
        { "district": "Quận 1", "nick_id": "nick1", "template_name": "Trần Đình Xu quận 1", "max_groups": 10 },
        { "district": "Quận 3", "nick_id": "nick2", "template_name": "Trần Quang Diệu quận 3", "max_groups": 10 },
        { "district": "Quận 10", "nick_id": "nick3", "template_name": "Trần Đình Xu quận 1", "max_groups": 10 }
      ]
    },
    {
      "id": "noon",
      "time": "11:45",
      "label": "☀️ Trưa (11:45)",
      "name": "Khung Giờ Vàng Buổi Trưa",
      "enabled": true,
      "rotations": [
        { "district": "Quận 3", "nick_id": "nick1", "template_name": "Trần Quang Diệu quận 3", "max_groups": 10 },
        { "district": "Quận 10", "nick_id": "nick2", "template_name": "Trần Đình Xu quận 1", "max_groups": 10 },
        { "district": "Quận 1", "nick_id": "nick3", "template_name": "Trần Đình Xu quận 1", "max_groups": 10 }
      ]
    }
    // (Bao gồm thêm khung afternoon 15:00 và evening 19:30)
  ]
}
```

### 4.5. `nick1_joined_groups.json`
Danh sách các hội nhóm Facebook thực tế mà Nick chính đã tham gia:
```json
{
  "updated_at": "2026-11-19 00:47:40",
  "account_id": "nick1",
  "total_groups": 48,
  "groups": [
    {
      "name": "HỘI PHÒNG TRỌ QUẬN 1 - TÂN ĐỊNH - ĐA KAO",
      "url": "https://facebook.com/groups/phongtroquan1chinhchu",
      "group_id": "phongtroquan1chinhchu"
    }
  ]
}
```

### 4.6. `groups_config.json` & `groups_detail.json`
Danh bạ 45 nhóm mẫu có sẵn trong hệ thống Tyrahome, phục vụ việc phân loại nhóm theo Quận và bộ lọc thành viên.

---

## 5. DANH SÁCH CÁC TÍNH NĂNG ĐANG LÀM DỞ (WORK IN PROGRESS)

Dưới đây là bảng tổng hợp các tính năng đang trong quá trình hoàn thiện hoặc cần hoàn thiện tiếp:

| STT | Tính Năng / Thành Phần | Trạng Thái Hiện Tại | Vấn Đề Kỹ Thuật Còn Tồn Đọng | Kế Hoạch Tiếp Theo |
| :---: | :--- | :---: | :--- | :--- |
| **1** | **Nick Phụ Tự Động Tham Gia Nhóm (`auto_join_groups`)** | 🟡 **Hoàn thành 80%** (Đã có API & giao diện) | Nick 2 & Nick 3 hiện chưa được người dùng đăng nhập Facebook trên máy Mac (`is_logged_in: False`). Khi chạy, bot tự động bỏ qua để tránh lỗi. Đồng thời chưa có bộ AI tự động trả lời các câu hỏi khảo sát khi xin vào nhóm (Membership Questions). | Hướng dẫn người dùng đăng nhập Nick 2 & 3 qua nút *Mở Chrome Đăng Nhập*; bổ sung logic tự động điền câu trả lời mẫu cho quy tắc nhóm. |
| **2** | **Quét Nhóm Thực Tế Của Nick Chính (`scan_joined_groups`)** | 🟢 **Hoàn thành 95%** (Đã sửa lỗi crash & chuyển sang mở Chrome GUI) | Cần người dùng chạy quét thực tế một lần trên tài khoản Nick 1 để nạp đầy đủ danh sách nhóm vào `nick1_joined_groups.json` (hiện file mới chỉ có dữ liệu thử nghiệm). | Khuyến khích người dùng bấm nút *Quét Tự Động Từ Facebook Nick Chính* hoặc dùng chức năng *Dán Nhanh Link*. |
| **3** | **Tự Động Chạy Ma Trận 24/24 (`auto_cron_enabled`)** | 🟡 **Hoàn thành 75%** | Lập lịch ngầm trong `matrix_manager.py` đã hoàn thành, nhưng chế độ 24/24 đang bị tắt (`false`) do đòi hỏi máy Mac không được rơi vào trạng thái Sleep và cả 3 nick phải cùng đăng nhập sẵn sàng. | Tích hợp lệnh `caffeinate` trên macOS để ngăn máy ngủ khi đến khung giờ đăng; thêm cảnh báo nếu nick trong khung giờ chưa đăng nhập. |
| **4** | **Kho Ảnh Theo Mẫu (Lưu 1 Lần)** | 🟢 **Hoàn thành 90%** | Đã hỗ trợ tạo mẫu mới + tải ảnh phòng cục bộ vào `template_images/`. Tuy nhiên chưa có tính năng *1-Click Tải Cả Ảnh Từ Tyrahome Về Máy* (hiện tại mẫu trên Tyrahome chỉ kéo được chữ, ảnh vẫn phải nạp thủ công vào ô kéo thả). | Phát triển tool cào ảnh tự động từ Tyrahome về lưu vào thư mục mẫu cục bộ. |
| **5** | **Báo Bài Ghi Nhận KPI Tự Động** | 🟢 **Hoàn thành 85%** | Đã có hàm `report_kpi_to_tyrahome` trong `bot_engine.py`. Đôi khi nếu trang Tyrahome có CAPTCHA hoặc yêu cầu đăng nhập lại do hết phiên, tiến trình báo bài có thể bị chậm lại. | Thêm cơ chế tự động giải quyết phiên Tyrahome và retry báo bài KPI ngầm trong trường hợp mạng lag. |
| **6** | **Thống Nhất Mã Nguồn Giữa `app.py` và `server.py`** | 🟡 **Cần dọn dẹp** | File `app.py` cũ vẫn tồn tại trong thư mục gốc. Người dùng nếu gõ nhầm lệnh Streamlit sẽ khởi chạy phiên bản cũ thay vì bản Production. | Thêm thông báo điều hướng trong `app.py` nhắc nhở người dùng chuyển sang sử dụng `server.py` (hoặc `run.sh`). |

---

## 6. HƯỚNG DẪN VẬN HÀNH & KHẮC PHỤC SỰ CỐ TRÊN MACOS

### 1. Khởi động ứng dụng chuẩn nhất:
Mở Terminal tại thư mục dự án và chạy:
```bash
bash run.sh
```
Trình duyệt Safari sẽ tự động mở giao diện tại `http://localhost:8501`.

### 2. Cách xử lý khi Chrome báo lỗi "Đã xảy ra lỗi khi mở hồ sơ":
- Lỗi này xảy ra khi một tiến trình Chrome cũ bị tắt ngang (crash hoặc force quit) làm kẹt file `SingletonLock`.
- **Cách xử lý:** Hệ thống đã tích hợp sẵn hàm `clean_singleton_lock_for_dir(profile_dir)` tự động xóa sạch file lock trước mỗi lần khởi chạy. Nếu cần dọn thủ công toàn bộ:
```bash
rm -f .chrome_*/SingletonLock .chrome_*/SingletonCookie .chrome_*/SingletonSocket
```

### 3. Cách hoán đổi nếu lỡ đăng nhập nhầm giữa Nick Chính và Nick Phụ:
- Truy cập Tab **`👥 Quản Lý 3 Nick FB`**.
- Bấm nút vàng: **`⇄ Hoán Đổi Nick (Sửa Nhầm)`**.
- Chọn 2 nick muốn đổi dữ liệu cho nhau (ví dụ Nick 1 ⇄ Nick 2) và bấm xác nhận. Toàn bộ cookie, lịch sử và phiên đăng nhập sẽ được hoán đổi tức thì mà không cần phải đăng nhập lại từ đầu.

### 4. Kiểm tra trạng thái đăng nhập thực tế của cả 3 nick:
Bấm nút **`🔄 Kiểm Tra Phiên Đăng Nhập Cả 3 Nick`** tại Tab Quản Lý Nick. Hệ thống sẽ đọc trực tiếp SQLite Cookies của từng profile để xác nhận cookie phiên `c_user` và hiển thị UID chính xác.
