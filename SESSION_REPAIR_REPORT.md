# BÁO CÁO KỸ THUẬT: SỬA LỖI QUẢN LÝ SESSION VÀ ĐỊNH DANH TÀI KHOẢN FACEBOOK

**Dự án:** Tyrabisa / Tyra Facebook Performance Assistant  
**Kỹ sư thực hiện:** Senior Python Backend Engineer  
**Ngày thực hiện:** 22/11/2026  
**File báo cáo:** `SESSION_REPAIR_REPORT.md`  

---

## 1. TỔNG QUAN CÔNG VIỆC

Dựa trên các phân tích trong `PROJECT_CONTEXT_REPORT.md` và mã nguồn thực tế, hệ thống đã được kiểm tra, tái cấu trúc và sửa chữa triệt để các lỗi liên quan đến:
1. Tính độc lập của tài khoản và ngăn chặn ô nhiễm/ghi đè chéo session.
2. Hàm xác minh danh tính `_check_session_identity()` (ngừng hành vi xoá cookie khi lệch UID, phân định 4 trạng thái độc lập).
3. Cơ chế ghi/đọc session an toàn (Atomic write, thread-safe lock, chống nạp chéo, khôi phục khi file hỏng, lưu trữ archive khi clear).
4. Cơ chế kiểm soát vòng đời Browser Profile và `SingletonLock` (không xoá cưỡng bức khi tiến trình đang chạy, quản lý Profile Lock độc quyền trong hệ thống).
5. Xử lý an toàn khi phát hiện Checkpoint/CAPTCHA (ngừng tác vụ tức thì, đánh dấu `NEEDS_CHECK`, không retry mù quáng, chấm dứt việc xoay vòng 2FA secret của nick khác).

---

## 2. NHỮNG LỖI ĐÃ XÁC MINH TRONG SOURCE CODE THỰC TẾ

| STT | Vấn đề kỹ thuật | Bằng chứng mã nguồn gốc | Hậu quả thực tế |
|---|---|---|---|
| **1** | `_check_session_identity()` tự động xoá cookie khi UID lệch | `bot_engine.py:344-349`, `bot_engine.py:511-512`, `bot_engine.py:842-844` (`clear_session()` & `clear_cookies(name='c_user/xs')`) | Khi profile bị nạp nhầm cookie hoặc cấu hình UID chậm cập nhật, bot tự xoá sạch cookie phiên còn sống, biến tài khoản thành trạng thái chưa đăng nhập. |
| **2** | Xoá `SingletonLock` cưỡng bức khi tiến trình Chrome đang chạy | `bot_engine.py:90-98` (`clean_singleton_lock` gọi `os.unlink` không kiểm tra PID) và `multi_account_manager.py:330-348` (xoá `SingletonCookie/Socket/lockfile` kể cả khi PID còn sống) | Khi 2 tác vụ cùng mở một profile hoặc người dùng mở Chrome, Playwright xoá lock khiến 2 tiến trình ghi đè SQLite `Cookies` đồng thời $\rightarrow$ hỏng dữ liệu (Database locked / corrupted), mất phiên. |
| **3** | Xoay vòng 2FA Secret của tài khoản khác khi đăng nhập | `bot_engine.py:663-675`, `session_watchdog.py:285-295` (`for a in load_accounts_config(): secrets.append(a.get('two_factor_secret'))`) | Khi Nick 3 bị đòi OTP nhưng cấu hình sai secret, bot tự lấy secret của Nick 1 và Nick 2 thử vào Nick 3 $\rightarrow$ Facebook nhận nhiều OTP sai liên tiếp $\rightarrow$ Khoá tính năng 2FA hoặc ban tài khoản. |
| **4** | Ghi file session không an toàn (Non-atomic write) | `session_manager.py:111-122` (`open(..., 'w')` trực tiếp không lock, không flush, không atomic rename) | Nếu server khởi động lại hoặc tiến trình bị kill giữa chừng, file session bị cắt cụt (0 byte hoặc JSON lỗi), lần sau đọc sinh lỗi `JSONDecodeError` gây mất session. |
| **5** | Thiếu cơ chế phát hiện trùng thông tin đăng nhập và 2FA key | `multi_account_manager.py:784-850` (`check_duplicate_accounts()` chỉ kiểm tra `uid_map`, bỏ qua `fb_account` và `two_factor_secret`) | Không cảnh báo khi hai tài khoản dùng chung số điện thoại hoặc dùng chung 2FA key. |
| **6** | Tiếp tục thử lại (Retry) khi tài khoản đang ở màn hình Checkpoint | `bot_engine.py:859-872` (khi login verification fail, tự động retry sau backoff delay kể cả khi URL là `checkpoint/two_step`) | Gửi request lặp lại vào trang bảo mật Meta khiến tài khoản bị nghi ngờ là bot spam và bị khoá vĩnh viễn. |

