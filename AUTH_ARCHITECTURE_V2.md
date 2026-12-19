# Hệ Thống Đăng Nhập Tự Động Facebook — Kiến Trúc V2

Tài liệu mô tả kiến trúc sau khi rà soát & sửa lại toàn bộ luồng auto-login.

---

## 1. Vấn đề gốc: Vì sao auto-login từ VPS trước đây hay fail?

| Nguyên nhân | Giải thích | Cách xử lý trong V2 |
|---|---|---|
| **Arkose MatchKey CAPTCHA** | Facebook chặn login từ IP datacenter (VPS). Không giải được tự động. | Hỗ trợ **proxy dân cưng** (`proxy_config.json`). Nếu không có proxy → chuyển sang dùng cookie cache. |
| **2FA push notification** | Nick 3 bị yêu cầu duyệt trên iPhone thay vì nhập mã. | Tự động bấm "Thử cách khác" → chọn "Ứng dụng xác thực" (TOTP). |
| **Secret 2FA gán nhầm** | Nick 1 & Nick 3 dùng chung định danh (SĐT/email), mật khẩu khác → secret trong config có thể bị gán nhầm. | **Xoay vòng toàn bộ secret** trong hệ thống cho tới khi Facebook chấp nhận. |
| **Đếm trùng Login Guard** | 1 lần login thật bị đếm 2 lần → nhanh chóng chạm trần 8 lần/24h. | `record_login_attempt()` chỉ được gọi **đúng 1 lần**, ngay trước khi gửi form. |
| **Cookie lẫn domain** | `ctx.cookies()` trả về cookie của cả Tyrahome → nạp nhầm vào context. | Lọc theo domain `facebook` khi lưu **và** khi nạp. |
| **Trùng UID không bị chặn** | `check_duplicate_accounts()` là stub trả `False` → 2 nick cùng 1 tài khoản vẫn chạy. | Đã viết lại thật + **dừng chiến dịch** khi phát hiện trùng. |
| **Fingerprint lộ** | Playwright headless dùng UA `HeadlessChrome`, WebGL `SwiftShader`. | Module `anti_detect.py`: UA Chrome thật, locale/timezone khớp, WebGL giả, fingerprint **ổn định theo từng nick**. |
| **Phiên chết không ai phục hồi** | Cookie bị Facebook thu hồi → chỉ phát hiện khi tới lúc đăng bài. | **Session Watchdog** chạy nền, tự phát hiện & đăng nhập lại. |

---

## 2. Kiến trúc V2

```
┌───────────────────────────────────────────────────────────────┐
│  SESSION WATCHDOG (service nền, chạy mỗi 5 phút)             │
│  session_watchdog.py                                          │
│  ├─ Kiểm tra cookie nhanh (mỗi 5 phút)                       │
│  ├─ Probe sâu mở trang FB (mỗi 30 phút)                      │
│  └─ Khi phát hiện phiên chết → recover_session()             │
│       ├─ 1. Nạp cookie từ Session Keeper                      │
│       ├─ 2. Đăng nhập form (email + MK + TOTP xoay vòng)      │
│       └─ 3. Trust this device / Save browser                  │
└───────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌───────────────────────────────────────────────────────────────┐
│  BOT ENGINE (bot_engine.py)                                   │
│  ├─ Mỗi nick = 1 BrowserContext RIÊNG + user_data_dir riêng   │
│  ├─ Anti-detect fingerprint (ổn định theo nick)               │
│  ├─ Proxy riêng theo nick (nếu cấu hình)                      │
│  ├─ Login Guard (8 lần/24h) + Backoff (30/60/120s)           │
│  └─ Circuit Breaker: CAPTCHA / suspended / trùng UID → dừng   │
└───────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌───────────────────────────────────────────────────────────────┐
│  SESSION KEEPER (session_manager.py)                          │
│  ├─ session_cache/<nick>_session.json   (chỉ cookie Facebook) │
│  ├─ session_cache/<nick>_fingerprint.json (fingerprint ổn định)│
│  ├─ session_cache/login_guard.json       (bộ đếm 24h)         │
│  └─ session_cache/watchdog_state.json    (lịch sử phục hồi)   │
└───────────────────────────────────────────────────────────────┘
```

---

## 3. Các file mới

| File | Vai trò |
|---|---|
| `anti_detect.py` | Fingerprint ổn định theo nick + chống phát hiện automation + đọc proxy |
| `session_watchdog.py` | Service nền tự giám sát & phục hồi phiên |
| `proxy_config.json` | Cấu hình proxy (mỗi nick một proxy dân cưng) |
| `tyrabisa-watchdog.service` | systemd unit cho watchdog |
| `test_auth_architecture.py` | Test cho toàn bộ kiến trúc V2 (43 check) |

