#!/usr/bin/env python3
"""
Auto 2FA helper - sinh ma TOTP lien tuc va ghi ra file de ban nhap nhanh.

Chay nen (khong bi shell kill):
    ./2fa_now.sh
"""
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from multi_account_manager import get_totp_code, get_account_credentials  # noqa: E402

OUT = os.path.join(BASE, "logs", "2fa_live.txt")
os.makedirs(os.path.dirname(OUT), exist_ok=True)

nick = sys.argv[1] if len(sys.argv) > 1 else "nick1"
secret = (get_account_credentials(nick).get("two_factor_secret") or "").strip()

if not secret:
    print(f"khong co secret cho {nick}")
    sys.exit(1)

print(f"=== 2FA LIVE cho {nick.upper()} ===")
print("Moi 5 giay in 1 lan. Copy so moi nhat.")
print()

last = ""
while True:
    try:
        code = get_totp_code(secret)
        left = 30 - int(time.time()) % 30
        if code != last:
            last = code
            with open(OUT, "w") as f:
                f.write(f"{nick}\t{code}\n")
        print(f"\r  MA: {code}   (het han sau {left:2d}s)   ", end="", flush=True)
    except Exception as e:
        print(f"\n loi: {e}")
    time.sleep(5)
