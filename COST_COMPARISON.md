# 💰 SO SÁNH CHI PHÍ — Cách nào rẻ nhất?

Tóm tắt: **Cookie Bridge (0 đồng)** là rẻ nhất. Nhưng cần 1 lần thao tác tay mỗi 1-3 tháng.

---

## 📊 Bảng so sánh

| # | Phương án | Chi phí | Tự động 100%? | Độ phức tạp | Khuyến nghị |
|---|-----------|---------|---------------|-------------|-------------|
| **1** | **Cookie Bridge** (Mac → VPS) | **0 đồng** | 85–95% | ⭐⭐ Thấp | ✅ **Tốt nhất** |
| 2 | Cookie Bridge + 1 proxy dân cưng (chỉ cho export) | ~30–90k/tháng | 95–99% | ⭐⭐ Thấp | ⭐ Rất tốt |
| 3 | Proxy dân cưng cho VPS (3 IP tĩnh) | ~150–450k/tháng | 100% | ⭐⭐⭐ TB | ⚠️ Nếu cần tuyệt đối |
| 4 | Proxy xoay theo GB (pay-as-you-go) | ~2$/GB | 98% | ⭐⭐⭐ TB | ⚠️ Dễ hết quota |
| 5 | VPS datacenter IP trực tiếp | 0 đồng (đã trả) | ❌ 0% | — | ❌ **Loại bỏ** |

---

## 🥇 Phương án 1: Cookie Bridge — 0 đồng (ĐÃ CÀI XONG)

### Nguyên lý
Facebook cookie phiên (`c_user`, `xs`, `datr`, `sb`) sống **30–60 ngày**. Chỉ cần đăng nhập **1 lần** từ IP sạch (IP nhà), xuất cookie, đẩy sang VPS. VPS chạy bot 24/24 bằng cookie đó — **không bao giờ chạm vào form login**, nên **không bao giờ gặp Arkose**.

### Cách hoạt động
```
┌─────────────┐   export cookie    ┌──────────────┐   rsync    ┌─────────────┐
│   Mac của    │  ────────────────>  │ session_cache │ ─────────> │     VPS      │
│   bạn (IP    │   (1 lần / tháng)  │  trên Mac     │   tự động  │  165.101...  │
│    nhà)      │                    └──────────────┘             │  chạy 24/24  │
└─────────────┘                                                   └─────────────┘
```

### Đã cài sẵn cho bạn
| File | Vai trò |
|------|---------|
| `cookie_bridge.py` | Export cookie từ profile Chrome Mac, có auto-retry qua proxy pool |
| `sync_cookies_to_vps.sh` | Đẩy `session_cache/` lên VPS bằng rsync |
| `install_cookie_bridge.sh` | Cài launchd agent tự chạy mỗi 12h (đã chạy) |
| `com.tyrabisa.cookiebridge.plist` | Cấu hình launchd agent |
| `ip_rotator.py` | Tự phát hiện IP bị chặn + xoay IP (Wi-Fi toggle) |
| `rotate_home_ip.sh` | Reconnect PPPoE trên router (ISP VN cấp IP mới) |

### Lịch trình bảo trì
| Việc | Tần suất | Thời gian |
|------|-----------|-----------|
| Launchd tự export | Mỗi 12 giờ (tự động) | 0 phút |
| Reset router (đổi IP) | Khi bị chặn | 2 phút |
| Export + push lại VPS | Khi bị chặn | 5 phút |

**Tổng thời gian thao tác tay: ~5 phút / 1–3 tháng. Chi phí: 0 đồng.**

---

## 🥈 Phương án 2: Cookie Bridge + 1 proxy dân cưng (~30–90k/tháng)

Mua **1 proxy dân cưng Việt Nam** (Viettel/VNPT/FPT), dùng **chỉ cho bước export**. Không cần 3 cái vì 1 IP dân cưng xoay được dùng cho cả 3 nick.

Cấu hình:
```json
// proxy_config.json
{
  "bridge_pool": [
    "http://user:pass@123.45.67.89:1234"
  ]
}
```

Khi IP nhà bị chặn → `cookie_bridge.py export` tự thử qua pool proxy.

---

## 🥉 Phương án 3: 3 proxy dân cựng tĩnh cho VPS (100% tự động)

