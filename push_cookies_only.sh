#!/bin/bash
# Đẩy cookie phiên đã có sẵn từ Mac lên VPS.
#
# QUAN TRỌNG: script này KHÔNG đăng nhập lại vào Facebook.
# Nó chỉ rsync file cookie đã export trước đó.
# -> Bảo vệ IP nhà khỏi bị Facebook đánh dấu.
#
# Khi nào cần chạy: sau khi bạn đăng nhập tay bằng ./login_now.sh

set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

LOG_DIR="$DIR/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/cookie_push.log"

export TYRA_VPS_HOST="${TYRA_VPS_HOST:-165.101.46.97}"
export TYRA_VPS_USER="${TYRA_VPS_USER:-root}"
export TYRA_VPS_DIR="${TYRA_VPS_DIR:-/root/tyrabisa}"

# Tự động phát hiện SSH key
if [ -z "${TYRA_SSH_KEY:-}" ]; then
    for k in "$HOME/.ssh/id_ed25519" "$HOME/.ssh/id_rsa"; do
        if [ -f "$k" ]; then export TYRA_SSH_KEY="$k"; break; fi
    done
fi

{
  echo "=============================================="
  echo "Cookie Push (khong login) lúc: $(date '+%Y-%m-%d %H:%M:%S')"
  echo "=============================================="

  n=$(ls -1 session_cache/*_session.json 2>/dev/null | wc -l | tr -d ' ')
  echo "So file session local: $n"
  if [ "$n" -eq 0 ]; then
      echo "⚠️  Chua co cookie nao. Chay './login_now.sh' de dang nhap tay lan dau."
      exit 0
  fi

  .venv/bin/python3 cookie_bridge.py push || python3 cookie_bridge.py push
} >> "$LOG" 2>&1

echo "Xong. Log: $LOG"
