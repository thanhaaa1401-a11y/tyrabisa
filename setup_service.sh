#!/bin/bash
# =====================================================================
#  Tạo & khởi động systemd service tyrabisa.service
#  Chạy trên VPS:  bash /root/tyrabisa/setup_service.sh
# =====================================================================
set -e

REMOTE_DIR="/root/tyrabisa"
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'

echo "============================================================"
echo "🔧 THIẾT LẬP SYSTEMD SERVICE"
echo "============================================================"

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
StandardOutput=append:$REMOTE_DIR/logs/service.log
StandardError=append:$REMOTE_DIR/logs/service.log
Environment=PYTHONUNBUFFERED=1
Environment=HOST=0.0.0.0
Environment=PORT=8501

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable tyrabisa
systemctl restart tyrabisa
sleep 6

echo ""
echo "📊 Trạng thái service:"
systemctl status tyrabisa --no-pager -l | head -12 || true

echo ""
if systemctl is-active --quiet tyrabisa; then
    echo -e "${GREEN}✅ tyrabisa.service đang CHẠY${NC}"
else
    echo -e "${YELLOW}⚠️  Service chưa chạy. Xem log:${NC}"
    echo "   tail -50 $REMOTE_DIR/logs/service.log"
fi

# Mở firewall
echo ""
echo "🔥 Cấu hình firewall..."
ufw allow 8501/tcp 2>/dev/null && echo "   ✅ Đã mở port 8501" || echo "   (ufw không khả dụng)"
ufw allow 22/tcp 2>/dev/null && echo "   ✅ Đã mở port 22" || true
ufw --force enable 2>/dev/null || true

# Cron dọn cache
cat > /etc/cron.d/tyrabisa_session_guard <<EOF
0 3 * * * root cd $REMOTE_DIR && $REMOTE_DIR/.venv/bin/python3 -c "import session_manager as sm, os, shutil; d=sm.SESSION_CACHE_DIR; [shutil.rmtree(os.path.join(d,f), ignore_errors=True) for f in os.listdir(d) if f.startswith('sess_') and os.path.isdir(os.path.join(d,f))]" 2>/dev/null
EOF
chmod 644 /etc/cron.d/tyrabisa_session_guard
echo "✅ Đã cài cron dọn cache phiên (3h sáng mỗi ngày)"

echo ""
echo "============================================================"
echo "🎉 HOÀN TẤT!"
echo ""
echo "🌐 Web App : http://165.101.46.97:8501"
echo "🔧 Lệnh    : systemctl status tyrabisa | restart | stop"
echo "📋 Log     : tail -f $REMOTE_DIR/logs/service.log"
echo "============================================================"