#!/usr/bin/env python3
"""
probe_nick3_state.py - Đọc trạng thái phiên của nick3 từ profile (offline, an toàn).

KHÔNG mở Chrome, KHÔNG gửi request, KHÔNG đăng nhập.
Chỉ đọc cookie + History + Login Data trên đĩa.

Dùng để xác nhận:
  - Phiên còn sống không (có c_user/xs?)
  - Facebook đang dừng ở màn hình nào (login / two_factor / checkpoint)
  - Có phải do đổi mật khẩu không (checkpoint sau khi đổi MK)
"""

from __future__ import annotations

import datetime
import os
import shutil
import sqlite3
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import (  # noqa: E402
    get_account_credentials,
    get_account_profile_path,
    load_accounts_config,
)
from profile_session import read_cookie_rows  # noqa: E402


def cts(chrome_ts: int) -> str:
    if not chrome_ts:
        return ""
    try:
        return (datetime.datetime(1601, 1, 1)
                + datetime.timedelta(microseconds=chrome_ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def recent_fb_history(profile_dir: str, limit: int = 12):
    h = os.path.join(profile_dir, "Default", "History")
    if not os.path.exists(h):
        return []
    tmp = os.path.join(tempfile.mkdtemp(), "H.db")
    try:
        shutil.copy(h, tmp)
    except Exception:
        return []
    out = []
    try:
        conn = sqlite3.connect(tmp)
        cur = conn.cursor()
        cur.execute(
            "SELECT url, last_visit_time FROM urls "
            "WHERE url LIKE '%facebook%' ORDER BY last_visit_time DESC LIMIT ?",
            (limit,),
        )
        for url, lv in cur.fetchall():
            out.append((cts(lv), url or ""))
        conn.close()
    except Exception:
        pass
    finally:
        shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
    return out


def classify(url: str) -> str:
    u = url.lower()
    if "remember_browser" in u:
        return "GHI NHỚ TRÌNH DUYỆT (đã thoát 2FA)"
    if "two_step_verification/authentication" in u:
        return "NHẬP MÃ 2FA (có ô 6 số)"
    if "two_step_verification/two_factor" in u:
        return "DUYỆT QUA THIẾT BỊ KHÁC (mã 2 chữ + QR)"
    if "checkpoint" in u:
        return "CHECKPOINT (xác minh bảo mật)"
    if "auth_platform" in u:
        return "AUTH PLATFORM (bước xác minh)"
    if "/login" in u:
        return "MÀN HÌNH ĐĂNG NHẬP"
    if u.rstrip("/").endswith("facebook.com") or "facebook.com/?" in u:
        return "TRANG CHỦ (đã đăng nhập)"
    return ""


def main() -> int:
    account_id = sys.argv[1] if len(sys.argv) > 1 else "nick3"
    creds = get_account_credentials(account_id)
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    profile_dir = get_account_profile_path(account_id)

    print("=" * 72)
    print(f"🔍 TRẠNG THÁI PHIÊN - {account_id.upper()}  (chỉ đọc, không đăng nhập)")
    print("=" * 72)
    print(f"   Tài khoản : {creds.get('fb_account')}")
    print(f"   UID kỳ vọng: {acc.get('c_user')}")
    print(f"   Profile   : {profile_dir}")

    rows = read_cookie_rows(profile_dir)
    print()
    print("--- COOKIE ---")
    if not rows:
        print("   (không đọc được cookie)")
    for n, v in sorted(rows.items()):
        mark = ""
        if n == "c_user":
            mark = "  ← UID thực tế"
        elif n == "xs":
            mark = "  ← token xác thực"
        print(f"   {n:10} hết hạn {v['expires_at']:20} hết hạn={v['expired']}{mark}")

    c_user = next((v for k, v in rows.items() if k == "c_user"), None)
    xs = next((v for k, v in rows.items() if k == "xs"), None)
    print()
    if c_user and xs and not c_user["expired"] and not xs["expired"]:
        print(f"   ✅ PHIÊN CÒN SỐNG  (UID {c_user['expires_at'] and ''})")
        print(f"      c_user hết hạn: {c_user['expires_at']}")
        print(f"      xs     hết hạn: {xs['expires_at']}")
    else:
        print("   ❌ CHƯA CÓ PHIÊN ĐĂNG NHẬP (thiếu c_user hoặc xs)")

    print()
    print("--- 8 MÀN HÌNH FACEBOOK GẦN NHẤT ---")
    for t, u in recent_fb_history(profile_dir, 12):
        short = u.replace("https://web.facebook.com", "").replace("https://www.facebook.com", "")
        short = short.split("?")[0] if "encrypted_context" in short else short[:80]
        print(f"   {t}  {classify(u):45} {short[:60]}")

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
