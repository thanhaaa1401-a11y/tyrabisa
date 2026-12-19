#!/usr/bin/env python3
"""
auto_login.py - Đăng nhập tự động cho 1 nick, chạy trên MÁY THẬT (có mạng + GUI).

Nguyên tắc:
  - Dùng Chrome thật (channel="chrome") với persistent profile của nick.
  - GIỮ NGUYÊN cookie thiết bị (wd/datr/sb/fr) của profile -> không bị Facebook
    phát hiện "clone thiết bị" như khi nạp cookie từ máy khác.
  - Tự động điền form đăng nhập, tự sinh mã TOTP 6 số từ 2FA Secret Key.
  - Nếu Facebook yêu cầu duyệt qua điện thoại -> bấm "Thử cách khác" ->
    "Ứng dụng xác thực" (Authentication app) để chuyển sang nhập TOTP.
  - Nếu gặp CAPTCHA -> dừng lại, yêu cầu người dùng xử lý thủ công
    (đề nghị dùng 4G hotspot để đổi IP).
  - Sau khi đăng nhập thành công -> lưu cookie vào session_cache/ + file legacy,
    rồi đồng bộ lên VPS (trừ khi --no-push).

Cách dùng:
    python3 auto_login.py nick2
    python3 auto_login.py nick2 --no-push
    python3 auto_login.py nick2 --headless
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from playwright.async_api import async_playwright  # noqa: E402

from multi_account_manager import (  # noqa: E402
    clean_singleton_lock_for_dir,
    get_account_credentials,
    get_account_profile_path,
    get_totp_code,
    load_accounts_config,
)

CHROME_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-features=ProfilePicker,Translate",
    "--disable-blink-features=AutomationControlled",
    "--disable-notifications",
    "--disable-session-crashed-bubble",
    "--disable-infobars",
]

# Ngưỡng coi là đã đăng nhập thành công
LOGIN_URL_MARKERS = ("login", "checkpoint", "two_step", "recover", "password/reset")


def log(msg: str) -> None:
    print(msg, flush=True)


def expected_uid(account_id: str) -> str:
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    return str(acc.get("c_user") or "")


def otp_candidates(account_id: str) -> List[str]:
    """Các secret 2FA có thể thử (ưu tiên secret của chính nick)."""
    creds = get_account_credentials(account_id)
    out: List[str] = []
    own = (creds.get("two_factor_secret") or "").strip()
    if own:
        out.append(own)
    try:
        for a in load_accounts_config():
            s = (a.get("two_factor_secret") or "").strip()
            if s and s not in out:
                out.append(s)
    except Exception:
        pass
    return out


async def _fill_login_form(page, account_id: str) -> bool:
    """Điền email + mật khẩu. Trả True nếu đã submit."""
    creds = get_account_credentials(account_id)
    fb_acc = (creds.get("fb_account") or "").strip()
    fb_pwd = (creds.get("fb_password") or "").strip()

    email_sel = (
        "input[name='username'], input[name='email'], "
        "input[autocomplete='username'], input[type='text']"
    )
    try:
        email_input = page.locator(email_sel).first
        await email_input.wait_for(state="visible", timeout=12000)
    except Exception:
        log("   ⚠️ Không thấy ô nhập tài khoản (có thể đã đăng nhập hoặc bị chặn).")
        return False

    # Xoá sẵn nội dung để tránh ghép chuỗi
    try:
        await email_input.click()
        await email_input.fill("")
    except Exception:
        pass
    await email_input.type(fb_acc, delay=40)

    try:
        pwd_input = page.locator("input[name='pass'], input[type='password']").first
        await pwd_input.wait_for(state="visible", timeout=6000)
        await pwd_input.click()
        await pwd_input.fill("")
        await pwd_input.type(fb_pwd, delay=40)
    except Exception:
        log("   ⚠️ Không thấy ô mật khẩu.")
        return False

    log(f"   ✍️  Đã điền tài khoản: {fb_acc}")

    # Bấm nút đăng nhập
    for sel in (
        "button[name='login']",
        "div[role='button']:has-text('Đăng nhập')",
        "button:has-text('Đăng nhập')",
        "button:has-text('Log In')",
        "div[role='button']:has-text('Log In')",
    ):
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click()
                log("   ➡️  Đã bấm Đăng nhập.")
                return True
        except Exception:
            continue

    try:
        await page.keyboard.press("Enter")
        log("   ➡️  Đã nhấn Enter để đăng nhập.")
        return True
    except Exception:
        return False


async def _switch_to_totp(page) -> None:
    """
    Facebook mặc định yêu cầu duyệt qua điện thoại.
    Bấm "Thử cách khác" -> "Ứng dụng xác thực" để chuyển sang nhập TOTP 6 số.
    """
    try:
        btn = page.locator(
            "div[role='button']:has-text('Thử cách khác'), "
            "a:has-text('Thử cách khác'), "
            "button:has-text('Thử cách khác'), "
            "div[role='button']:has-text('Try another way'), "
            "a:has-text('Try another way')"
        ).first
        if await btn.is_visible(timeout=2500):
            await btn.click()
            log("   🔀 Bấm 'Thử cách khác'.")
            await page.wait_for_timeout(1800)
    except Exception:
        pass

    for sel in (
        "div[role='radio']:has-text('Ứng dụng xác thực')",
        "div:has-text('Ứng dụng xác thực')",
        "span:has-text('Ứng dụng xác thực')",
        "div[role='radio']:has-text('Authentication app')",
        "div:has-text('Authentication app')",
        "span:has-text('Authentication app')",
        "div:has-text('Authenticator')",
        "span:has-text('Authenticator')",
    ):
        try:
            opt = page.locator(sel).first
            if await opt.is_visible(timeout=1800):
                await opt.click()
                log("   🔀 Chọn 'Ứng dụng xác thực' (TOTP).")
                await page.wait_for_timeout(1500)
                break
        except Exception:
            continue

    # Bấm "Tiếp tục" nếu có
    for sel in (
        "div[role='button']:has-text('Tiếp tục')",
        "button:has-text('Tiếp tục')",
        "div[role='button']:has-text('Continue')",
        "button:has-text('Continue')",
    ):
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click()
                await page.wait_for_timeout(1800)
                break
        except Exception:
            continue


async def _submit_totp(page, account_id: str) -> bool:
    """Nhập mã TOTP 6 số. Thử lần lượt các secret có sẵn."""
    await _switch_to_totp(page)

    # Ô nhập mã: ưu tiên input[name='approvals_code'] (mã 2FA từ app)
    selectors = [
        "input[name='approvals_code']",
        "input[autocomplete='one-time-code']",
        "input[name='code']",
        "input[inputmode='numeric'][type='text']",
        "input[type='text']",
    ]
    code_input = None
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=3000):
                code_input = loc
                break
        except Exception:
            continue

    if code_input is None:
        log("   ⚠️ Không tìm thấy ô nhập mã 2FA.")
        return False

    for sec in otp_candidates(account_id):
        code = get_totp_code(sec)
        if not code:
            continue
        try:
            await code_input.click()
            await code_input.fill("")
        except Exception:
            pass
        await code_input.type(code, delay=60)
        log(f"   🔑 Đã nhập mã 2FA: {code} (secret {sec[:8]}...)")

        # Bấm nút xác nhận / Enter
        submitted = False
        for sel in (
            "div[role='button']:has-text('Tiếp tục')",
            "button:has-text('Tiếp tục')",
            "div[role='button']:has-text('Continue')",
            "button:has-text('Continue')",
            "div[role='button']:has-text('Xác nhận')",
            "button:has-text('Xác nhận')",
        ):
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1500):
                    await btn.click()
                    submitted = True
                    break
            except Exception:
                continue
        if not submitted:
            try:
                await page.keyboard.press("Enter")
            except Exception:
                pass

        await page.wait_for_timeout(4000)
        if await _is_logged_in(page):
            return True
        log("   ⚠️ Mã bị từ chối, thử secret khác...")
        # Quay lại màn hình nhập mã (nếu có nút quay lại)
        try:
            back = page.locator(
                "div[role='button']:has-text('Quay lại'), a:has-text('Quay lại'), "
                "div[role='button']:has-text('Back'), a:has-text('Back')"
            ).first
            if await back.is_visible(timeout=1500):
                await back.click()
                await page.wait_for_timeout(1200)
        except Exception:
            pass
        code_input = None
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if await loc.is_visible(timeout=2500):
                    code_input = loc
                    break
            except Exception:
                continue
        if code_input is None:
            return False

    return False


async def _is_logged_in(page) -> bool:
    """Kiểm tra đang ở trang chủ FB (không phải màn hình login/checkpoint)."""
    url = (page.url or "").lower()
    if any(m in url for m in LOGIN_URL_MARKERS):
        # Trừ khi đã ở trang chủ nhưng URL vẫn chứa 'login' -> kiểm tra thêm DOM
        pass
    try:
        # Trang chủ có thanh tìm kiếm hoặc feed
        n = await page.locator(
            "div[role='feed'], input[placeholder*='Tìm kiếm'], input[placeholder*='Search'], "
            "div[aria-label*='Trang cá nhân'], div[aria-label*='Your profile'], "
            "div[aria-label*='Trang chủ'], div[aria-label*='Home']"
        ).count()
        if n > 0:
            return True
    except Exception:
        pass
    return False


async def _detect_captcha(page) -> bool:
    try:
        html = (await page.content())[:200000].lower()
    except Exception:
        return False
    return (
        "arkose" in html
        or "captcha" in html
        or "recaptcha" in html
        or "checkpoint_challenge" in html
        or "bị chặn" in html
        or "tạm thời không khả dụng" in html
    )


async def save_session(account_id: str, ctx) -> bool:
    """Lưu cookie phiên vào session_cache/ + file legacy."""
    cookies = await ctx.cookies()
    fb_cookies = [
        c for c in cookies
        if "facebook.com" in (c.get("domain") or "") and c.get("name") in ("c_user", "xs", "datr", "wd", "sb", "fr")
    ]
    if not fb_cookies:
        log("   ⚠️ Không có cookie Facebook nào để lưu.")
        return False

    c_user = next((c.get("value") for c in fb_cookies if c.get("name") == "c_user"), "")
    xs = next((c.get("value") for c in fb_cookies if c.get("name") == "xs"), "")
    if not c_user or not xs:
        log(f"   ⚠️ Thiếu cookie xác thực (c_user={bool(c_user)}, xs={bool(xs)}).")
        return False

    exp = expected_uid(account_id)
    if exp and c_user != exp:
        log(f"   ❌ UID không khớp: nhận được {c_user}, cần {exp}. KHÔNG lưu (tránh nhầm nick).")
        return False

    # Dùng session_manager.save_session() để định dạng cache nhất quán với
    # phần còn lại của hệ thống (saved_at_ts, filter domain, file legacy).
    from session_manager import save_session as sm_save_session

    if not sm_save_session(account_id, fb_cookies, c_user):
        log("   ⚠️ session_manager.save_session() thất bại.")
        return False

    log(f"   💾 Đã lưu phiên (UID {c_user}) vào session_cache/ + {account_id}_cookies.json")
    return True


async def run(account_id: str, headless: bool, push: bool, timeout: int) -> int:
    creds = get_account_credentials(account_id)
    fb_acc = (creds.get("fb_account") or "").strip()
    profile_dir = get_account_profile_path(account_id)

    log("")
    log("=" * 68)
    log(f"🔐 ĐĂNG NHẬP TỰ ĐỘNG - {account_id.upper()}")
    log("=" * 68)
    log(f"   Tài khoản : {fb_acc}")
    log(f"   Profile   : {profile_dir}")
    log(f"   UID cần   : {expected_uid(account_id) or '(chưa biết)'}")

    secrets = otp_candidates(account_id)
    if secrets:
        log(f"   Mã 2FA hiện tại: {get_totp_code(secrets[0])}  (secret {secrets[0][:8]}...)")
    else:
        log("   ⚠️ Chưa có 2FA Secret Key cho nick này.")

    # Chặn an toàn: không thử đăng nhập nếu đã vượt trần lần thử trong 24h
    # (tránh kích hoạt checkpoint/khoá tài khoản).
    try:
        from session_manager import can_attempt_login, record_login_attempt

        allowed, reason = can_attempt_login(account_id)
        if not allowed:
            log("")
            log(f"🛑 DỪNG: {reason}")
            return 3
        attempts = record_login_attempt(account_id)
        log(f"   Lần thử đăng nhập thứ {attempts} trong 24h.")
    except Exception as e:
        log(f"   ℹ️ Bỏ qua login guard ({e}).")

    os.makedirs(profile_dir, exist_ok=True)
    clean_singleton_lock_for_dir(profile_dir)

    p = None
    ctx = None
    try:
        p = await async_playwright().start()
        kwargs = {
            "user_data_dir": profile_dir,
            "channel": "chrome",
            "headless": headless,
            "args": CHROME_ARGS,
            "ignore_default_args": ["--enable-automation"],
            "viewport": {"width": 1440, "height": 900},
            "locale": "vi-VN",
        }
        try:
            ctx = await p.chromium.launch_persistent_context(**kwargs)
        except Exception as ex:
            log(f"   ℹ️ Không dùng được kênh Chrome ({str(ex)[:80]}), thử Chromium mặc định...")
            kwargs.pop("channel", None)
            ctx = await p.chromium.launch_persistent_context(**kwargs)

        try:
            await ctx.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
        except Exception:
            pass

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        log("🌐 Đang mở trang đăng nhập Facebook...")
        await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)

        # Nếu đã đăng nhập sẵn
        if await _is_logged_in(page):
            log("✅ Phiên đã đăng nhập sẵn (không cần nhập form).")
        else:
            log("📝 Đang điền form đăng nhập...")
            ok = await _fill_login_form(page, account_id)
            if ok:
                await page.wait_for_timeout(5000)

                # Vòng lặp xử lý 2FA / checkpoint
                deadline = time.time() + timeout
                handled_totp = False
                while time.time() < deadline:
                    if await _is_logged_in(page):
                        break

                    if await _detect_captcha(page):
                        log("")
                        log("🛑 PHÁT HIỆN CAPTCHA / BLOCK.")
                        log("   👉 Hãy xử lý thủ công trong cửa sổ Chrome đang mở,")
                        log("       hoặc đổi sang 4G hotspot rồi chạy lại lệnh này.")
                        log("   ⏳ Script đang chờ bạn (tối đa 5 phút)...")
                        await page.wait_for_timeout(300000)
                        break

                    url_low = (page.url or "").lower()
                    needs_totp = any(
                        k in url_low
                        for k in ("two_step", "two-factor", "approvals", "checkpoint")
                    )
                    if needs_totp or not handled_totp:
                        if await _submit_totp(page, account_id):
                            handled_totp = True
                            await page.wait_for_timeout(3000)
                            if await _is_logged_in(page):
                                break
                            continue
                        handled_totp = True

                    # Có thể Facebook yêu cầu duyệt thiết bị -> thử "Thử cách khác"
                    await _switch_to_totp(page)
                    await page.wait_for_timeout(2500)
                    if await _is_logged_in(page):
                        break
                    await page.wait_for_timeout(2000)

        if await _is_logged_in(page):
            log("")
            log("🎉 ĐĂNG NHẬP THÀNH CÔNG!")
            log(f"   URL: {page.url}")
            await save_session(account_id, ctx)

            if push:
                log("")
                log("📤 Đồng bộ cookie lên VPS...")
                try:
                    import subprocess
                    r = subprocess.run(
                        [os.path.join(BASE_DIR, "sync_cookies_to_vps.sh")],
                        cwd=BASE_DIR, capture_output=True, text=True, timeout=180,
                    )
                    log((r.stdout or "")[-800:] or "   (không có output)")
                    if r.returncode != 0:
                        log(f"   ⚠️ Sync thất bại (rc={r.returncode}): {(r.stderr or '')[-300:]}")
                    else:
                        log("   ✅ Đã sync lên VPS.")
                except Exception as e:
                    log(f"   ⚠️ Lỗi khi sync VPS: {e}")

            # Giữ cửa sổ thêm chút để người dùng kiểm tra
            log("")
            log("⏳ Giữ cửa sổ Chrome thêm 5 giây rồi đóng...")
            await page.wait_for_timeout(5000)
            return 0

        log("")
        log("❌ ĐĂNG NHẬP KHÔNG THÀNH CÔNG.")
        log(f"   URL cuối: {page.url}")
        log("   Cửa sổ Chrome vẫn mở - hãy xử lý thủ công rồi đóng.")
        try:
            await page.wait_for_timeout(120000)
        except Exception:
            pass
        return 1

    finally:
        try:
            if ctx:
                await ctx.close()
        except Exception:
            pass
        try:
            if p:
                await p.stop()
        except Exception:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Đăng nhập tự động cho 1 nick")
    ap.add_argument("account_id", help="nick1 | nick2 | nick3")
    ap.add_argument("--no-push", action="store_true", help="Không đồng bộ lên VPS")
    ap.add_argument("--headless", action="store_true", help="Chạy ẩn (không mở cửa sổ)")
    ap.add_argument("--timeout", type=int, default=600, help="Giới hạn thời gian chờ (giây)")
    args = ap.parse_args()

    valid = {a.get("id") for a in load_accounts_config()}
    if args.account_id not in valid:
        log(f"❌ Nick không hợp lệ: {args.account_id}. Chọn trong {sorted(valid)}")
        return 2

    return asyncio.run(
        run(args.account_id, headless=args.headless, push=not args.no_push, timeout=args.timeout)
    )


if __name__ == "__main__":
    sys.exit(main())
