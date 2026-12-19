#!/bin/bash
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
PROFILE="$DIR/.chrome_user_data"
mkdir -p "$PROFILE"
rm -f "$PROFILE/SingletonLock" "$PROFILE/SingletonCookie" "$PROFILE/SingletonSocket" "$PROFILE/lockfile" 2>/dev/null
echo "🚀 Đang mở Google Chrome riêng biệt cho Nick 1 (Chính)..."

CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [ -x "$CHROME" ]; then
    "$CHROME" --user-data-dir="$PROFILE" --no-first-run --no-default-browser-check "https://www.facebook.com" &
else
    /usr/bin/open -n -a "Google Chrome" --args --user-data-dir="$PROFILE" "https://www.facebook.com"
fi
osascript -e 'tell application "Google Chrome" to activate' 2>/dev/null
echo "✅ Đã mở Chrome cho Nick 1 (.chrome_user_data)."
