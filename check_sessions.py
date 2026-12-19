#!/usr/bin/env python3
"""
check_sessions.py - Ban bao cao trang thai phi dang nhap cua cac nick.

Dung de BIET chính xac nick nao con dung, nick nao chet, va vi sao chet.
Khong can mo trinh duyet, khong can mang -> chay duoc o moi moi truong.

Cach dung:
    python3 check_sessions.py           # bao cao tat ca
    python3 check_sessions.py --fix     # them huong dan sua
"""

from __future__ import annotations

import argparse
import datetime
import os
import sqlite3
import shutil
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import (  # noqa: E402
    load_accounts_config,
    get_account_profile_path,
    get_account_credentials,
)
from profile_session import read_profile_session, read_cookie_rows  # noqa: E402
from session_manager import load_session, load_session_cookies  # noqa: E402

# Dung 2FA xac nhan thuoc trang thai nao
CHECKPOINT_MARKERS = ("checkpoint", "two_step_verification", "two_factor")
LOGIN_MARKERS = ("login",)


def _recent_history(account_id: str, limit: int = 5) -> list:
    """Lay vai URL gan nhat tu Chrome History (copy tam de tranh lock)."""
    profile_dir = get_account_profile_path(account_id)
    h = os.path.join(profile_dir, "Default", "History")
    if not os.path.exists(h):
        return []
    tmp = tempfile.mktemp(suffix=".db")
    try:
        shutil.copy2(h, tmp)
        conn = sqlite3.connect(tmp)
        cur = conn.cursor()
        cur.execute("SELECT url FROM urls ORDER BY last_visit_time DESC LIMIT ?", (limit,))
        rows = [r[0] for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception:
        return []
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _classify(account_id: str) -> dict:
    """Phan loai trang thai cua 1 nick."""
    profile_dir = get_account_profile_path(account_id)
    prof = read_profile_session(profile_dir)
    rows = read_cookie_rows(profile_dir)
    cached = load_session_cookies(account_id)
    hist = _recent_history(account_id, 5)

    has_cu = prof.get("has_c_user")
    has_xs = prof.get("has_xs")
    has_ckpt = "checkpoint" in rows
    has_wd = prof.get("has_wd")

    # Cookie trong cache co con han khong
    cache_alive = False
    cache_reason = "khong co cache"
    if cached:
        now = datetime.datetime.now().timestamp()
        expired = False
        for c in cached:
            if c.get("name") in ("c_user", "xs"):
                e = c.get("expires", -1)
                try:
                    if e and float(e) > 0 and float(e) < now:
                        expired = True
                except Exception:
                    pass
        if expired:
            cache_reason = "cookie da het han"
        else:
            cache_alive = True
            cache_reason = "con han"

    # Facebook dang chon man hinh gi
    screen = "khong ro"
    for u in hist:
        ul = u.lower()
        if any(m in ul for m in CHECKPOINT_MARKERS):
            screen = "2FA / checkpoint"
            break
        if any(m in ul for m in LOGIN_MARKERS):
            screen = "man hinh login"
            break
    else:
        if has_cu and has_xs:
            screen = "da dang nhap"

    if has_cu and has_xs:
        state = "ALIVE"
        reason = "Chrome profile co phien hop le"
    elif has_ckpt:
        state = "CHECKPOINT"
        reason = "Facebook yeu cau xac minh / 2FA"
    elif screen == "2FA / checkpoint":
        state = "CHECKPOINT"
        reason = "van con man hinh 2FA cu"
    elif cache_alive:
        state = "CACHE_ONLY"
        reason = f"Chrome mat phien, nhung session_cache con ({cache_reason})"
    else:
        state = "DEAD"
        reason = cache_reason if cache_reason != "khong co cache" else "khong co phien nao"

    return {
        "id": account_id,
        "state": state,
        "reason": reason,
        "profile_dir": profile_dir,
        "has_c_user": has_cu,
        "has_xs": has_xs,
        "has_wd": has_wd,
        "has_checkpoint": has_ckpt,
        "cache_alive": cache_alive,
        "cache_reason": cache_reason,
        "screen": screen,
        "expires_at": prof.get("c_user_expires_at", ""),
        "days_left": prof.get("days_until_expiry", -1),
        "last_access": prof.get("last_access_at", ""),
        "history": hist,
    }


def _print_state(st: dict) -> str:
    icon = {
        "ALIVE": "🟢",
        "CACHE_ONLY": "🟡",
        "CHECKPOINT": "🔴",
        "DEAD": "⚫",
    }.get(st["state"], "⚪")
    return f"{icon} {st['id'].upper():<7} {st['state']:<12} {st['reason']}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true", help="Hien thi huong dan sua")
    args = ap.parse_args()

    accounts = load_accounts_config()
    states = [_classify(a.get("id")) for a in accounts if a.get("id")]

    print("=" * 74)
    print("TRANG THAI PHIEN DANG NHAP - TyraBisa")
    print(f"{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 74)
    print()

    for st in states:
        print(f"  {_print_state(st)}")
        if st["has_wd"]:
            wd_note = "co wd (device OK)"
        else:
            wd_note = "THIEU wd"
        print(f"      profile: c_user={st['has_c_user']} xs={st['has_xs']} checkpoint={st['has_checkpoint']} | {wd_note}")
        if st["expires_at"]:
            print(f"      han cookie: {st['expires_at']} (con {st['days_left']} ngay)")
        if st["last_access"]:
            print(f"      truy cap cuoi: {st['last_access']}")
        print(f"      cache: {'con dung' if st['cache_alive'] else st['cache_reason']}")
        print(f"      man hinh FB gan nhat: {st['screen']}")
        print()

    alive = [s for s in states if s["state"] == "ALIVE"]
    cache_only = [s for s in states if s["state"] == "CACHE_ONLY"]
    blocked = [s for s in states if s["state"] in ("CHECKPOINT", "DEAD")]

    print("=" * 74)
    print(f"  🟢 San dung     : {', '.join(s['id'] for s in alive) or '-'}")
    print(f"  🟡 Chi con cache: {', '.join(s['id'] for s in cache_only) or '-'}")
    print(f"  🔴 Can xu ly    : {', '.join(s['id'] for s in blocked) or '-'}")
    print("=" * 74)

    if blocked and args.fix:
        print()
        print("HUONG DAN XU LY:")
        print()

        # Kiem tra secret 2FA trung nhau
        secrets = {}
        for a in accounts:
            sec = (a.get("two_factor_secret") or "").strip()
            if sec:
                secrets.setdefault(sec, []).append(a.get("id"))

        for st in blocked:
            aid = st["id"]
            acc = next((a for a in accounts if a.get("id") == aid), {})
            own = (acc.get("two_factor_secret") or "").strip()
            shared = [i for sec, ids in secrets.items() if own == sec and len(ids) > 1
                      for i in ids if i != aid]

            print(f"  [{aid.upper()}] {acc.get('fb_account')}")
            if shared:
                print(f"    ⚠️  Secret 2FA đang DÙNG CHUNG với: {', '.join(shared)}")
                print(f"       Chỉ 1 trong các nick trên thực sự dùng secret này.")
                print(f"       Secret trong config:")
                for nid in [aid] + shared:
                    cfg = next((x for x in accounts if x.get("id") == nid), {})
                    cs = (cfg.get("two_factor_secret") or "").strip()
                    mark = "   <== TRÙNG" if cs == own else ""
                    print(f"         {nid.upper():<7} = {cs[:8] if cs else '(chưa có)'}...{mark}")
                print(f"       → Vào facebook.com/security_settings (đúng tài khoản)")
                print(f"         → Two-factor authentication → Authentication app")
                print(f"         → So Secret Key hiện tại với bảng trên, sửa nick bị sai.")
            if st["screen"] == "2FA / checkpoint":
                print(f"    ⚠️  Facebook đang yêu cầu DUYỆT ĐĂNG NHẬP trên điện thoại")
                print(f"       → Bật 'Ứng dụng xác thực' (TOTP), tắt push notification")
            print(f"    → Sau khi sửa, chạy: python3 login_helper.py {aid}")
            print()

        print("  LUU Y: Facebook chan IP datacenter (VPS) bang Arkose MatchKey CAPTCHA.")
        print("  Auto-login tren VPS chi chay duoc khi co proxy dan cung trong proxy_config.json")
        print("  Neu khong, dung duong dan: dang nhap TAY tren Mac (./login_now.sh <nick>)")
        print("  roi script se day cookie len VPS.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
