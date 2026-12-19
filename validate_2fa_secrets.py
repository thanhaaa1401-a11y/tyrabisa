#!/usr/bin/env python3
"""
validate_2fa_secrets.py - Kiem tra secret 2FA cua cac tai khoan.

Viet sau khi phat hien nick1 va nick3 cung dung mot secret TOTP
("TDCZ47CSKXSQT2HY"), bo keo theo:

  - Facebook tu sinh MOT secret rieng cho MOI tai khoan.
  - Neu 2 tai khoan dung chung secret, ma TOTP sinh ra se giong het nhau.
  - Facebook tu dong chon tai khoan da dang nhap gan nhat -> sai tai khoan.
  - Ket qua: tai khoan bi kich at checkpoint / two_step lien tuc.

Script nay kiem tra:
  1. Secret co bi TRUNG giua cac tai khoan khong.
  2. Secret co dung do dai/chuan Base32 khong.
  3. Ma TOTP co sinh ra khong (thu cap nhat clock).
  4. Secret nao da duoc gan nham cho nhieu tai khoan.

Cach dung:
    python3 validate_2fa_secrets.py            # bao cao
    python3 validate_2fa_secrets.py --fix      # bao cao + huong dan fix
"""

from __future__ import annotations

import argparse
import base64
import binascii
import collections
import datetime
import hashlib
import hmac
import os
import struct
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import load_accounts_config  # noqa: E402

# Secret Base32 chuan cua Facebook: 16 hoac 32 ky tu
VALID_SECRET_LENGTHS = (16, 32)
BASE32_ALPHABET = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")


def _base32_decode(secret: str) -> bytes:
    """Giai ma Base32 chuan (bo dau = va chuan hoa hoa thuong)."""
    s = secret.strip().replace(" ", "").upper()
    s += "=" * ((8 - len(s) % 8) % 8)
    return base64.b32decode(s, casefold=True)


def totp_code(secret: str, when: datetime.datetime | None = None) -> str:
    """Sinh ma TOTP 6 so (RFC 6238) - dung lai cho viec kiem tra."""
    key = _base32_decode(secret)
    counter = int((when or datetime.datetime.now()).timestamp()) // 30
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1000000:06d}"


def validate_secret_format(secret: str):
    """Kiem tra dinh dang secret. Tra ve (ok: bool, ly_do: str)."""
    if not secret:
        return False, "secret rong"
    s = secret.strip()
    if len(s) not in VALID_SECRET_LENGTHS:
        return False, f"do dai {len(s)} khong hop le (can {VALID_SECRET_LENGTHS})"
    bad = set(s.upper()) - BASE32_ALPHABET
    if bad:
        return False, f"ky tu khong hop le Base32: {''.join(sorted(bad))}"
    try:
        _base32_decode(s)
    except (binascii.Error, ValueError) as e:
        return False, f"khong giai ma duoc Base32: {e}"
    return True, "OK"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fix", action="store_true", help="Hien thi huong dan sua")
    args = parser.parse_args()

    accounts = load_accounts_config()

    print("=" * 70)
    print("KIEM TRA SECRET 2FA - TyraBisa")
    print("=" * 70)

    # Gom secret -> danh sach tai khoan
    by_secret = collections.defaultdict(list)
    rows = []

    for acc in accounts:
        aid = acc.get("id", "?")
        secret = (acc.get("two_factor_secret") or "").strip()
        ok, reason = validate_secret_format(secret)
        code = ""
        if ok:
            try:
                code = totp_code(secret)
            except Exception as e:
                ok, reason = False, f"khong sinh duoc ma TOTP: {e}"
        if secret:
            by_secret[secret].append(aid)
        rows.append((aid, acc.get("fb_account", "") or acc.get("fb_phone", "") or acc.get("name", ""), secret, ok, reason, code))
        if secret:
            rows[-1] = rows[-1] + (f"{acc.get('c_user', '')}",)

    # In bang chi tiet
    print(f"\n{'Nick':<8} {'Dinh dang':<12} {'Ma TOTP':<10} Ghi chu")
    print("-" * 70)
    for r in rows:
        aid, acct, secret, ok, reason, code = r[:6]
        uid = r[6] if len(r) > 6 else ""
        status = "OK" if ok else "LOI"
        note = reason if not ok else f"UID {uid or 'N/A'}"
        print(f"{aid:<8} {status:<12} {code or '-':<10} {note}")

    # Phat hien trung secret
    collisions = {s: accs for s, accs in by_secret.items() if len(accs) > 1}

    print("\n" + "=" * 70)
    if collisions:
        print("PHAT HIEN TRUNG SECRET 2FA:")
        print("=" * 70)
        for secret, accs in collisions.items():
            print(f"  Secret {secret}  <-  dung chung cho: {', '.join(accs)}")
            try:
                code = totp_code(secret)
                print(f"  -> Ca {len(accs)} tai khoan se sinh cung ma TOTP: {code}")
            except Exception:
                pass
            print()
        print("NGUYEN NHAN:")
        print("  Facebook sinh MOT secret rieng cho MOI tai khoan. Dung chung secret se")
        print("  khi Facebook phat hien ma 2FA -> no tu dong chon tai khoan da dang nhap")
        print("  gan nhat, gay CHECKPOINT lien tuc cho tai khoan khac.")
        print()
        if args.fix:
            print("CACH FIX:")
            for accs in collisions.values():
                for aid in accs:
                    print(f"  {aid}: vao https://www.facebook.com/security_settings")
                    print(f"        -> 'Two-Factor Authentication' -> 'Add another authentication app'")
                    print(f"        -> lay Secret Key moi (32 ky tu Base32) va gan vao accounts_config.json")
            print("  SAU DO chay lai: python3 validate_2fa_secrets.py")
        print("=" * 70)
        return 1

    print("KHONG PHAT HIEN TRUNG SECRET.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