---

## 3. NHỮNG LỖI ĐÃ SỬA VÀ GIẢI PHÁP TRIỂN KHAI

### A. Phân định 4 trạng thái xác minh danh tính (`verify_session_identity`)
* **File:** `session_manager.py`, `bot_engine.py`
* **Giải pháp:**
  * Bổ sung `enum SessionIdentityStatus`:
    * `UNVERIFIED`: Phiên chưa có `c_user` để đối chiếu.
    * `MATCHED`: UID phiên khớp 100% với cấu hình tài khoản.
    * `MISMATCHED`: UID phiên KHÔNG khớp với cấu hình $\rightarrow$ **DỪNG TÁC VỤ NGAY**, **KHÔNG xoá cookie**, **KHÔNG xoá session cache**, đánh dấu `status = 'needs_check'`, bảo toàn dữ liệu phục vụ điều tra.
    * `CANNOT_VERIFY`: Chưa có UID cấu hình hoặc không tìm thấy tài khoản $\rightarrow$ không chặn sai.
  * Trong `bot_engine.py`: Loại bỏ hoàn toàn các lệnh `active_ctx.clear_cookies()` và `clear_session()` khi xác minh thất bại.

### B. Lưu và tải Session an toàn (Atomic Write & Archive Backup)
* **File:** `session_manager.py`
* **Giải pháp:**
  * Áp dụng khoá luồng `threading.Lock()` bảo vệ mọi thao tác đọc/ghi file session.
  * Áp dụng kỹ thuật **Atomic Write**: Dữ liệu được ghi ra file tạm (`.tmp.{pid}.{ts}`), gọi `flush()` và `os.fsync()`, sau đó dùng `os.replace()` để tráo đổi tức thời. Ngăn chặn 100% lỗi file session 0 byte khi server crash.
  * Thêm kiểm tra tính độc lập: `load_session(clean_id)` kiểm tra `payload["account_id"]`. Nếu file bị ghi đè nhầm session của nick khác, hàm lập tức từ chối nạp chéo.
  * Xử lý file hỏng (Corrupted JSON): Khi gặp `JSONDecodeError`, hệ thống tự động sao lưu file hỏng thành `.corrupted.{ts}` để phục vụ điều tra thay vì xoá mất dữ liệu.
  * Hàm `clear_session()`: Tự động sao lưu bản snapshot vào thư mục `session_cache/archive/{nick}_session.json.bak_{ts}` trước khi gỡ bỏ pointer đang hoạt động.

### C. Quản lý vòng đời Browser Profile & Xử lý SingletonLock an toàn
* **File:** `multi_account_manager.py`, `bot_engine.py`, `session_watchdog.py`
* **Giải pháp:**
  * Viết hàm `is_profile_locked(profile_dir) -> Tuple[bool, Optional[int], str]`:
    * Đọc symlink `SingletonLock` và trích xuất PID.
    * Gọi `os.kill(pid, 0)` để kiểm tra tiến trình có thực sự đang chạy hay không.
  * Tái cấu trúc `clean_singleton_lock_for_dir(profile_dir)`:
    * **NẾU PID ĐANG HOẠT ĐỘNG:** Tuyệt đối **KHÔNG ĐƯỢC PHÉP XOÁ LOCK**. Trả về cảnh báo và từ chối can thiệp để bảo vệ SQLite database của Chrome.
    * **NẾU PID ĐÃ CHẾT (Stale lock do crash):** Dọn dẹp sạch sẽ các file lock mồ côi (`SingletonLock`, `SingletonCookie`, `SingletonSocket`, `lockfile`, journal 0 byte).
  * Bổ sung cơ chế **In-Process Profile Lock** (`get_profile_async_lock(profile_dir)`): Ngăn chặn 2 coroutine trong cùng tiến trình bot mở chung 1 profile.
  * Trong `bot_engine.py` và `session_watchdog.py`: Trước khi gọi `launch_persistent_context`, hệ thống kiểm tra lock. Nếu đang có tiến trình chiếm giữ, hệ thống ghi log cảnh báo và bỏ qua an toàn thay vì cố mở đè.

