#!/bin/bash
# =====================================================================
#  TRIỂN KHAI TYRABISA LÊN VPS - TỰ ĐỘNG
#  Dùng: ./deploy_to_vps.sh
# =====================================================================
set -e

VPS_IP="165.101.46.97"
VPS_USER="root"
# KHONG hardcode mat khau. Dung mot trong hai cach:
#   1) (khuyen nghi) SSH key:  export TYRA_SSH_KEY=~/.ssh/id_ed25519
#   2) Password qua bien moi truong: export TYRA_VPS_PASS='...'
# Tự động phát hiện SSH key hoặc kết nối mặc định
SSH_KEY_ARGS=""
if [ -n "${TYRA_SSH_KEY:-}" ] && [ -f "${TYRA_SSH_KEY}" ]; then
    SSH_KEY_ARGS="-i ${TYRA_SSH_KEY}"
else
    for k in "$HOME/.ssh/id_ed25519" "$HOME/.ssh/id_rsa"; do
        if [ -f "$k" ]; then
            SSH_KEY_ARGS="-i $k"
            break
        fi
    done
fi
VPS_PORT="22"
REMOTE_DIR="/root/tyrabisa"
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)"

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'

echo "============================================================"
echo "🚀 TRIỂN KHAI TYRABISA LÊN VPS"
echo "   Target: ${VPS_USER}@${VPS_IP}:${VPS_PORT} → ${REMOTE_DIR}"
echo "============================================================"

# --- BƯỚC 1: Kiểm tra kết nối ---
echo ""
echo "📡 [1/6] Kiểm tra kết nối SSH..."
if ! ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null -o ConnectTimeout=15 \
    "$VPS_USER@$VPS_IP" 'echo CONNECTED' 2>/dev/null | grep -q CONNECTED; then
    echo -e "${RED}❌ KHÔNG KẾT NỐI ĐƯỢC TỚI VPS!${NC}"
    echo ""
    echo "   Hãy kiểm tra lại trong console của nhà cung cấp VPS:"
    echo "   • VPS đang chạy (Running) hay đã TẮT (Stopped/Terminated)?"
    echo "   • Firewall/Security Group có cho phép port 22 từ IP của bạn?"
    echo "   • Đã cấu hình SSH daemon với port khác chưa?"
    echo ""
    echo "   Thử lại sau khi sửa:  ./deploy_to_vps.sh"
    exit 1
fi
echo -e "${GREEN}✅ Kết nối SSH thành công!${NC}"

# --- BƯỚC 2: Thu thập thông tin hệ thống ---
echo ""
echo "📋 [2/6] Thu thập thông tin hệ thống VPS..."
ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    "$VPS_USER@$VPS_IP" 'uname -a; echo "---"; cat /etc/os-release | head -2; echo "---"; python3 --version 2>&1; echo "---"; df -h / | tail -1; echo "---"; free -h | head -2; echo "---"; nproc'

# --- BƯỚC 3: Chuẩn bị source trên máy local (loại trừ file rác & state data) ---
echo ""
echo "📦 [3/6] Đóng gói mã nguồn..."
TARBALL="/tmp/tyrabisa_deploy.tar.gz"
EXCLUDES=(
    ".venv" "venv" "__pycache__" ".git" ".gitignore"
    ".chrome_*" ".browser_profiles" "browser_profiles"
    "logs" "uploads" "temp_mutated_images" "scratch_mutated"
    "session_cache" "*.log" "*.bak" "*.bak2" "*.py.bak"
    "scratch_*.png" "scratch_*.html" "scratch_*.json"
    "nick*_local_*.png" "nick*_mac_*.png"
    "facebook_login_diagnostic.png" "tyra_templates_dialog.png" "quinnhome1.png"
    "templates_config.json" "accounts_config.json" "config.json" "groups_config.json"
    "*.tar.gz"
)
EXCL_ARGS=""
for e in "${EXCLUDES[@]}"; do EXCL_ARGS="$EXCL_ARGS --exclude=$e"; done
tar $EXCL_ARGS -czf "$TARBALL" -C "$LOCAL_DIR" .
SIZE=$(du -h "$TARBALL" | cut -f1)
echo "   📦 Bundle: $TARBALL ($SIZE)"

# --- BƯỚC 4: Upload ---
echo ""
echo "⬆️  [4/6] Upload lên VPS..."
BACKUP_NAME="backup_pre_deploy_$(date +%Y%m%d_%H%M%S)"
ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    "$VPS_USER@$VPS_IP" "mkdir -p $REMOTE_DIR && [ -d $REMOTE_DIR ] && cp -a $REMOTE_DIR /root/$BACKUP_NAME && echo '✅ Đã sao lưu dự phòng: /root/$BACKUP_NAME'"
rsync -az --progress -e "ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null" \
    "$TARBALL" "$VPS_USER@$VPS_IP:/tmp/tyrabisa_deploy.tar.gz"

