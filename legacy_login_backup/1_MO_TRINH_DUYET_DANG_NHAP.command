#!/bin/bash
# =====================================================================
# BƯỚC 1: MỞ CÙNG LÚC 3 TRÌNH DUYỆT CHROME ĐỘC LẬP TRÊN MÁY MAC
# (Multi-Profile Sandbox trên IP mạng nhà - Miễn nhiễm Arkose CAPTCHA)
# =====================================================================

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "====================================================================="
echo "🌐 TYRABISA - MULTI-PROFILE SANDBOX TRÊN MAC"
echo "   Đang khởi động 3 hồ sơ Chrome hoàn toàn cô lập dữ liệu..."
echo "====================================================================="

# Dọn dẹp các lockfile cũ nếu có
for p in ".chrome_user_data" ".chrome_nick2" ".chrome_nick3"; do
    rm -f "$DIR/$p/SingletonLock" "$DIR/$p/SingletonCookie" "$DIR/$p/SingletonSocket" "$DIR/$p/lockfile" 2>/dev/null
    find "$DIR/$p" -name "*-journal" -size 0 -delete 2>/dev/null
done

# 1. Mở Nick 1 (Chính)
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
echo "🚀 [1/3] Đang mở Chrome cho Nick 1 (Chính)..."
if [ -x "$CHROME" ]; then
    "$CHROME" --user-data-dir="$DIR/.chrome_user_data" --no-first-run --no-default-browser-check "https://www.facebook.com" &
else
    /usr/bin/open -n -a "Google Chrome" --args --user-data-dir="$DIR/.chrome_user_data" "https://www.facebook.com"
fi

sleep 1

# 2. Mở Nick 2 (Vệ tinh 1)
echo "🚀 [2/3] Đang mở Chrome cho Nick 2 (Vệ tinh 1)..."
if [ -x "$CHROME" ]; then
    "$CHROME" --user-data-dir="$DIR/.chrome_nick2" --no-first-run --no-default-browser-check "https://www.facebook.com" &
else
    /usr/bin/open -n -a "Google Chrome" --args --user-data-dir="$DIR/.chrome_nick2" "https://www.facebook.com"
fi

sleep 1

# 3. Mở Nick 3 (Vệ tinh 2)
echo "🚀 [3/3] Đang mở Chrome cho Nick 3 (Vệ tinh 2)..."
if [ -x "$CHROME" ]; then
    "$CHROME" --user-data-dir="$DIR/.chrome_nick3" --no-first-run --no-default-browser-check "https://www.facebook.com" &
else
    /usr/bin/open -n -a "Google Chrome" --args --user-data-dir="$DIR/.chrome_nick3" "https://www.facebook.com"
fi

osascript -e 'tell application "Google Chrome" to activate' 2>/dev/null

echo ""
echo "====================================================================="
echo "✅ ĐÃ MỞ THÀNH CÔNG 3 CỬA SỔ CHROME ĐỘC LẬP!"
echo "👉 Bạn hãy đăng nhập Facebook vào từng cửa sổ trên."
echo "👉 Sau khi đăng nhập xong (thấy trang chủ Facebook), hãy đóng Chrome"
echo "   và chạy file: '2_DONG_BO_SANG_VPS_247.command'"
echo "====================================================================="
read -p "Bấm [Enter] để đóng cửa sổ thông báo này..."