### D. Chấm dứt xoay vòng 2FA Secret & Xử lý Checkpoint an toàn
* **File:** `bot_engine.py`, `session_watchdog.py`
* **Giải pháp:**
  * Xoá bỏ toàn bộ logic gom secret của tài khoản khác (`secret_candidates = [two_factor_secret]`).
  * Mỗi tài khoản chỉ sử dụng duy nhất mã bí mật 2FA của chính mình. Nếu không có hoặc nếu OTP bị Facebook báo "Mã không đúng", bot dừng thử lại ngay lập tức, đánh dấu `needs_check` và báo quản trị viên.
  * Khi trang web điều hướng vào các URL bảo mật (`checkpoint`, `challenge`, `suspended`, `locked`, `captcha`), bot nhận diện cờ `is_security_challenge`, dừng khẩn cấp, chụp ảnh debug dump và **không thực hiện retry**.

### E. Mở rộng kiểm tra trùng lặp thông tin định danh
* **File:** `multi_account_manager.py`
* **Giải pháp:**
  * Hàm `check_duplicate_accounts()` được nâng cấp để kiểm tra đồng thời:
    1. Trùng lặp UID (`c_user`) giữa cấu hình và session cache.
    2. Trùng lặp thông tin đăng nhập (`fb_account` / SĐT / Email).
    3. Trùng lặp `two_factor_secret`.
  * Khi phát hiện, hàm trả về danh sách cảnh báo chi tiết có che mờ ký tự nhạy cảm, **tuyệt đối không tự ý thay đổi dữ liệu** của người dùng.

---

## 4. DANH SÁCH CÁC FILE ĐÃ THAY ĐỔI

| Tệp tin | Vị trí thay đổi chính | Nội dung thay đổi |
|---|---|---|
| `session_manager.py` | Dòng 15-40, 80-200, 340-380 | Bổ sung `SessionIdentityStatus`, hàm `verify_session_identity()`, atomic write trong `save_session()`, chống nạp chéo và phục hồi file hỏng trong `load_session()`, lưu trữ archive trong `clear_session()`. |
| `multi_account_manager.py` | Dòng 10-25, 320-410, 825-910 | Thêm `is_profile_locked()`, `get_profile_async_lock()`, an toàn hoá `clean_singleton_lock_for_dir()`, nâng cấp `check_duplicate_accounts()` kiểm tra UID, SĐT, 2FA secret. |
| `bot_engine.py` | Dòng 50-60, 90-100, 310-355, 510-530, 660-685, 760-785, 835-875, 4420-4435 | Thay thế `clean_singleton_lock`, viết lại `_check_session_identity()` không xoá cookie, dừng xử lý khi UID lệch, loại bỏ xoay vòng 2FA secret, ngắt mạch khi gặp Checkpoint. |
| `session_watchdog.py` | Dòng 280-305, 500-515 | Kiểm tra `is_profile_locked()` trước khi khôi phục, loại bỏ xoay vòng 2FA secret của nick khác, dừng ngay khi mã OTP bị từ chối. |
| `test_session_and_identity.py` | Tạo mới | Bộ unit test kiểm thử 9 kịch bản kỹ thuật bắt buộc theo yêu cầu. |

---

## 5. KẾT QUẢ KIỂM THỬ (TESTING)

