#!/bin/bash
# Đồng bộ cookie phiên đăng nhập từ máy Mac (IP nhà) sang VPS.
# Chạy bằng launchd/cron trên máy Mac, MỖI 12 GIỜ.
#
# Vì sao cần:
#   Facebook chặn auto-login từ IP datacenter (VPS) bằng Arkose MatchKey CAPTCHA.
#   Cookie phiên tạo từ IP nhà (residential) thì chạy tốt trên VPS.
#   -> Script này đăng nhập từ máy Mac (nơi có IP nhà), xuất cookie, đẩy sang VPS.

set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

LOG_DIR="$DIR/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/cookie_bridge.log"

PY="$DIR/.venv/bin/python3"
[ -x "$PY" ] || PY="python3"

# SSH key dùng để đẩy file lên VPS (nếu muốn dùng key thay vì password)
export TYRA_VPS_HOST="${TYRA_VPS_HOST:-165.101.46.97}"
export TYRA_VPS_USER="${TYRA_VPS_USER:-root}"
export TYRA_VPS_DIR="${TYRA_VPS_DIR:-/root/tyrabisa}"

# Tự động phát hiện SSH key nếu chưa set
if [ -z "${TYRA_SSH_KEY:-}" ]; then
    for k in "$HOME/.ssh/id_ed25519" "$HOME/.ssh/id_rsa"; do
        if [ -f "$k" ]; then
            export TYRA_SSH_KEY="$k"
            break
        fi
    done
fi

{
  echo "=============================================="
  echo "Cookie Bridge chạy lúc: $(date '+%Y-%m-%d %H:%M:%S')"
  echo "=============================================="

  # CHỈ XUẤT cookie đang có sẵn trong profile (KHÔNG tự đăng nhập lại).
  #
  # LÝ DO: `cookie_bridge.py export` sẽ điền form đăng nhập khi profile chưa
  # có phiên. Chạy tự động 12h/lần từ IP nhà chính là nguyên nhân khiến
  # Facebook đánh dấu IP dân cưng ("arkose: 12" -> CAA pre-emptive defense).
  #
  # Cách đúng: đăng nhập TAY 1 lần bằng ./login_now.sh (hoặc dùng 4G hotspot),
  # sau đó script này chỉ đẩy cookie đã có sẵn lên VPS.
  "$PY" cookie_bridge.py export --no-login

  if [ -n "$TYRA_SSH_KEY" ]; then
    "$PY" cookie_bridge.py push
  else
    echo "Chua cau hinh TYRA_SSH_KEY -> bo qua buoc day len VPS."
    echo "Dat bien nay trong ~/Library/LaunchAgents hoac export thu cong."
  fi
} >> "$LOG" 2>&1

echo "Xong. Log: $LOG"
