#!/bin/bash
# login_nick2.sh - Đăng nhập nick2 theo cách của nick1, CHẠY TỪNG BƯỚC.
#
#   ./login_nick2.sh 2          # Bước 2: mở Chrome + điền form (dừng để bạn bấm Đăng nhập)
#   ./login_nick2.sh 3          # Bước 3: xử lý 2FA + bấm "Lưu trình duyệt"
#   ./login_nick2.sh 4          # Bước 4: lưu cookie + sync VPS
#   ./login_nick2.sh            # chạy tất cả tự động (all)
#
# Yêu cầu: chạy NGOÀI sandbox của Cursor (Terminal bình thường trên máy).
# Nếu gặp Arkose CAPTCHA → giải tay trong cửa sổ Chrome, hoặc dùng 4G hotspot.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PY="$DIR/.venv/bin/python3"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi

STEP="${1:-all}"
shift || true

case "$STEP" in
  2)
    echo "── BƯỚC 2: mở Chrome + điền form ───────────────────────"
    exec "$PY" login_like_nick1.py nick2 --step 2 --no-push
    ;;
  3)
    echo "── BƯỚC 3: xử lý 2FA + Lưu trình duyệt ─────────────────"
    exec "$PY" login_like_nick1.py nick2 --step 3 --no-push
    ;;
  4)
    echo "── BƯỚC 4: lưu cookie + đồng bộ VPS ───────────────────"
    exec "$PY" login_like_nick1.py nick2 --step 4
    ;;
  all)
    echo "── CHẠY TẤT CẢ (tự động) ──────────────────────────────"
    exec "$PY" login_like_nick1.py nick2
    ;;
  *)
    echo "Dùng: ./login_nick2.sh [2|3|4|all]"
    exit 1
    ;;
esac
