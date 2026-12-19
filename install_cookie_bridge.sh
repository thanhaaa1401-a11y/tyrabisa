#!/bin/bash
# Cài Cookie Bridge tự động trên máy Mac.
# Chạy 1 lần, sau đó hệ thống tự export cookie từ IP nhà mỗi 12 giờ và đẩy sang VPS.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PLIST="com.tyrabisa.cookiebridge"
TARGET="$HOME/Library/LaunchAgents/${PLIST}.plist"

echo "=============================================="
echo "🍪 CÀI ĐẶT COOKIE BRIDGE (tự động 12h/lần)"
echo "=============================================="

# 1. Kiểm tra SSH key
SSH_KEY="$HOME/.ssh/id_ed25519"
if [ ! -f "$SSH_KEY" ]; then
    echo "❌ Không tìm thấy SSH key tại $SSH_KEY"
    echo "   Cần key để đẩy cookie lên VPS. Nếu dùng mật khẩu, sửa script push_to_vps trong cookie_bridge.py."
    exit 1
fi
chmod 600 "$SSH_KEY" 2>/dev/null || true
echo "✅ SSH key: $SSH_KEY"

# 2. Kiểm tra kết nối VPS
echo "🔌 Kiểm tra kết nối VPS..."
if ! ssh -i "$SSH_KEY" -o StrictHostKeyChecking=no -o ConnectTimeout=15 \
     root@165.101.46.97 'echo OK' 2>/dev/null | grep -q OK; then
    echo "❌ Không kết nối được VPS bằng key này."
    echo "   Thử: ssh -i $SSH_KEY root@165.101.46.97"
    exit 1
fi
echo "✅ Kết nối VPS thành công"

# 3. Copy plist vào LaunchAgents
mkdir -p "$HOME/Library/LaunchAgents"
mkdir -p "$DIR/logs"
cp "$DIR/com.tyrabisa.cookiebridge.plist" "$TARGET"
echo "✅ Đã copy plist -> $TARGET"

# 4. Nạp và enable
echo "🔄 Nạp launchd agent..."
launchctl unload "$TARGET" 2>/dev/null || true
launchctl load "$TARGET"
launchctl enable "gui/$(id -u)/${PLIST}" 2>/dev/null || true

if launchctl list | grep -q "${PLIST}"; then
    echo "✅ Launch agent đã chạy (tự động mỗi 12 giờ)"
else
    echo "⚠️  Không thấy agent trong launchctl list - kiểm tra thủ công."
fi

# 5. Test thử 1 lần (chỉ export, KHÔNG push - tránh spam lúc IP đang bị đánh dấu)
echo ""
echo "🧪 Test export 1 lần (chưa push lên VPS)..."
if "$DIR/.venv/bin/python3" "$DIR/cookie_bridge.py" export 2>&1 | tail -8; then
    echo ""
    echo "✅ Export xong. Xem trạng thái:"
    "$DIR/.venv/bin/python3" "$DIR/cookie_bridge.py" status
fi

cat <<'EOF'

==============================================
📋 ĐÃ CÀI XONG
==============================================
• Tự động export cookie mỗi 12 giờ từ IP nhà.
• Log: logs/cookie_bridge.log

CÁCH KIỂM TRA:
  launchctl list | grep cookiebridge
  tail -f logs/cookie_bridge.log

CÁCH ĐẨY LÊN VPS NGAY:
  ./sync_cookies_to_vps.sh

CÁCH DỪNG:
  launchctl unload ~/Library/LaunchAgents/com.tyrabisa.cookiebridge.plist
==============================================
EOF