Chỉ dùng khi bạn **không muốn** phụ thuộc Mac (ví dụ: muốn bot tự phục hồi 100% không cần bạn).

```json
// proxy_config.json
{
  "nick1": "http://u:p@ip1.vn:port",
  "nick2": "http://u:p@ip2.vn:port",
  "nick3": "http://u:p@ip3.vn:port"
}
```

Ưu điểm: VPS tự login lại được bất cứ lúc nào.
Nhược điểm: Facebook vẫn có thể đánh dấu proxy sau vài tuần → phải đổi IP.

---

## ❌ Phương án 5: VPS datacenter IP trực tiếp (KHÔNG BAO GIỜ dùng)

Đã chứng minh bằng test thực tế:
```
www.facebook.com/login/identify/  → arkose x12
m.facebook.com/login.php           → arkose x12
mbasic.facebook.com/login.php      → arkose x12
profile Chrome sạch (mới tạo)      → arkose x12
```
→ Meta gắn Arkose MatchKey vào **mọi** endpoint login khi IP thuộc datacenter (ASN AZVPS).
→ Không thể bypass headless. **Loại bỏ hoàn toàn.**

---

## 🔍 Kết luận chẩn đoán hiện tại

Từ test vừa rồi trên IP nhà `115.79.228.249`:

| Nick | Trạng thái | Nguyên nhân |
|------|-----------|-------------|
| nick1 | ❌ Arkose MatchKey | IP đã bị đánh dấu sau nhiều lần thử |
| nick2 | ⚠️ CAA "Tiếp tục" bị phớt lờ | Cùng lý do (IP bị đánh dấu) |
| nick3 | ❌ Arkose MatchKey | Như nick1 |

**Kết luận: IP nhà hiện tại đã "chín" (bị đánh dấu).** Cần đổi IP mới.

### Cách đổi IP 0 đồng (theo thứ tự ưu tiên)

**a) Dùng 4G điện thoại (nhanh nhất):**
1. Bật Hotspot trên điện thoại
2. Nối Mac vào hotspot
3. Chạy: `python3 cookie_bridge.py test` → phải báo OK
4. Chạy: `./sync_cookies_to_vps.sh`

**b) Reset router (ISP VN cấp IP mới):**
1. Vào `192.168.1.1` từ điện thoại
2. Internet/WAN → PPPoE → Reconnect
3. Chờ 60–90s
4. Chạy lại `python3 cookie_bridge.py test`

**c) Tự động hóa:**
```bash
sudo python3 ip_rotator.py --max-attempts 5
```
(toggle Wi-Fi để router cấp IP mới)

### Sau khi có IP sạch
```bash
# 1. Kiểm tra
python3 cookie_bridge.py test

# 2. Export + đẩy lên VPS
./sync_cookies_to_vps.sh

# 3. Xác nhận trên VPS
ssh root@165.101.46.97 "cd /root/tyrabisa && python3 cookie_bridge.py status"
```

---

## 💡 Mẹo tiết kiệm thêm

1. **Không cần proxy gì cả nếu bạn có thể dùng 4G** — 4G Việt Nam là IP dân cưng "sạch", không bị đánh dấu bởi vì bạn không login tự động nhiều lần trên nó.
2. **Đừng chạy export tự động liên tục.** Launchd chạy 12h/lần — nếu IP đã chín thì export fail vô hại (không tạo thêm flag).
3. **Nếu mua proxy**, chọn loại **"Residential Static"** (IP tĩnh, 1 IP = 1 địa chỉ nhà thật) thay vì "Rotating". Rotating bị Facebook đánh dấu nhanh hơn vì 1 IP dùng cho nhiều tài khoản.
4. **Ưu tiên nhà mạng VN** (Viettel/VNPT) vì profile fingerprint đang set `vi-VN` + `Asia/Ho_Chi_Minh` — khớp hơn proxy nước ngoài.

---

## 📋 Tóm tắt hành động

```bash
# Bước 1: đổi IP (4G hoặc reset router)
# Bước 2: kiểm tra
python3 cookie_bridge.py test

# Bước 3: export + push
./sync_cookies_to_vps.sh

# Bước 4: xem trạng thái trên VPS
ssh root@165.101.46.97 "cd /root/tyrabisa && python3 cookie_bridge.py status"
```

**Chi phí: 0 đồng. Thời gian: 5 phút mỗi 1–3 tháng.**
