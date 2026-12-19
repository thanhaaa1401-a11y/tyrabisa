# 🏢 Trợ Lý Tự Động Đăng Bài & Hẹn Giờ BĐS (Tyra Performance + Facebook Auto)

Hệ thống tự động hóa hoàn chỉnh quy trình đăng bài Bất động sản dành cho Sales:
1. **Tiếp nhận bài viết & hình ảnh** từ bạn qua giao diện web trực quan.
2. **Tự động tạo mẫu trên Tyrahome (`tyrahome.win`)** và kích hoạt cơ chế **Spin bằng AI / Spin nhanh** để tạo ra các biến thể nội dung chống trùng lặp.
3. **Hẹn giờ thông minh** theo các khung giờ vàng trong ngày (ví dụ: 08:30, 11:45, 19:30) hoặc chọn **Đăng ngay bây giờ**.
4. **Tự động đăng vào từng nhóm Facebook:**
   - Mở nhóm Facebook từ nút *Sao chép & mở nhóm*.
   - Tự dán nội dung đã spin từ clipboard (`Cmd + V`).
   - Tự động đính kèm toàn bộ hình ảnh căn nhà/đất nền.
   - Bấm nút **Đăng (Post)**.
5. **Tự động Báo bài tính KPI:**
   - Lấy liên kết bài viết vừa đăng trên Facebook.
   - Dán ngược lại vào trang Tyrahome để tích lũy chỉ tiêu KPI (mục tiêu 30 nhóm/ngày).
6. **Bảo vệ tài khoản Facebook (Anti-Checkpoint):**
   - Tự động nghỉ ngẫu nhiên (60 – 90 giây) giữa mỗi nhóm.

---

## 🚀 Hướng Dẫn Sử Dụng Nhanh (1 Click)

### Bước 1: Khởi động hệ thống
Mở ứng dụng **Terminal** trên máy Mac, di chuyển vào thư mục dự án và chạy:

```bash
cd /Users/doanngocthanh/tyrabisa
./run.sh
```

*Lệnh trên sẽ tự động:*
- Mở Google Chrome ở cổng gỡ lỗi `9222` (giữ nguyên toàn bộ tài khoản Facebook và Tyrahome bạn đang đăng nhập).
- Khởi động giao diện web của Tool tại địa chỉ: `http://localhost:8501`.

---

### Bước 2: Thiết lập bài đăng trên Giao diện Web
1. Nhập **Tên mẫu** (tùy chọn) và **Nội dung bài viết chính (STT gốc)**.
2. Kéo thả tối đa **10 hình ảnh** cần đăng vào ô tải ảnh.
3. Chọn phương thức Spin:
   - `✨ Spin bằng AI`: Chuẩn ngữ pháp, văn phong tự nhiên.
   - `🪄 Spin nhanh`: Tốc độ sinh biến thể nhanh.
4. Chọn số lượng nhóm muốn đăng (khuyên dùng: 10 - 15 nhóm mỗi đợt).
5. Chọn thời gian:
   - `⚡️ Đăng ngay bây giờ`: Bấm bắt đầu là tool chạy ngay.
   - `⏰ Hẹn giờ tự động`: Chọn khung giờ (vd: `11:45`), tool sẽ tự đếm ngược và kích hoạt khi đến giờ.
6. Bấm nút **🚀 BẮT ĐẦU CHIẾN DỊCH**.

---

### Bước 3: Theo dõi tiến độ
- Mở tab **"📊 Nhật Ký Hoạt Động"** trên giao diện web để theo dõi tiến trình chạy thời gian thực:
  - Thông báo tạo mẫu thành công.
  - Tên từng nhóm đang được đăng bài.
  - Trạng thái đính kèm ảnh và thời gian đếm ngược an toàn.
  - Cập nhật ghi nhận KPI trên Tyrahome.

---

## 📁 Cấu Trúc Dự Án

* `app.py`: Giao diện ứng dụng chính (Streamlit).
* `bot_engine.py`: Động cơ Playwright tự động hóa Chrome, Tyrahome và Facebook.
* `scheduler.py`: Trình quản lý hẹn giờ chạy nền (APScheduler).
* `start_chrome.sh`: Script mở Google Chrome với cờ kết nối CDP 9222.
* `run.sh`: Script 1-click khởi động toàn bộ hệ thống.
* `uploads/`: Thư mục chứa hình ảnh tạm được tải lên.