---

## 4. Cấu hình proxy (quan trọng cho VPS)

File `proxy_config.json`:

```json
{
  "nick1": "http://user:pass@residential-proxy-vn:port",
  "nick2": "http://user:pass@residential-proxy-vn-2:port",
  "nick3": "http://user:pass@residential-proxy-vn-3:port",
  "default": ""
}
```

**Khuyến nghị:**
- Dùng **proxy dân cưng Việt Nam** (residential/ISP), **không** dùng datacenter proxy.
- Mỗi nick nên dùng **1 IP khác nhau** → tránh Facebook nhận ra 3 account đi cùng 1 IP.
- Nếu không có proxy: hệ thống vẫn chạy, nhưng **auto-login sẽ fail khi phiên chết** (Arkose). Cookie cache vẫn giữ được phiên lâu.

Có thể đặt riêng cho từng nick trong `accounts_config.json` (field `proxy` sẽ được ưu tiên cao hơn).

---

## 5. Vận hành trên VPS

```bash
# 1. Copy code mới lên VPS
rsync -avz --exclude='.venv' --exclude='session_cache' \
  ./ root@165.101.46.97:/root/tyrabisa/

# 2. Cài service watchdog
cp tyrabisa-watchdog.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now tyrabisa-watchdog

# 3. Xem log
journalctl -u tyrabisa-watchdog -f
tail -f /root/tyrabisa/logs/watchdog.log

# 4. (tuỳ chọn) Chạy kiểm tra 1 lần ngay
cd /root/tyrabisa && .venv/bin/python3 session_watchdog.py --once
```

---

## 6. API mới

| Endpoint | Mô tả |
|---|---|
| `GET /api/sessions/watchdog` | Trạng thái watchdog + phiên từng nick |
| `POST /api/sessions/watchdog/run` | Kích hoạt phục hồi phiên ngay (`{"account_id": "nick1"}` hoặc bỏ trống = tất cả) |
| `GET /api/proxy/status` | Trạng thái cấu hình proxy từng nick |

UI: trong phần **Session Keeper**, mỗi nick có thêm nút **🔧 Phục Hồi**.

---

## 7. Ma trận – tuỳ chọn cứu lượt

Mặc định **TẮT** (`enable_backup_nick_fallback: false` trong `matrix_config.json`).

Khi nick A hỏng, nick B sẽ đăng thay vào quận của nick A → KPI ghi sai người đăng + Facebook dễ phát hiện pattern bất thường (1 account đăng vào nhiều quận/nhóm).

Bật khi thực sự cần kịp KPI:

```json
{ "enable_backup_nick_fallback": true }
```

---

## 8. Quy trình xử lý khi nick bị `NEEDS_CHECK`

1. Xem `journalctl -u tyrabisa-watchdog -n 50` để biết nguyên nhân.
2. Nếu là **CAPTCHA/Arkose** → thêm proxy dân cưng cho nick đó rồi `POST /api/sessions/watchdog/run`.
3. Nếu là **2FA thất bại** → cần lấy lại 2FA Secret Key đúng cho nick đó:
   - Facebook → Settings → Password & security → Two-factor authentication → Authentication app → Secret Key.
   - Cập nhật trong `accounts_config.json` → field `two_factor_secret`.
4. Nếu là **Login Guard chạm trần** → `POST /api/sessions/reset-guard` sau khi đã đăng nhập tay thành công.
5. Nếu là **suspended/locked** → cần xử lý trực tiếp trên tài khoản Facebook.

---

## 9. Nguyên tắc vận hành

1. **Fingerprint phải ổn định** — đổi UA/ngôn ngữ mỗi lần chạy là dấu hiệu bất thường. Đã lưu theo nick trong `session_cache/<nick>_fingerprint.json`.
2. **Mỗi nick một profile riêng** — không bao giờ copy/swap profile giữa các nick.
3. **Không spam login** — giữ Login Guard 8 lần/24h và Backoff.
4. **Cookie chỉ lưu domain Facebook** — tránh nhiễm giữa các dịch vụ.
5. **1 lần gửi form = 1 lần đếm guard.**

---

## 10. Thực tế đã kiểm chứng trên VPS (21/11/2026)

### Kết quả kiểm tra

| Hạng mục | Kết quả |
|---|---|
| Compile toàn bộ | ✅ OK |
| `test_session_manager.py` | ✅ 30/30 |
| `test_vps_fixes.py` | ✅ 53/53 |
| `test_auth_architecture.py` (mới) | ✅ 43/43 |
| `tyrabisa.service` | ✅ active |
| `tyrabisa-watchdog.service` | ✅ active |
| API `/api/sessions/watchdog` | ✅ 200 OK |
| API `/api/proxy/status` | ✅ 200 OK |

