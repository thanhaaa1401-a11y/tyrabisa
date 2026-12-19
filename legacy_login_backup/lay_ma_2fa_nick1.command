#!/bin/bash
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "=================================================================="
echo "🔐 MÃ XÁC THỰC 2 BƯỚC (2FA) - NICK 1"
echo "   (Mã tự động cập nhật liên tục mỗi 1 giây)"
echo "=================================================================="
echo ""

python3 -c "
import time, sys
from multi_account_manager import get_account_credentials, get_totp_code

sec = get_account_credentials('nick1').get('two_factor_secret', '')
if not sec:
    print('❌ Không tìm thấy 2FA secret cho Nick 1 trong accounts_config.json')
    sys.exit(1)

while True:
    code = get_totp_code(sec)
    rem = 30 - (int(time.time()) % 30)
    sys.stdout.write(f'\r👉 MÃ 2FA HIỆN TẠI: \033[1;32m{code}\033[0m  (Hết hạn sau: {rem:02d}s)  ')
    sys.stdout.flush()
    time.sleep(1)
"
