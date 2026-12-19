#!/bin/bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "=========================================================="
echo "    KHỞI ĐỘNG HỆ THỐNG TRỢ LÝ ĐĂNG BÀI BĐS (CHẾ ĐỘ SAFARI)"
echo "=========================================================="

# 1. Dọn dẹp phiên cũ nếu có
pkill -f "streamlit run" 2>/dev/null || true
pkill -f "uvicorn server:app" 2>/dev/null || true
sleep 1

# 2. Định vị Python chuẩn
if [ -f "$PROJECT_DIR/.venv/bin/python3" ]; then
    PYTHON_CMD="$PROJECT_DIR/.venv/bin/python3"
elif [ -f "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
    PYTHON_CMD="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
    PYTHON_CMD="python3"
fi

# 3. Mở thẳng trên trình duyệt Safari
(
    sleep 2
    echo "🌐 Đang mở giao diện Tool trên Safari..."
    open -a Safari "http://localhost:8501"
) &

echo "🚀 Đang khởi động Giao diện Web Tool Production tại: http://localhost:8501"
echo "👉 Trình duyệt Safari sẽ tự động mở trang Tool."
echo "👉 Bot đăng bài sẽ CHẠY NGẦM HOÀN TOÀN (Không mở cửa sổ Chrome)."
echo "👉 Nhấn Ctrl + C trên cửa sổ Terminal này nếu muốn dừng."
echo "=========================================================="

HOME="$PROJECT_DIR" "$PYTHON_CMD" -m uvicorn server:app --host 127.0.0.1 --port 8501