Đã chạy toàn bộ các bộ test tự động trong project:

### A. Bộ Test 9 Kịch Bản Mới (`test_session_and_identity.py`)
```text
test_scenario_1_two_accounts_different_uids ... ok
test_scenario_2_two_accounts_duplicate_uids ... ok
test_scenario_3_account_isolation_no_cross_read ... ok
test_scenario_4_session_uid_mismatch ... ok
test_scenario_5_session_file_missing ... ok
test_scenario_6_session_file_corrupted ... ok
test_scenario_7_two_tasks_same_browser_profile ... ok
test_scenario_8_browser_abnormal_closure_stale_lock ... ok
test_scenario_9_facebook_checkpoint_demanded_halt ... ok

----------------------------------------------------------------------
Ran 9 tests in 0.111s
OK (9/9 passed - 100%)
```

### B. Các Bộ Test Hồi Quy Toàn Hệ Thống (Regression Tests)
1. `test_session_manager.py`: **30/30 passed (100%)**
2. `test_auth_architecture.py`: **43/43 passed (100%)**
3. `test_vps_fixes.py`: **53/53 passed (100%)**

👉 **TỔNG CỘNG:** **135/135 test checks đều đạt 100% (0 Failed, 0 Errors).**  
Không phá vỡ bất kỳ API hiện tại nào và không ảnh hưởng đến các module nghiệp vụ đăng bài/spin nội dung.

---

## 6. NHỮNG VẤN ĐỀ CHƯA GIẢI QUYẾT & LƯU Ý KỸ THUẬT

1. **2FA Secret của Nick 3 trong cấu hình:**
   * Trong `accounts_config.json`, Nick 3 (`dragon6rin@gmail.com`) đang lưu cùng mã bí mật 2FA với Nick 1. Theo quy tắc bắt buộc, hệ thống **không tự ý sửa dữ liệu credentials** của người dùng. Quản trị viên cần vào giao diện web hoặc file cấu hình để điền đúng mã 2FA riêng của Nick 3.
2. **Arkose Labs CAPTCHA trên VPS:**
   * Đây là cơ chế phòng vệ của Meta khi đăng nhập bằng mật khẩu từ IP Data Center. Khi bot gặp Arkose, Circuit Breaker đã được sửa để dừng ngay lập tức và đánh dấu `NEEDS_CHECK`. Cách vận hành ổn định nhất là sử dụng Cookie xuất từ máy Mac đẩy sang VPS qua `cookie_bridge.py` hoặc sử dụng Proxy dân cư.

---

## 7. HƯỚNG DẪN KIỂM TRA THỦ CÔNG (MANUAL VERIFICATION)

Để kiểm chứng thủ công sau khi sửa code:

1. **Kiểm tra phát hiện trùng định danh:**
   * Chạy lệnh:
     ```bash
     python3 -c "from multi_account_manager import check_duplicate_accounts; import json; print(json.dumps(check_duplicate_accounts(), ensure_ascii=False, indent=2))"
     ```
   * Kết quả sẽ liệt kê danh sách tài khoản nếu có trùng lặp UID, Email hoặc 2FA Secret.

2. **Kiểm tra cơ chế Profile Lock:**
   * Khởi chạy Chrome bằng lệnh:
     ```bash
     python3 -c "from multi_account_manager import launch_native_chrome_for_account; launch_native_chrome_for_account('nick1')"
     ```
   * Trong một terminal khác, chạy kiểm tra lock:
     ```bash
     python3 -c "from multi_account_manager import clean_singleton_lock_for_dir, get_account_profile_path; print(clean_singleton_lock_for_dir(get_account_profile_path('nick1')))"
     ```
   * Kết quả sẽ trả về `(False, <PID>, 'KHÔNG THỂ DỌN LOCK: Tiến trình Chrome PID ... đang hoạt động...')`, chứng minh hệ thống không bao giờ xoá lock khi trình duyệt đang mở.

3. **Chạy toàn bộ test suite:**
   ```bash
   python3 test_session_manager.py && python3 test_auth_architecture.py && python3 test_vps_fixes.py && python3 test_session_and_identity.py
   ```
