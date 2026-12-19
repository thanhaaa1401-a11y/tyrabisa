#!/bin/bash
# =====================================================================
#  TRIỂN KHAI TYRABISA QUA WEB CONSOLE (VNC) - KHÔNG CẦN SSH
#  Dùng khi port 22 bị firewall chặn từ IP của bạn.
#  Cách dùng: copy toàn bộ script này và dán vào Web Console của VPS.
# =====================================================================
set -e

REMOTE_DIR="/root/tyrabisa"
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'

echo "============================================================"
echo "🚀 TRIỂN KHAI TYRABISA (QUA WEB CONSOLE)"
echo "============================================================"

echo ""
echo "📦 [1/7] Kiểm tra hệ thống..."
if [ "$(id -u)" != "0" ]; then
    echo -e "${YELLOW}⚠️  Script cần chạy với quyền root. Đang thử sudo...${NC}"
    sudo -i bash "$0" "$@"
    exit 0
fi
uname -a
cat /etc/os-release | head -2
df -h / | tail -1
free -h | head -2

echo ""
echo "🔧 [2/7] Cài đặt system dependencies..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv python3-pip curl rsync unzip >/dev/null 2>&1 || true

echo ""
echo "📂 [3/7] Chuẩn bị thư mục..."
mkdir -p "$REMOTE_DIR"
cd "$REMOTE_DIR"

# --- Upload source code ---
echo ""
echo "⬆️  [4/7] Upload mã nguồn..."
echo "   ⚠️  BƯỚC NÀY CẦN THỰC HIỆN THỦ CÔNG:"
echo ""
echo "   Cách 1 (khuyến nghị) - Dùng lệnh duy nhất từ máy bạn:"
echo "      cd /Users/doanngocthanh/tyrabisa && ./deploy_to_vps.sh"
echo ""
echo "   Cách 2 - Upload qua Web Console (nếu SSH bị chặn):"
echo "      Trên máy bạn, đóng gói:"
echo "        cd /Users/doanngocthanh/tyrabisa"
echo "        tar --exclude=.venv --exclude=__pycache__ --exclude=.git \\"
echo "            --exclude='.chrome_*' --exclude=logs --exclude=uploads \\"
echo "            --exclude=session_cache --exclude='*.log' --exclude='*.bak*' \\"
echo "            -czf /tmp/tyrabisa_deploy.tar.gz ."
echo ""
echo "      Upload file /tmp/tyrabisa_deploy.tar.gz lên VPS qua trình duyệt"
echo "      (Web Console > File Manager > Upload), rồi chạy:"
echo "        cd $REMOTE_DIR && tar xzf /root/tyrabisa_deploy.tar.gz"
echo ""

if [ ! -f "/root/tyrabisa_deploy.tar.gz" ]; then
    echo -e "${YELLOW}⚠️  Chưa thấy file bundle. Vui lòng upload theo hướng dẫn trên.${NC}"
    echo "   Nếu bạn đã upload, hãy chạy lại script này."
    exit 1
fi

echo "   ✅ Tìm thấy bundle, đang giải nén..."
tar xzf /root/tyrabisa_deploy.tar.gz
rm -f /root/tyrabisa_deploy.tar.gz
mkdir -p session_cache logs/debug uploads template_images

echo ""
echo "🐍 [5/7] Cài Python dependencies..."
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt
echo -e "${GREEN}  ✅ Dependencies đã cài${NC}"

echo ""
echo "🌐 [6/7] Cài Playwright + Chromium..."
./.venv/bin/playwright install --with-deps chromium 2>&1 | tail -4

chmod -R 755 "$REMOTE_DIR"
chmod 700 session_cache

echo ""
echo "✅ [7/7] Kiểm tra import..."
./.venv/bin/python3 -c "import bot_engine, server, session_manager; print('  ✅ Tất cả module import thành công')"

echo ""
echo "============================================================"
echo -e "${GREEN}🎉 CÀI ĐẶT PYTHON & CHROMIUM HOÀN TẤT!${NC}"
echo ""
echo "Còn 1 bước: tạo systemd service. Chạy lệnh sau:"
echo ""
echo "  bash $REMOTE_DIR/setup_service.sh"
echo ""
echo "============================================================"
