#!/bin/bash
# 🍪 ONE-CLICK COOKIE BRIDGE — Đăng nhập tay 1 lần, bot tự động 100% về sau.
#
# Script này sẽ:
#   1. Mở Google Chrome thật cho từng nick (profile riêng).
#   2. Bạn đăng nhập Facebook bằng tay (mật khẩu + 6 số 2FA).
#   3. Script tự đọc cookie -> lưu -> đẩy lên VPS.
#
# Cách chạy:
#   ./login_now.sh            # cả 3 nick
#   ./login_now.sh nick1      # chỉ nick 1

set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PY="$DIR/.venv/bin/python3"
[ -x "$PY" ] || PY="python3"

echo ""
echo "⚠️  NEN CHAY TRONG TERMINAL (khong phai Terminal.app dong) de script doc duoc ket qua."
echo ""

"$PY" manual_login.py "$@"
