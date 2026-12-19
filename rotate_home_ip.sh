#!/bin/bash
# Đổi IP nhà bằng cách reconnect PPPoE trên router (ISP Việt Nam cấp IP mới).
# Cần: quyền admin + truy cập được router.

set -uo pipefail

GATEWAY="${1:-192.168.1.1}"

echo "=============================================="
echo "🔄 ĐỔI IP NHÀ (reconnect PPPoE)"
echo "=============================================="
echo "Gateway: $GATEWAY"
echo ""

# 1. Thử ping để xác nhận router
if ! ping -c 1 -W 1000 "$GATEWAY" >/dev/null 2>&1; then
    echo "❌ Không ping được router $GATEWAY"
    echo "   → Kiểm tra địa chỉ gateway đúng chưa: route -n get default | grep gateway"
    exit 1
fi
echo "✅ Router phản hồi."

# 2. Gửi lệnh reconnect tới router (nhiều hãng router dùng CGI khác nhau)
# Thử các endpoint phổ biến
echo "🔌 Đang thử gửi lệnh reconnect..."

# D-Link / TP-Link: /cgi-bin/system.cmd?command=reboot  |  /userRpm/BakNRestoreRpmReboot
# ASUS: /Main_Login.asp | /Tools_Home.asp
# Viettel GPON router: cổng 8080 /boaform
# Tp-link: /userRpm/... hoặc http://192.168.1.1/userRpm/SysRebootRpm
# Netgear: /cgi-bin/... 

try_reconnect() {
    local url="$1"
    local desc="$2"
    echo "   → Thử $desc ($url)"
    curl -s -m 8 -X POST "$url" -d "logout=1" -o /dev/null -w "  HTTP %{http_code}\n" 2>/dev/null
    curl -s -m 8 "$url" -o /dev/null -w "  HTTP %{http_code}\n" 2>/dev/null
}

try_reconnect "http://$GATEWAY:8080/boaform/dologin" "Viettel GPON"
try_reconnect "http://$GATEWAY/userRpm/SysRebootRpm.htm" "TP-Link"
try_reconnect "http://$GATEWAY/cgi-bin/system.cmd?command=reboot" "D-Link"

echo ""
echo "✅ Đã gửi yêu cầu (nếu router hỗ trợ)."
echo ""
echo "📋 BÂY GIỜ HÃY LÀM THỦ CÔNG TRÊN ĐIỆN THOẠI:"
echo ""
echo "   1. Mở app cài đặt router (192.168.1.1) trên điện thoại"
echo "   2. Đăng nhập → tìm 'Internet' / 'WAN' / 'PPPoE'"
echo "   3. Bấm 'Reconnect' / 'Disconnect' rồi 'Connect'"
echo "   4. Chờ 60-90 giây cho IP mới được cấp"
echo ""
echo "   HOẶC đơn giản hơn: dùng 4G điện thoại (bật hotspot) rồi kết nối Mac vào."
echo ""

# 3. Đợi rồi kiểm tra IP đã đổi chưa
OLD_IP="${OLD_IP:-}"
if [ -z "$OLD_IP" ]; then
    OLD_IP="$(curl -s --max-time 10 https://api.ipify.org)"
fi
echo "⏳ Đang chờ IP đổi (IP cũ: ${OLD_IP:-?})..."

for i in $(seq 1 30); do
    sleep 5
    NEW_IP="$(curl -s --max-time 8 https://api.ipify.org 2>/dev/null)"
    if [ -n "$NEW_IP" ] && [ "$NEW_IP" != "$OLD_IP" ]; then
        echo ""
        echo "🎉 IP ĐÃ ĐỔI: $OLD_IP → $NEW_IP"
        exit 0
    fi
    [ $((i % 6)) -eq 0 ] && echo "   ...đang chờ ($((i*5))s)"
done

echo ""
echo "⚠️  IP chưa đổi. Bạn cần reconnect PPPoE thủ công trên router,"
echo "    hoặc dùng 4G hotspot."
