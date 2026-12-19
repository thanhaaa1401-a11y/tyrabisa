#!/usr/bin/env python3
"""
export_session.py - Xuất phiên đăng nhập Facebook từ máy LOCAL sang VPS.

BÀI TOÁN: Facebook (Meta) dùng Arkose Labs CAPTCHA để chặn đăng nhập tự động
từ IP datacenter/VPS. Không có cách nào bypass được bằng code.

GIẢI PHÁP:
  1. Trên máy LOCAL (IP nhà/3G - "sạch"), đăng nhập thủ công 1 lần cho mỗi nick
     (mở cửa sổ Chrome thật, tự nhập + xử lý CAPTCHA nếu có).
  2. Script này MỞ CHÍNH profile Chrome đó bằng Playwright và đọc cookie
     đã giải mã sẵn (không cần tự giải mã -> không cần Keychain).
  3. Copy cookie sang VPS -> bot dùng phiên đó, KHÔNG BAO GIỜ phải login tự động.

Cách dùng:
    # Bước 1: đăng nhập tay (mở cửa sổ Chrome, đóng lại sau khi vào được)
    .venv/bin/python3 launch_chrome_login.py

    # Bước 2: xuất cookie
    .venv/bin/python3 export_session.py --nick nick1
    .venv/bin/python3 export_session.py --nick nick1 --nick nick2 --upload
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import load_accounts_config, get_account_profile_path

FB_DOMAINS = ("facebook.com", "fbcdn.net", "fb.com")


async def export_from_context(ctx, nick: str, out_dir: str, declared_uid: str = "") -> bool:
    """Xuất cookie trực tiếp từ context đang chạy (profile bị khoá nên không
    thể mở browser thứ hai với cùng user_data_dir)."""
    try:
        acc = next((a for a in load_accounts_config() if a.get("id") == nick), {}) or {}
        all_cookies = await ctx.cookies()
        fb_cookies = [c for c in all_cookies if any(d in c.get("domain", "") for d in FB_DOMAINS)]

        c_user = next((str(c.get("value", "")) for c in fb_cookies if c["name"] == "c_user"), "")
        has_xs = any(c["name"] == "xs" for c in fb_cookies)
        if not c_user or not has_xs:
            print(f"   ⚠️  Chưa đủ cookie phiên (c_user={'có' if c_user else 'thiếu'}, xs={'có' if has_xs else 'thiếu'})")
            return False

        expected = declared_uid or str(acc.get("c_user", "") or "")
        if expected and expected != c_user:
            print(f"   🚨 UID {c_user} KHÁC UID khai báo {expected} → không xuất phiên.")
            return False

        norm = []
        for c in fb_cookies:
            item = {
                "name": c["name"],
                "value": str(c.get("value", "")),
                "domain": c.get("domain", ".facebook.com"),
                "path": c.get("path", "/"),
            }
            exp = c.get("expires", -1)
            if exp and exp > 0:
                item["expires"] = float(exp)
            else:
                # Cookie session (expires <= 0) sẽ CHẾT NGAY khi Chrome đóng.
                # Gán hạn mặc định 30 ngày để phiên sống dai trên VPS.
                item["expires"] = time.time() + (30 * 86400)
            if c.get("httpOnly"):
                item["httpOnly"] = True
            if c.get("secure"):
                item["secure"] = True
            ss = c.get("sameSite")
            if ss in ("Strict", "Lax", "None"):
                item["sameSite"] = ss
            norm.append(item)

        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{nick}_session.json")
        payload = {
            "account_id": nick,
            "c_user": c_user,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "saved_at_ts": time.time(),
            "cookie_count": len(norm),
            "cookies": norm,
        }
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        with open(os.path.join(BASE_DIR, f"{nick}_cookies.json"), "w", encoding="utf-8") as f:
            json.dump(norm, f, ensure_ascii=False, indent=2)

        print(f"   💾 Đã lưu: {out_path} (UID {c_user}, {len(norm)} cookie)")
        return True
    except Exception as e:
        print(f"   ❌ Lỗi xuất phiên: {e}")
        return False


async def export(nick: str, out_dir: str) -> bool:
    acc = next((a for a in load_accounts_config() if a.get("id") == nick), None)
    if not acc:
        print(f"❌ Không tìm thấy nick '{nick}'")
        return False

    profile_dir = get_account_profile_path(nick)
    if not os.path.isdir(profile_dir):
        print(f"❌ {nick.upper()}: chưa có Chrome profile tại {profile_dir}")
        print(f"   → Chạy: .venv/bin/python3 launch_chrome_login.py  (đăng nhập tay 1 lần)")
        return False

    print(f"\n🔍 {nick.upper()} - {acc.get('name', '')}")
    print(f"   Profile: {profile_dir}")

    from playwright.async_api import async_playwright

    ctx = None
    try:
        async with async_playwright() as pw:
            launch_kw = dict(
                user_data_dir=profile_dir,
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage",
                      "--disable-blink-features=AutomationControlled"],
            )
            # Ưu tiên Google Chrome thật trên máy (nhiều khi Playwright browser
            # chưa được cài trong môi trường sandbox). Chrome thật cũng giữ
            # profile/cookie tương thích hoàn toàn.
            chrome_bin = None
            for cand in [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                "/usr/bin/google-chrome",
                "/usr/bin/chromium",
                "/usr/bin/chromium-browser",
            ]:
                if os.path.exists(cand):
                    chrome_bin = cand
                    break

            ctx = None
            if chrome_bin:
                try:
                    ctx = await pw.chromium.launch_persistent_context(executable_path=chrome_bin, **launch_kw)
                except Exception as e:
                    print(f"   ⚠️  Chrome thật không khởi động được ({str(e)[:60]}), thử Chromium...")
                    ctx = None
            if ctx is None:
                try:
                    ctx = await pw.chromium.launch_persistent_context(channel="chrome", **launch_kw)
                except Exception:
                    ctx = await pw.chromium.launch_persistent_context(**launch_kw)

            page = await ctx.new_page()
            try:
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=35000)
                await page.wait_for_timeout(3000)
            except Exception:
                pass

            # Đọc cookie (Playwright đã giải mã sẵn)
            all_cookies = await ctx.cookies()
            fb_cookies = [c for c in all_cookies if any(d in c.get("domain", "") for d in FB_DOMAINS)]

            c_user = next((str(c.get("value", "")) for c in fb_cookies if c["name"] == "c_user"), "")
            has_xs = any(c["name"] == "xs" for c in fb_cookies)

            if not c_user or not has_xs:
                print(f"   ⚠️  Chưa có phiên đăng nhập trong profile")
                print(f"      (c_user={'có' if c_user else 'thiếu'}, xs={'có' if has_xs else 'thiếu'})")
                print(f"   → Hãy đăng nhập thủ công trước: .venv/bin/python3 launch_chrome_login.py")
                return False

            declared = str(acc.get("c_user", "") or "")
            if declared and declared != c_user:
                print(f"   ⚠️  UID trong profile ({c_user}) KHÁC UID khai báo ({declared})")
                print(f"      Nếu đúng ý bạn, chạy với --accept-actual để cập nhật accounts_config.json")

            print(f"   ✅ Tìm thấy phiên: UID={c_user}, {len(fb_cookies)} cookie Facebook")

            # Chuẩn hoá format cookie cho Playwright add_cookies
            norm = []
            for c in fb_cookies:
                item = {
                    "name": c["name"],
                    "value": str(c.get("value", "")),
                    "domain": c.get("domain", ".facebook.com"),
                    "path": c.get("path", "/"),
                }
                exp = c.get("expires", -1)
                if exp and exp > 0:
                    item["expires"] = float(exp)
                else:
                    # Cookie session (expires <= 0) sẽ CHẾT NGAY khi Chrome đóng.
                    # Gán hạn mặc định 30 ngày để phiên sống dai trên VPS.
                    item["expires"] = time.time() + (30 * 86400)
                if c.get("httpOnly"):
                    item["httpOnly"] = True
                if c.get("secure"):
                    item["secure"] = True
                ss = c.get("sameSite")
                if ss in ("Strict", "Lax", "None"):
                    item["sameSite"] = ss
                norm.append(item)

            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, f"{nick}_session.json")
            payload = {
                "account_id": nick,
                "c_user": c_user,
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "saved_at_ts": time.time(),
                "cookie_count": len(norm),
                "cookies": norm,
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)

            # Bản legacy
            with open(os.path.join(BASE_DIR, f"{nick}_cookies.json"), "w", encoding="utf-8") as f:
                json.dump(norm, f, ensure_ascii=False, indent=2)

            print(f"   💾 Đã lưu: {out_path}")
            return True

    except Exception as e:
        print(f"   ❌ Lỗi: {e}")
        return False
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


def upload(out_dir: str, vps: str, remote_dir: str):
    print(f"\n⬆️  Upload lên VPS {vps}:{remote_dir} ...")
    files = [os.path.join(out_dir, f) for f in os.listdir(out_dir) if f.endswith("_session.json")]
    if not files:
        print("   ⚠️ Không có file nào để upload")
        return
    r = subprocess.run(
        ["scp", "-o", "StrictHostKeyChecking=no"] + files + [f"{vps}:{remote_dir}/"],
        check=False,
    )
    if r.returncode == 0:
        print("   ✅ Upload thành công!")
    else:
        print("   ❌ Upload thất bại (có thể cần nhập mật khẩu SSH)")


def accept_actual(nicks):
    """Cập nhật UID khai báo theo UID thực tế đọc được từ profile qua transaction an toàn"""
    from multi_account_manager import modify_accounts_config
    nicks_actual = {}
    for nick in nicks:
        p = os.path.join("/tmp/tyrabisa_sessions", f"{nick}_session.json")
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            actual = str(d.get("c_user", "")).strip()
            if actual:
                nicks_actual[nick] = actual
        except Exception:
            pass

    if not nicks_actual:
        print("  ℹ️  Không có thay đổi UID")
        return

    def _updater(accounts):
        changed = False
        for nick, actual in nicks_actual.items():
            for a in accounts:
                if a.get("id") == nick and actual and a.get("c_user") != actual:
                    print(f"  🔄 {nick.upper()}: {a.get('c_user') or '(trống)'} → {actual}")
                    a["c_user"] = actual
                    changed = True
                    break
        return accounts if changed else None

    res = modify_accounts_config(_updater)
    if res is not None:
        print("  💾 Đã lưu accounts_config.json qua modify_accounts_config")
    else:
        print("  ℹ️  Không có thay đổi UID")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--nick", action="append", default=[])
    ap.add_argument("--out", default="/tmp/tyrabisa_sessions")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--accept-actual", action="store_true")
    ap.add_argument("--vps", default="root@165.101.46.97")
    ap.add_argument("--remote-dir", default="/root/tyrabisa/session_cache")
    args = ap.parse_args()

    nicks = args.nick or ["nick1", "nick2", "nick3"]

    print("=" * 68)
    print("📤 XUẤT PHIÊN ĐĂNG NHẬP TỪ MÁY LOCAL → VPS")
    print("   Giải pháp Arkose CAPTCHA: chỉ đăng nhập tay 1 lần từ IP sạch")
    print("=" * 68)

    results = {}
    for n in nicks:
        results[n] = asyncio.run(export(n, args.out))

    if args.accept_actual:
        accept_actual(nicks)

    if args.upload and any(results.values()):
        upload(args.out, args.vps, args.remote_dir)

    print()
    print("=" * 68)
    ok = sum(1 for v in results.values() if v)
    print(f"📊 KẾT QUẢ: {ok}/{len(nicks)} nick đã xuất phiên thành công")
    if ok < len(nicks):
        print()
        print("⚠️  Các nick chưa có phiên cần đăng nhập tay:")
        print("   .venv/bin/python3 launch_chrome_login.py")
        print("   (mở cửa sổ Chrome thật → đăng nhập tay → đóng cửa sổ → chạy lại export)")
    print("=" * 68)