echo "   📡 Đồng bộ session Facebook sạch & cấu hình mới nhất từ máy Mac sang VPS..."
rsync -az -e "ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null" \
    session_cache/*.json "$VPS_USER@$VPS_IP:$REMOTE_DIR/session_cache/" 2>/dev/null || true
rsync -az -e "ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null" \
    accounts_config.json templates_config.json "$VPS_USER@$VPS_IP:$REMOTE_DIR/" 2>/dev/null || true
rsync -az -e "ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null" \
    template_images/ "$VPS_USER@$VPS_IP:$REMOTE_DIR/template_images/" 2>/dev/null || true
echo -e "${GREEN}✅ Upload & Đồng bộ dữ liệu xong!${NC}"

# --- BƯỚC 5: Cài đặt trên VPS ---
echo ""
echo "🔧 [5/6] Cài đặt trên VPS..."
ssh $SSH_KEY_ARGS -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
    "$VPS_USER@$VPS_IP" "bash -s" <<'REMOTE_SCRIPT'
set -e
REMOTE_DIR="/root/tyrabisa"
GREEN='\033[0;32m'; CYAN='\033[0;36m'; NC='\033[0m'

echo "  → Giải nén mã nguồn mới..."
cd "$REMOTE_DIR"
tar xzf /tmp/tyrabisa_deploy.tar.gz
rm -f /tmp/tyrabisa_deploy.tar.gz

echo "  → Tạo và phân quyền thư mục bảo mật..."
mkdir -p session_cache logs/debug uploads template_images static temp_mutated_images
chmod 700 session_cache
chmod 600 accounts_config.json 2>/dev/null || true
chmod 600 config.json 2>/dev/null || true

echo "  → Cài Python dependencies..."
apt-get update -qq 2>/dev/null || true
apt-get install -y -qq python3-venv python3-pip 2>/dev/null || true
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt
echo -e "${GREEN}  ✅ Dependencies đã cài${NC}"

echo "  → Kiểm tra import & chạy regression test trên VPS..."
./.venv/bin/python3 -c "import bot_engine, server, session_manager, multi_account_manager, session_watchdog; print('  ✅ Tất cả module import thành công')"
./.venv/bin/python3 -m unittest test_enrollment_integrity.py test_security_remediation_p0_p1.py test_accounts_config_integrity.py test_auth_state_handling.py test_session_and_identity.py test_tiered_photos.py
./.venv/bin/python3 test_session_manager.py
./.venv/bin/python3 test_auth_architecture.py
echo -e "${GREEN}  ✅ Tất cả regression tests & phân tầng ảnh 3 ô PASS trên VPS!${NC}"

echo "  → Cài đặt systemd service..."
cat > /etc/systemd/system/tyrabisa.service <<EOF
[Unit]
Description=Tyrabisa Automation Bot Server
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=$REMOTE_DIR
ExecStart=$REMOTE_DIR/.venv/bin/python3 server.py
Restart=always
RestartSec=5
StandardOutput=append:/root/tyrabisa/logs/service.log
StandardError=append:/root/tyrabisa/logs/service.log
Environment=PYTHONUNBUFFERED=1
Environment=HOST=0.0.0.0
Environment=PORT=8501
NoNewPrivileges=false

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable tyrabisa
systemctl restart tyrabisa
sleep 5

echo "  → Kiểm tra trạng thái service..."
systemctl is-active tyrabisa && echo -e "${GREEN}  ✅ tyrabisa.service đang CHẠY${NC}" || echo -e "${RED}  ❌ Service chưa chạy${NC}"

echo "  → Mở firewall..."
ufw allow 8501/tcp 2>/dev/null || true
ufw allow 22/tcp 2>/dev/null || true
ufw --force enable 2>/dev/null || true

echo "  → Cài cron bảo trì định kỳ 03:00 sáng & giải phóng RAM (Anti-OOM)..."
cat > /etc/cron.d/tyrabisa_daily_maintenance <<EOF
0 3 * * * root /bin/bash $REMOTE_DIR/scripts/daily_maintenance.sh >/dev/null 2>&1
EOF
chmod 644 /etc/cron.d/tyrabisa_daily_maintenance
rm -f /etc/cron.d/tyrabisa_session_guard

echo -e "${GREEN}  ✅ Cài đặt hoàn tất trên VPS${NC}"
REMOTE_SCRIPT

# --- BƯỚC 6: Kiểm tra & tổng kết ---
echo ""
echo "✅ [6/6] Kiểm tra Web App..."
sleep 3
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 15 "http://${VPS_IP}:8501/" 2>&1 || echo "000")
if [ "$HTTP_CODE" = "200" ]; then
    echo -e "${GREEN}✅ Web App đang chạy: http://${VPS_IP}:8501${NC}"
    ACCOUNTS_RESP=$(curl -s "http://${VPS_IP}:8501/api/accounts" 2>/dev/null || echo "{}")
    echo "   📊 Trạng thái 3 nick trên VPS:"
    echo "$ACCOUNTS_RESP" | python3 -c "import sys, json; d=json.load(sys.stdin); print('\n'.join(['     • ' + a['id'] + ': ' + a.get('name','') + ' -> ' + a.get('status','') for a in d.get('accounts', [])]))" 2>/dev/null || true
else
    echo -e "${YELLOW}⚠️  Web App trả về HTTP ${HTTP_CODE}. Kiểm tra log:${NC}"
    echo "   ssh ${VPS_USER}@${VPS_IP} 'tail -50 /root/tyrabisa/logs/service.log'"
fi

echo ""
echo "============================================================"
echo "🎉 TRIỂN KHAI HOÀN TẤT!"
echo "============================================================"
echo "🌐 Web App    : http://${VPS_IP}:8501"
echo "📂 Thư mục    : ${REMOTE_DIR}"
echo "🔧 Service    : systemctl status tyrabisa"
echo "📋 Log        : tail -f /root/tyrabisa/logs/service.log"
echo ""
echo "⚠️  VIỆC CẦN LÀM TIẾP THEO (nếu chưa có trên VPS):"
echo "   1. cp config.json ${REMOTE_DIR}/          # tài khoản FB + mật khẩu"
echo "   2. cp accounts_config.json ${REMOTE_DIR}/  # 3 nick + 2FA secret"
echo "   3. systemctl restart tyrabisa"
echo "============================================================"
