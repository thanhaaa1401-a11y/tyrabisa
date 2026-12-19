#!/bin/bash
# =====================================================================
# BƯỚC 2: TRÍCH XUẤT COOKIE SẠCH TỪ MAC & ĐẨY LÊN VPS CHẠY 24/7
# =====================================================================

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

VPS_HOST="165.101.46.97"
VPS_USER="root"

echo "====================================================================="
echo "🔄 TYRABISA - ĐỒNG BỘ PHIÊN SANG VPS CLOUD"
echo "   Target: ${VPS_USER}@${VPS_HOST} (/root/tyrabisa/session_cache)"
echo "====================================================================="

# Tìm môi trường Python
PY="$DIR/.venv/bin/python3"
if [ ! -x "$PY" ]; then
    PY="python3"
fi

# Tự động nhận diện SSH key
SSH_KEY_ARGS=""
for k in "$HOME/.ssh/id_ed25519" "$HOME/.ssh/id_rsa"; do
    if [ -f "$k" ]; then
        SSH_KEY_ARGS="-i $k"
        break
    fi
done

echo ""
echo "📡 [1/3] Trích xuất cookie từ 3 Profile Chrome trên Mac..."
"$PY" export_session.py --upload --vps "${VPS_USER}@${VPS_HOST}"

EXIT_CODE=$?
if [ $EXIT_CODE -ne 0 ]; then
    echo "❌ Lỗi khi xuất hoặc tải cookie lên VPS!"
    read -p "Bấm [Enter] để thoát..."
    exit 1
fi

echo ""
echo "🔧 [2/3] Cập nhật quyền và khởi động lại dịch vụ trên VPS..."
ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    "${VPS_USER}@${VPS_HOST}" "chmod 700 /root/tyrabisa/session_cache && chmod 600 /root/tyrabisa/session_cache/*_session.json 2>/dev/null || true; systemctl restart tyrabisa && echo '✅ Service tyrabisa đã được restart thành công trên VPS!'"

echo ""
echo "📊 [3/3] Kiểm tra trạng thái tài khoản trên VPS..."
ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    "${VPS_USER}@${VPS_HOST}" "curl -s http://127.0.0.1:8501/api/accounts | python3 -c \"
import sys, json
try:
    d = json.load(sys.stdin)
    for a in d.get('accounts', []):
        st = '🟢 SẴN SÀNG' if a.get('status') == 'ready' else '🟡 ' + str(a.get('status_label'))
        print(f'   • {a.get(\\\"id\\\", \\\"\\\").upper()}: {st} | UID: {a.get(\\\"c_user\\\")}')
except Exception as e:
    print('   Lỗi đọc status:', e)
\""

echo ""
echo "====================================================================="
echo "🎉 HOÀN TẤT ĐỒNG BỘ!"
echo "👉 Giờ đây bạn có thể TẮT MÁY TÍNH MAC hoặc ngắt mạng."
echo "👉 Hệ thống trên VPS sẽ tự động chạy 24/7 theo đúng ma trận giờ vàng!"
echo "🌐 Quản lý tại Dashboard: http://${VPS_HOST}:8501"
echo "====================================================================="
read -p "Bấm [Enter] để đóng cửa sổ..."
