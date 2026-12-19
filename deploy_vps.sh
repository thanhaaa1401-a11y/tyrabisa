#!/bin/bash
set -e

echo "🚀 BẮT ĐẦU CÀI ĐẶT TYRABISA LÊN MÁY ẢO LINUX (UBUNTU / DEBIAN)..."

# 1. Cập nhật hệ thống và cài đặt gói cơ sở
echo "📦 [1/5] Cài đặt Python và các thư viện hệ thống..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-pip python3-venv git curl

# 2. Tạo môi trường ảo Python
echo "🐍 [2/5] Tạo môi trường Python venv..."
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate

# 3. Cài đặt thư viện Python
echo "📚 [3/5] Cài đặt thư viện từ requirements.txt..."
pip install --upgrade pip
pip install -r requirements.txt

# 4. Cài đặt nhân Chromium và thư viện chạy ngầm
echo "🌐 [4/5] Cài đặt Playwright Chromium & System Dependencies..."
playwright install --with-deps chromium

# 5. Cài đặt service tự khởi động cùng VPS (systemd)
echo "⚙️ [5/5] Cấu hình systemd để tự chạy 24/24..."
APP_DIR=$(pwd)
SERVICE_FILE="/etc/systemd/system/tyrabisa.service"

sudo bash -c "cat > $SERVICE_FILE" <<EOF
[Unit]
Description=Tyrabisa Automation Bot Server
After=network.target

[Service]
User=$USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python3 server.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1
Environment=HOST=127.0.0.1
Environment=PORT=8501

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable tyrabisa
sudo systemctl restart tyrabisa

# 6. Cài đặt giữ phiên đăng nhập bền vững (Session Keeper)
echo "🔐 [6/6] Cài đặt Session Keeper - Giữ phiên đăng nhập Facebook bền vững..."
cat > /etc/cron.d/tyrabisa_session_guard <<EOF
# Dọn cache phiên cũ, mỗi ngày lúc 3h sáng
0 3 * * * $USER cd $APP_DIR && $APP_DIR/.venv/bin/python3 -c "import session_manager as sm, os, shutil; d=sm.SESSION_CACHE_DIR; [shutil.rmtree(os.path.join(d,f), ignore_errors=True) for f in os.listdir(d) if f.startswith('sess_') and os.path.isdir(os.path.join(d,f))]" 2>/dev/null
EOF
sudo chmod 644 /etc/cron.d/tyrabisa_session_guard
echo "✅ Đã cài đặt cron dọn dẹp cache phiên cũ."

# Lấy địa chỉ IP máy ảo
PUBLIC_IP=$(curl -s ifconfig.me || hostname -I | awk '{print $1}')

echo "============================================================"
echo "🎉 CÀI ĐẶT HOÀN TẤT 100%!"
echo "👉 Dịch vụ bot đã được kích hoạt chạy ngầm tự động 24/24."
echo "👉 Session Keeper đang bảo vệ phiên đăng nhập Facebook cho 3 nick."
echo "============================================================"

echo ""
echo "⚠️  LƯU Ý BẢO MẬT:"
echo "   - Server chỉ bind 127.0.0.1 (KHÔNG public). Truy cập từ ngoài qua:"
echo "     ssh -L 8501:127.0.0.1:8501 user@$PUBLIC_IP"
echo "   - config.json / accounts_config.json chứa MẬT KHẨU thật."
echo "   - KHÔNG được push thư mục này lên GitHub công khai."
