#!/bin/bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "=========================================================="
echo "   KHỞI CHẠY GOOGLE CHROME VỚI CỔNG ĐIỀU KHIỂN TỰ ĐỘNG    "
echo "=========================================================="

if lsof -i :9222 > /dev/null 2>&1; then
    echo "✅ Google Chrome đã mở sẵn cổng 9222!"
    exit 0
fi

echo "🚀 Đang mở Google Chrome trên cổng 9222..."
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --remote-debugging-port=9222 --no-first-run --no-default-browser-check > /dev/null 2>&1 &

sleep 2

if lsof -i :9222 > /dev/null 2>&1; then
    echo "✅ Kết nối Google Chrome thành công!"
else
    echo "⚠️ LƯU Ý QUAN TRỌNG:"
    echo "Nếu Chrome đang mở từ trước đó, cổng 9222 sẽ không tự kích hoạt."
    echo "👉 Hãy nhấn phím Cmd + Q để tắt hẳn Google Chrome, sau đó chạy lại lệnh này!"
fi
