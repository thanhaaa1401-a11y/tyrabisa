#!/usr/bin/env python3
"""
Đăng nhập Facebook tự động cho 1 nick và lưu phiên vào Session Keeper.

Dùng khi phiên cache bị mất/lẫn: nick1, nick3 cần đăng nhập lại bằng đúng
tài khoản của mình (email + mật khẩu + 2FA TOTP).

Cách chạy trên VPS:
    .venv/bin/python3 login_account.py nick1
    .venv/bin/python3 login_account.py nick1 nick3
"""

import asyncio
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from playwright.async_api import async_playwright

from session_manager import save_session, clear_session, get_session_info
from multi_account_manager import (
    load_accounts_config,
    get_account_profile_path,
    modify_accounts_config,
    get_totp_code,
)
from bot_engine import COMMON_CHROME_ARGS, get_safari_facebook_cookies


async def login_account(pw, account_id: str):
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), None)
    if not acc:
        print(f"❌ Không tìm thấy tài khoản '{account_id}'")
        return False

    fb_acc = (acc.get("fb_account") or "").strip()
    fb_pwd = (acc.get("fb_password") or "").strip()
    totp_secret = (acc.get("two_factor_secret") or "").strip()

    if not fb_acc or not fb_pwd:
        print(f"❌ {account_id.upper()}: thiếu email hoặc mật khẩu trong accounts_config.json")
        return False

    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)

    print(f"\n🔐 ĐĂNG NHẬP {account_id.upper()} - {acc.get('name', '')}")
    print(f"   Email: {fb_acc[:8]}***@***")
    print(f"   Profile: {profile_dir}")

    ctx = None
    try:
        launch_kw = dict(user_data_dir=profile_dir, headless=True, args=COMMON_CHROME_ARGS)
        try:
            ctx = await pw.chromium.launch_persistent_context(channel="chrome", **launch_kw)
        except Exception:
            ctx = await pw.chromium.launch_persistent_context(**launch_kw)

        try:
            await ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        except Exception:
            pass

        page = await ctx.new_page()
        await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=40000)
        await page.wait_for_timeout(2500)

        # Cookie banner
        try:
            btn = page.locator("button:has-text('Cho phép tất cả cookie'), button:has-text('Allow all cookies')").first
            if await btn.is_visible(timeout=1500):
                await btn.click()
                await page.wait_for_timeout(500)
        except Exception:
            pass

        # --- Bước 1: email + mật khẩu ---
        email_field = page.locator("input[name='email'], input[id='email'], input[type='text'], input[type='email']").first
        await email_field.wait_for(state="visible", timeout=15000)
        await email_field.fill("")
        await email_field.fill(fb_acc)
        await page.wait_for_timeout(400)

        pass_field = page.locator("input[name='pass'], input[id='pass'], input[type='password']").first
        await pass_field.wait_for(state="visible", timeout=15000)
        await pass_field.fill("")
        await pass_field.fill(fb_pwd)
        await page.wait_for_timeout(400)

        try:
            await pass_field.press("Enter")
        except Exception:
            submit = page.locator("input[type='submit'], button[type='submit'], button[name='login']").first
            if await submit.is_visible():
                await submit.click()
        print("   🚀 Đã gửi thông tin đăng nhập, chờ Facebook xác thực...")
        await page.wait_for_timeout(5000)

        # --- Bước 2: 2FA nếu có ---
        if await page.locator("input[name='approvals_code'], input[name='code'], input[id='approvals_code']").count() > 0:
            if not totp_secret:
                print("   ❌ Yêu cầu 2FA nhưng chưa có 'two_factor_secret'")
                return False
            code = get_totp_code(totp_secret)
            print(f"   🔐 Phát hiện 2FA - sinh mã OTP: {code}")
            code_field = page.locator("input[name='approvals_code'], input[name='code'], input[id='approvals_code']").first
            await code_field.wait_for(state="visible", timeout=12000)
            await code_field.fill(code)
            await page.wait_for_timeout(300)
            try:
                await code_field.press("Enter")
            except Exception:
                pass
            await page.wait_for_timeout(5000)

        # --- Bước 3: xác nhận ---
        for _ in range(10):
            url = page.url.lower()
            if not any(k in url for k in ["login", "checkpoint", "two_step", "recover"]):
                break
            await page.wait_for_timeout(1500)

        await page.wait_for_timeout(2000)
        url = page.url.lower()
        cookies = await ctx.cookies("https://www.facebook.com")
        names = {c.get("name") for c in cookies}
        c_user = next((str(c.get("value", "")) for c in cookies if c.get("name") == "c_user"), "")

        if "c_user" not in names:
            print(f"   ❌ Đăng nhập thất bại. URL hiện tại: {url[:70]}")
            print(f"      Title: {(await page.title())[:70]}")
            try:
                await page.screenshot(path=os.path.join(BASE_DIR, "logs", "debug", f"login_fail_{account_id}.png"))
                print("      (Đã lưu ảnh chụp lỗi)")
            except Exception:
                pass
            return False

        if any(k in url for k in ["checkpoint", "two_step", "recover"]):
            print(f"   ⚠️  Facebook yêu cầu xác minh thêm (checkpoint). Cần bạn xử lý thủ công.")
            try:
                await page.screenshot(path=os.path.join(BASE_DIR, "logs", "debug", f"login_checkpoint_{account_id}.png"))
            except Exception:
                pass
            return False

        # --- Bước 4: lưu phiên ---
        all_cookies = await ctx.cookies()
        save_session(account_id, all_cookies, c_user=c_user)

        # Cập nhật UID khai báo an toàn qua transaction
        def _updater_login(accounts):
            for a in accounts:
                if a.get("id") == account_id:
                    expected = str(a.get("c_user") or "").strip()
                    c_user_str = str(c_user or "").strip()
                    if expected and c_user_str and expected != c_user_str:
                        a["status"] = "needs_check"
                        a["status_label"] = f"Cần kiểm tra: UID không khớp ({c_user_str} != {expected})"
                        a["is_logged_in"] = False
                        print(f"   🚨 UID {c_user_str} không khớp với UID cấu hình {expected} của {account_id.upper()}! Đánh dấu needs_check.")
                        return accounts
                    a["c_user"] = c_user_str
                    a["status"] = "ready"
                    a["status_label"] = f"Đã đăng nhập (UID: {c_user_str})"
                    a["is_logged_in"] = True
                    break
            return accounts
        modify_accounts_config(_updater_login)

        # Ghi cả file legacy
        try:
            with open(os.path.join(BASE_DIR, f"{account_id}_cookies.json"), "w", encoding="utf-8") as f:
                import json as _json
                _json.dump(all_cookies, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        print(f"   ✅ ĐĂNG NHẬP THÀNH CÔNG! UID: {c_user} | {len(all_cookies)} cookie đã lưu")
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


async def main():
    targets = sys.argv[1:] or ["nick1"]
    print("=" * 62)
    print("🔐 ĐĂNG NHẬP TỰ ĐỘNG & LƯU PHIÊN")
    print("=" * 62)

    async with async_playwright() as pw:
        results = {}
        for t in targets:
            results[t] = await login_account(pw, t)

    print("\n" + "=" * 62)
    print("📊 KẾT QUẢ:")
    for t, ok in results.items():
        info = get_session_info(t)
        state = "🟢 OK" if ok else "🔴 THẤT BẠI"
        print(f"  {t.upper():8s} {state}  UID={info.get('c_user') or '-'}  cookie={info.get('cookie_count', 0)}")
    print("=" * 62)


if __name__ == "__main__":
    asyncio.run(main())
