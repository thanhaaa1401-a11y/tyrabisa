#!/bin/bash
# =========================================================================
# TYRABISA DAILY SYSTEM MAINTENANCE & RAM PURGE (03:00 AM HÀNG NGÀY)
# Tự động dọn dẹp rác bộ nhớ, crashpad, cache tạm và khởi động lại service
# để giải phóng 100% RAM tích tụ, ngăn chặn OOM Killer của Linux.
# =========================================================================
set -e

REMOTE_DIR="/root/tyrabisa"
LOG_FILE="$REMOTE_DIR/logs/maintenance.log"
mkdir -p "$REMOTE_DIR/logs"

echo "=================================================================" >> "$LOG_FILE"
echo "🕒 [$(date '+%Y-%m-%d %H:%M:%S')] KÍCH HOẠT BẢO TRÌ ĐỊNH KỲ 03:00 SÁNG" >> "$LOG_FILE"

# 1. Dọn dẹp session cache và ảnh đột biến cũ (>12h)
cd "$REMOTE_DIR"
if [ -d ".venv" ]; then
    ./.venv/bin/python3 -c "import session_manager as sm, os, shutil; d=sm.SESSION_CACHE_DIR; [shutil.rmtree(os.path.join(d,f), ignore_errors=True) for f in os.listdir(d) if f.startswith('sess_') and os.path.isdir(os.path.join(d,f))]" 2>/dev/null || true
    ./.venv/bin/python3 -c "from image_mutator import cleanup_old_mutated_images; cleanup_old_mutated_images(12)" 2>/dev/null || true
fi

# 2. Dọn rác Chromium crashpad, socket và temp pipes trong /tmp
rm -rf /tmp/com.google.Chrome.* /tmp/.org.chromium.Chromium.* /tmp/playwright* /tmp/*.sock 2>/dev/null || true

# 3. Dọn dẹp lockfile kẹt nếu có
find "$REMOTE_DIR"/.chrome* -name "Singleton*" -delete 2>/dev/null || true

# 4. Khởi động lại nhẹ nhàng service tyrabisa (giải phóng toàn bộ RAM rò rỉ của Chromium)
systemctl restart tyrabisa.service
sleep 3

# 5. Xả sạch bộ đệm PageCache, Dentries và Inodes của nhân Linux (drop_caches)
sync
echo 3 > /proc/sys/vm/drop_caches 2>/dev/null || true

# 6. Ghi nhận tình trạng RAM sau bảo trì
FREE_RAM=$(free -h | awk '/^Mem:/ {print $4 "/" $2 " free"}')
echo "✅ [$(date '+%Y-%m-%d %H:%M:%S')] BẢO TRÌ HOÀN TẤT! RAM khả dụng: $FREE_RAM" >> "$LOG_FILE"
echo "=================================================================" >> "$LOG_FILE"
