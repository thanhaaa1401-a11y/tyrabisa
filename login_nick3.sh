#!/bin/bash
# login_nick3.sh - Đăng nhập nick3 theo cách của nick1, CHẠY TỪNG BƯỚC.
#
# nick3 đã TẮT xác thực 2 lớp -> dùng --no-2fa (bỏ qua nhập mã TOTP).
#
#   ./login_nick3.sh 2          # Bước 2: mở Chrome + điền form (dừng để bạn bấm Đăng nhập)
#   ./login_nick3.sh 3          # Bước 3: hoàn tất đăng nhập + bấm "Lưu trình duyệt"
#   ./login_nick3.sh 4          # Bước 4: lưu cookie + sync VPS
#   ./login_nick3.sh            # chạy tất cả tự động (all)
#
# Yêu cầu: chạy NGOÀI sandbox của Cursor (Terminal bình thường trên máy).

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
    echo "── BƯỚC 2: mở Chrome + điền form (nick3, không 2FA) ──────"
    exec "$PY" login_like_nick1.py nick3 --step 2 --no-2fa --no-push
    ;;
  3)
    echo "── BƯỚC 3: hoàn tất đăng nhập + Lưu trình duyệt ────────"
    exec "$PY" login_like_nick1.py nick3 --step 3 --no-2fa --no-push
    ;;
  4)
    echo "── BƯỚC 4: lưu cookie + đồng bộ VPS ───────────────────"
    exec "$PY" login_like_nick1.py nick3 --step 4
    ;;
  all)
    echo "── CHẠY TẤT CẢ (tự động, không 2FA) ───────────────────"
    exec "$PY" login_like_nick1.py nick3 --no-2fa
    ;;
  *)
    echo "Dùng: ./login_nick3.sh [2|3|4|all]"
    exit 1
    ;;
esac