### Phát hiện gốc rễ: Arkose MatchKey CAPTCHA

Khi chạy `session_watchdog.py --once` trên VPS, cả 3 nick đều fail. Phân tích `logs/debug/fail_nick3_*.html`:

```
arkose: 12     MatchKey: 1     captcha: 43     checkpoint: 7     security check: 3
```

→ Facebook chặn **mọi** request login từ IP datacenter `165.101.46.97` bằng **Arkose MatchKey CAPTCHA**.
→ Đây **KHÔNG PHẢI** lỗi code. Đây là cơ chế bảo vệ của Meta, không thể bypass bằng JS/selector.

### IP nhà cũng đang bị đánh dấu

Thử đăng nhập từ máy Mac (IP `115.79.228.249` — Viettel, residential):
- Facebook hiển thị màn hình **"Đoàn Ngọc Thanh | Tiếp tục | Dùng trang cá nhân khác"** (đã nhận diện user, nhưng yêu cầu xác nhận).
- Click "Tiếp tục" (CAA button) → không sinh request nào, vẫn kẹt ở `/login`.
- HTML chứa `arkose: 12` → **CAA pre-emptive defense đang chặn IP nhà**.

→ IP nhà đã bị đánh dấu do đã chạy auto-login quá nhiều lần trong vài ngày qua.

### Kết luận & giải pháp

Tự động 100% **vẫn khả thi**, nhưng cần 1 trong 2 điều kiện:

**A. Proxy dân cưng (khuyến nghị — giải pháp đúng)**

Facebook chỉ chặn IP datacenter. Proxy dân cưng Việt Nam giải quyết tận gốc:

```json
// proxy_config.json
{
  "nick1": "http://user:pass@proxy-residential-vn-1:port",
  "nick2": "http://user:pass@proxy-residential-vn-2:port",
  "nick3": "http://user:pass@proxy-residential-vn-3:port",
  "default": ""
}
```

Sau khi cấu hình proxy:
```bash
curl -X POST http://127.0.0.1:8501/api/sessions/watchdog/run \
  -H 'Content-Type: application/json' -d '{"account_id":"nick1"}'
```

Mỗi nick nên dùng **1 IP khác nhau** → Facebook không thấy 3 account cùng 1 IP.

**B. Cookie Bridge (đồng bộ cookie từ máy Mac)**

Script `cookie_bridge.py` đã sẵn sàng:
- Đăng nhập từ máy Mac (IP nhà) → xuất cookie → đẩy lên VPS.
- Chạy định kỳ 12h/ngày bằng `sync_cookies_to_vps.sh` (launchd/cron trên Mac).
- Cookie sống ~30 ngày, nên chỉ cần sync mỗi 1–2 tuần.

```bash
# Trên máy Mac
export TYRA_SSH_KEY=~/.ssh/id_ed25519
./sync_cookies_to_vps.sh
```

⚠️ Hiện tại IP nhà cũng đang bị đánh dấu → cần chờ Facebook "quên" (24–72 giờ)
hoặc dùng proxy dân cưng cho bước export này.

### Việc cần làm ngay

| # | Việc | Kết quả |
|---|---|---|
| 1 | Mua 3 proxy dân cưng VN (giá rẻ, 3–5 USD/tháng) | Mở khoá auto-login 100% |
| 2 | Điền `proxy_config.json` | Watchdog tự phục hồi phiên |
| 3 | Sửa `two_factor_secret` cho nick1 | Nick1 hiện dùng nhầm secret của nick3 (`TDCZ47CSKXSQT2HY`) |
| 4 | Bật TOTP (không dùng push notification) cho nick3 | Nick3 đang bị yêu cầu duyệt trên iPhone |
| 5 | Cài `sync_cookies_to_vps.sh` trên Mac (12h/lần) | Dự phòng khi không có proxy |

### Về 2FA secret

Hiện tại:
- `nick1` → `TDCZ47CSKXSQT2HY` (thực tế là secret của nick3 → **bị từ chối**)
- `nick2` → `KRH5NIYA4BOY5GVF` (✅ đã xác nhận hoạt động)
- `nick3` → `TDCZ47CSKXSQT2HY` (đúng, nhưng nick3 bị yêu cầu duyệt push)

Cần lấy secret đúng cho nick1: Facebook → Settings → Password & security → Two-factor
authentication → Authentication app → **Secret Key** (bắt đầu bằng `TDCZ` hoặc `KRH5`...).

Code đã hỗ trợ **xoay vòng toàn bộ secret** nên khi có secret đúng là tự động tìm được.

