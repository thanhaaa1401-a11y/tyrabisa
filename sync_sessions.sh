#!/bin/bash
# =====================================================================
#  Đồng bộ phiên đăng nhập từ máy LOCAL sang VPS
#
#  Dùng sau khi đăng nhập tay 1 lần cho mỗi nick trên máy local
#  (giải pháp cho Arkose CAPTCHA mà Facebook chặn login tự động từ VPS)
#
#  Cách dùng:
#     ./sync_sessions.sh              # xuất + upload tất cả nick
#     ./sync_sessions.sh nick1 nick3  # chỉ những nick cụ thể
#
#  ⚠️  KHÔNG hardcode mật khẩu trong file này.
#     Cấu hình SSH key (khuyến nghị):
#         ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519
#         ssh-copy-id root@165.101.46.97
#     Hoặc nếu buộc phải dùng password, đặt vào biến môi trường:
#         export TYRA_VPS_PASS='...'
# =====================================================================
set -e

VPS="${TYRA_VPS_HOST:-root@165.101.46.97}"
REMOTE_DIR="${TYRA_VPS_DIR:-/root/tyrabisa}/session_cache"
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'

cd "$LOCAL_DIR"

# ---- Hàm chạy lệnh SSH/SCP: ưu tiên SSH key, fallback sang password từ env ----
ssh_run() {
    if [ -n "${TYRA_SSH_KEY:-}" ] && [ -f "${TYRA_SSH_KEY}" ]; then
        ssh -i "${TYRA_SSH_KEY}" -o StrictHostKeyChecking=no \
            -o UserKnownHostsFile=/dev/null "$@"
    elif [ -n "${TYRA_VPS_PASS:-}" ]; then
        sshpass -p "${TYRA_VPS_PASS}" ssh -o StrictHostKeyChecking=no \
            -o UserKnownHostsFile=/dev/null "$@"
    else
        ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null "$@"
    fi
}

scp_run() {
    if [ -n "${TYRA_SSH_KEY:-}" ] && [ -f "${TYRA_SSH_KEY}" ]; then
        scp -i "${TYRA_SSH_KEY}" -o StrictHostKeyChecking=no \
            -o UserKnownHostsFile=/dev/null "$@"
    elif [ -n "${TYRA_VPS_PASS:-}" ]; then
        sshpass -p "${TYRA_VPS_PASS}" scp -o StrictHostKeyChecking=no \
            -o UserKnownHostsFile=/dev/null "$@"
    else
        scp -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null "$@"
    fi
}

echo "============================================================"
echo "🔄 ĐỒNG BỘ PHIÊN ĐĂNG NHẬP → VPS"
echo "============================================================"

# 1. Xuất cookie từ profile local
if [ $# -gt 0 ]; then
    NICK_ARGS=""
    for n in "$@"; do NICK_ARGS="$NICK_ARGS --nick $n"; done
    .venv/bin/python3 export_session.py $NICK_ARGS --out "$LOCAL_DIR/session_cache" || true
else
    .venv/bin/python3 export_session.py --out "$LOCAL_DIR/session_cache" || true
fi

echo ""
echo "⬆️  Upload phiên lên VPS..."
mkdir -p "$LOCAL_DIR/session_cache"
FILES=$(ls "$LOCAL_DIR"/session_cache/*_session.json 2>/dev/null | wc -l | tr -d ' ')
if [ "$FILES" = "0" ]; then
    echo -e "${RED}❌ Không có file phiên nào để upload.${NC}"
    echo "   Hãy đăng nhập tay trước: .venv/bin/python3 launch_chrome_login.py nick1"
    exit 1
fi

scp_run "$LOCAL_DIR"/session_cache/*_session.json "$VPS:$REMOTE_DIR/" 2>&1 | grep -v "Warning: Permanently" || true
echo -e "${GREEN}✅ Đã upload $FILES file phiên${NC}"

# 2. Restart service để bot nạp phiên mới
echo ""
echo "🔄 Khởi động lại service..."
ssh_run "$VPS" "cd /root/tyrabisa && .venv/bin/python3 fix_session_mapping.py --report && systemctl restart tyrabisa && sleep 6 && systemctl is-active tyrabisa" \
    2>&1 | grep -v "Warning: Permanently"

echo ""
echo "============================================================"
echo "🎉 ĐỒNG BỘ XONG!"
echo "🌐 Web App: http://165.101.46.97:8501"
echo "   → Tab 'Quản Lý Nick' xem 'Trạng Thái Phiên Đăng Nhập Bền Vững'"
echo "============================================================"
