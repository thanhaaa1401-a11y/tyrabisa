# 🍪 CÁCH 1 — COOKIE BRIDGE (0 đồng)

## Ý tưởng cốt lõi

Facebook **chặn bot đăng nhập tự động** (Arkose CAPTCHA) — nhưng **không chặn người thật**.

Nên: **Bạn đăng nhập 1 lần bằng tay trên Mac → bot lấy cookie đó → chạy 24/24 trên VPS.**

Cookie Facebook sống **30–60 ngày** → bạn chỉ cần làm **1 lần mỗi 1–3 tháng**.

```
┌──────────────────────┐   đọc cookie    ┌───────────────┐  rsync   ┌──────────────┐
│  Mac của bạn         │  (tự động,     │ session_cache │ ───────> │     VPS      │
│  Chrome thật         │   không cần    │  trên Mac     │          │  165.101...  │
│  (IP nhà - 4G/WiFi)  │    bạn làm gì) │               │          │  bot chạy 24/24│
└──────────────────────┘                └───────────────┘          └──────────────┘
      ▲
      │  BẠN ĐĂNG NHẬP TAY (1 lần / 1-3 tháng)
      │  Mỗi lần ~2 phút
```

---

## 🚀 Cách chạy (1 lệnh duy nhất)

Mở Terminal tại thư mục dự án:

```bash
cd /Users/doanngocthanh/tyrabisa
./login_now.sh
```

**Hoặc** nếu chạy từ xa qua SSH:
```bash
cd /Users/doanngocthanh/tyrabisa && .venv/bin/python3 manual_login.py
```

---

## 📋 Script sẽ làm gì

```
Bước 1:  Mở Chrome thật cho Nick 1 → bạn đăng nhập → script tự lấy cookie
Bước 2:  Mở Chrome thật cho Nick 2 → bạn đăng nhập → script tự lấy cookie
Bước 3:  Mở Chrome thật cho Nick 3 → bạn đăng nhập → script tự lấy cookie
Bước 4:  Tự động rsync cookie lên VPS
Bước 5:  Xong — bot trên VPS dùng cookie đó, không bao giờ gặp CAPTCHA nữa
```

Mỗi nick có **thời hạn 5 phút** để bạn đăng nhập.

---

## 🔐 Mã 2FA 6 số lấy ở đâu?

### Cách nhanh nhất: Google Authenticator (iPhone của bạn)

Mở app → tìm dòng tài khoản → mã 6 số hiện sẵn → nhập vào ô trên Chrome.

### Hoặc xem trực tiếp từ terminal

```bash
cd /Users/doanngocthanh/tyrabisa
.venv/bin/python3 -c "
import sys; sys.path.insert(0,'.')
from multi_account_manager import get_totp_code, get_account_credentials
for n in ['nick1','nick2','nick3']:
    s = (get_account_credentials(n).get('two_factor_secret') or '').strip()
    print(n, get_totp_code(s))
"
```

Mã hết hạn sau **30 giây** → nếu hết hạn chạy lại lệnh trên.

### Nếu không có trong app

Bấm **"Thử cách khác"** → Facebook gửi mã qua SMS hoặc email.

---

## ⚠️ Nếu gặp CAPTCHA

IP nhà của bạn (`115.79.228.249`) **đang bị Facebook đánh dấu** (do đã thử login tự động nhiều lần).

Cách xử lý, theo thứ tự ưu tiên:

**a) Dùng 4G điện thoại (nhanh nhất)**
1. Bật Hotspot trên iPhone
2. Nối Mac vào hotspot
3. Chạy lại `./login_now.sh`

**b) Reset router**
1. Vào `192.168.1.1` từ điện thoại (browser)
2. Internet/WAN → PPPoE → **Reconnect**
3. Chờ 60–90 giây
4. Chạy lại `./login_now.sh`

**c) Kiểm tra IP trước khi đăng nhập**
```bash
.venv/bin/python3 cookie_bridge.py test
```
Nếu báo `✅ IP HIỆN TẠI: OK` → nhiều khả năng OK.

---

## 🔍 Kiểm tra kết quả

**Trên Mac:**
```bash
.venv/bin/python3 cookie_bridge.py status
```
Kỳ vọng:
```
  🟢 NICK1    cookie= 47 UID=1000xxxxxxxx  lưu: 2 phút trước
  🟢 NICK2    cookie= 45 UID=1000yyyyyyyy  lưu: 1 phút trước
  🟢 NICK3    cookie= 46 UID=1000zzzzzzzz  lưu: 30 giây trước
```

**Trên web UI:** http://165.101.46.97:8501 → tab **"👥 Quản Lý Nick FB"**
→ Panel **"🔐 Trạng Thái Phiên Đăng Nhập"** và **"🌉 Cookie Bridge"**

**Trên VPS:**
```bash
ssh root@165.101.46.97 "cd /root/tyrabisa && python3 cookie_bridge.py status"
```

---

## ⚙️ Tự động hoá hoàn toàn (không cần can thiệp)

Launchd agent đã được cài, tự chạy **mỗi 12 giờ**:

```bash
launchctl list | grep cookiebridge          # kiểm tra đang chạy
tail -f logs/cookie_bridge.log              # xem log
```

Nhưng lưu ý: nếu IP đã bị đánh dấu, launchd sẽ fail → cần bạn đổi IP rồi chạy tay 1 lần.

---

## 💡 Vì sao cách này rẻ nhất?

| | Cách 1 (Cookie Bridge) | Mua proxy dân cựng |
|---|---|---|
| Chi phí | **0 đồng** | 30–450k/tháng |
| Thao tác tay | 2 phút / 1–3 tháng | 0 |
| Rủi ro | IP bị đánh dấu → cần đổi IP | Proxy cũng bị đánh dấu sau vài tuần |

Bạn đã trả tiền VPS rồi → IP nhà là tài nguyên miễn phí. Chỉ cần bảo vệ nó bằng cách **đừng chạy auto-login headless trên IP nhà** (đó chính là thứ đã làm IP bị đánh dấu).

---

## 🧹 Tắt auto-login headless trên Mac (để giữ IP sạch)

Launchd agent hiện tại chạy `cookie_bridge.py export` (auto-login) mỗi 12h → **đây là thứ làm IP nhà bị đánh dấu**.

Nên chuyển sang: launchd chỉ **đẩy cookie có sẵn** lên VPS, không login lại.

```bash
# Tạm dừng agent tự login
launchctl unload ~/Library/LaunchAgents/com.tyrabisa.cookiebridge.plist
```

Sau khi bạn đăng nhập tay xong (cookie còn sống 30–60 ngày), agent này cũng không cần chạy thường xuyên.
