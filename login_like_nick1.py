#!/usr/bin/env python3
"""
login_like_nick1.py - Đăng nhập nick2 theo ĐÚNG cách của nick1.

Cách của nick1 (đã chứng minh hoạt động):
  1. Chrome thật + persistent profile RIÊNG của nick (giữ cookie thiết bị wd/datr/sb/fr)
  2. Tự điền form email + mật khẩu
  3. Ở màn hình 2FA:
       - nếu có ô 6 số          -> tự sinh TOTP từ 2FA Secret Key rồi nhập
       - nếu là "duyệt thiết bị" -> bấm "Ghi nhớ trình duyệt" (remember_browser)
  4. Facebook tự sinh c_user + xs (hạn ~364 ngày)
  5. Lưu cookie vào session_cache/ + file legacy, rồi sync lên VPS

KHÁC BIỆT so với nick1 (đây là phần cải tiến):
  - Tự bấm nút "Ghi nhớ trình duyệt" thay vì bắt bạn bấm tay
  - Tự sinh và nhập mã TOTP 6 số nếu màn hình có ô nhập
  - Tự bấm "Thử cách khác" -> "Ứng dụng xác thực" nếu đang mặc định duyệt thiết bị
  - Chỉ dừng hỏi bạn khi thật sự không tự xử lý được (Arkose CAPTCHA)

Cách dùng (chạy NGOÀI sandbox, trên máy thật):
    python3 login_like_nick1.py nick2
    python3 login_like_nick1.py nick2 --no-push
    python3 login_like_nick1.py nick2 --no-push --headless
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import os
import subprocess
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

LOGIN_MARKERS = ("login", "checkpoint", "two_step", "two_factor", "recover", "password/reset")


def log(msg: str) -> None:
    print(msg, flush=True)


def expected_uid(account_id: str) -> str:
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    return str(acc.get("c_user") or "")


def otp_candidates(account_id: str) -> List[str]:
    """Secret 2FA: ưu tiên secret của chính nick, sau đó thử các secret còn lại."""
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


# ---------------------------------------------------------------- detect

async def is_logged_in(page) -> bool:
    """Đã vào được trang chủ Facebook chưa?"""
    url = (page.url or "").lower()
    if any(m in url for m in LOGIN_MARKERS):
        # Vẫn có thể đã vào (đường dẫn /login vẫn đôi khi xuất hiện) -> kiểm tra DOM
        pass
    try:
        n = await page.locator(
            "div[role='feed'], input[placeholder*='Tìm kiếm'], input[placeholder*='Search'], "
            "div[aria-label*='Trang cá nhân'], div[aria-label*='Your profile'], "
            "div[aria-label*='Trang chủ'], div[aria-label*='Home'], "
            "div[role='navigation'], svg[aria-label*='Facebook']"
        ).count()
        if n > 0:
            return True
    except Exception:
        pass
    return False


async def detect_captcha(page) -> bool:
    try:
        html = (await page.content())[:300000].lower()
    except Exception:
        return False
    return (
        "arkose" in html
        or "captcha" in html
        or "recaptcha" in html
        or "funcaptcha" in html
    )


async def detect_device_approval(page) -> bool:
    """
    Màn hình "Đăng nhập ở đây" / "Log in here" - Facebook yêu cầu duyệt từ app
    trên điện thoại (mã 2 chữ số + QR code).

    KHÔNG tự động hoá được: cần người dùng mở app Facebook và bấm duyệt.
    """
    url = (page.url or "").lower()
    if "two_step_verification/two_factor" in url or "checkpoint" in url:
        try:
            html = (await page.content())[:300000]
        except Exception:
            html = ""
        low = html.lower()
        # Dấu hiệu màn hình duyệt thiết bị
        if "đăng nhập ở đây" in low or "log in here" in low:
            return True
        if "qr_code" in low or "qrcode" in low:
            return True
        if "duyệt" in low and "thiết bị" in low:
            return True
        # "Đang chờ phê duyệt" / "Waiting for approval"
        if "đang chờ phê duyệt" in low or "waiting for approval" in low:
            return True
    return False


async def extract_approval_code(page) -> str:
    """Lấy mã 2 chữ số Facebook hiển thị (vd: '57') để người dùng nhập nhanh."""
    try:
        text = await page.evaluate(
            "() => document.body.innerText"
        )
    except Exception:
        return ""
    import re
    # Mã 2 chữ số thường đứng riêng, hoặc sau dấu ':'
    m = re.search(r"(?:mã|code)\s*[:：]?\s*([A-Z0-9]{2})\b", text, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return ""


async def find_otp_input(page):
    """
    Tìm ô nhập mã 2FA 6 số.

    CHỈ dùng selector đặc biệt (approvals_code / one-time-code / code /
    inputmode=numeric / tel / number). TUYỆT ĐỐI không dùng fallback
    `input[type='text']` vì màn hình đăng nhập cũng có ô text (ô email) ->
    sẽ điền nhầm mã 2FA vào ô tài khoản.
    """
    selectors = [
        "input[name='approvals_code']",
        "input[id='approvals_code']",
        "input[autocomplete='one-time-code']",
        "input[name='code']",
        "input[inputmode='numeric']",
        "input[type='tel']",
        "input[type='number']",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=2000):
                # Bỏ qua nếu đang chứa email (không phải ô mã)
                try:
                    val = (await loc.input_value() or "").strip()
                    if "@" in val:
                        continue
                except Exception:
                    pass
                return loc
        except Exception:
            continue
    return None


# ---------------------------------------------------------------- actions

async def fill_login_form(page, account_id: str) -> bool:
    """Điền email + mật khẩu, bấm nút Đăng nhập."""
    creds = get_account_credentials(account_id)
    fb_acc = (creds.get("fb_account") or "").strip()
    fb_pwd = (creds.get("fb_password") or "").strip()

    email_sel = (
        "input[name='username'], input[name='email'], input[id='email'], "
        "input[autocomplete='username'], input[type='text']"
    )
    try:
        email_input = page.locator(email_sel).first
        await email_input.wait_for(state="visible", timeout=15000)
    except Exception:
        log("   ⚠️ Không thấy ô nhập tài khoản.")
        return False

    try:
        await email_input.click()
        await email_input.fill("")
    except Exception:
        pass
    await email_input.type(fb_acc, delay=45)
    log(f"   ✍️  Đã điền tài khoản: {fb_acc}")

    try:
        pwd_input = page.locator("input[name='pass'], input[type='password']").first
        await pwd_input.wait_for(state="visible", timeout=8000)
        await pwd_input.click()
        await pwd_input.fill("")
        await pwd_input.type(fb_pwd, delay=45)
    except Exception:
        log("   ⚠️ Không thấy ô mật khẩu.")
        return False

    for sel in (
        "button[name='login']",
        "div[role='button']:has-text('Đăng nhập')",
        "button:has-text('Đăng nhập')",
        "div[role='button']:has-text('Log In')",
        "button:has-text('Log In')",
    ):
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1800):
                await btn.click()
                log("   ➡️  Đã bấm Đăng nhập.")
                return True
        except Exception:
            continue

    try:
        await page.keyboard.press("Enter")
        log("   ➡️  Đã nhấn Enter.")
        return True
    except Exception:
        return False


async def click_remember_browser(page) -> bool:
    """
    ★ Bước then chốt của nick1: bấm "Lưu trình duyệt / Ghi nhớ trình duyệt"
    để thoát màn hình 2FA và Facebook cấp c_user + xs hạn dài.

    Selector lấy từ bot_engine.py / cookie_bridge.py (đã chạy thật, hiệu quả):
      input[value='save_device'], label 'Lưu trình duyệt' / 'Save browser' /
      'Tin cậy thiết bị' / 'Trust this device'
    Bổ sung thêm biến thể 'Ghi nhớ trình duyệt' / 'Remember browser'.
    """
    # Nút radio "Lưu trình duyệt" - dùng đúng selector đã chạy thật
    try:
        radio = page.locator(
            "input[value='save_device'], label:has-text('Lưu trình duyệt'), "
            "label:has-text('Save browser'), label:has-text('Tin cậy thiết bị'), "
            "label:has-text('Trust this device')"
        ).first
        if await radio.is_visible(timeout=1500):
            await radio.click()
            log("   🔒 Đã bấm 'Lưu trình duyệt / Trust this device'.")
            await page.wait_for_timeout(3000)
            return True
    except Exception:
        pass

    # Checkbox "Ghi nhớ trình duyệt" (dạng checkbox ở giữa màn hình checkpoint)
    for sel in (
        "input[type='checkbox']:below(:text('Ghi nhớ trình duyệt'))",
        "div[role='checkbox']:has-text('Ghi nhớ trình duyệt')",
        "label:has-text('Ghi nhớ trình duyệt')",
        "span:has-text('Ghi nhớ trình duyệt')",
        "div[role='checkbox']:has-text('Remember browser')",
        "span:has-text('Remember browser')",
    ):
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=1500):
                await el.click()
                log("   🔒 Đã tick 'Ghi nhớ trình duyệt' (checkbox).")
                await page.wait_for_timeout(2000)
                return True
        except Exception:
            continue

    # Nút "Ghi nhớ trình duyệt" (remember_browser) - dạng button/link
    for sel in (
        "div[role='button']:has-text('Ghi nhớ trình duyệt')",
        "button:has-text('Ghi nhớ trình duyệt')",
        "label:has-text('Ghi nhớ trình duyệt')",
        "a:has-text('Ghi nhớ trình duyệt')",
        "div[role='button']:has-text('Remember browser')",
        "button:has-text('Remember browser')",
        "label:has-text('Remember browser')",
        "a:has-text('Remember browser')",
        "div[role='button']:has-text('Tin cậy thiết bị này')",
        "button:has-text('Tin cậy thiết bị này')",
    ):
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=2000):
                await el.click()
                log("   🔒 Đã bấm 'Ghi nhớ trình duyệt' (remember_browser).")
                await page.wait_for_timeout(3000)
                # Facebook thường hiện thêm nút "Tiếp tục" -> bấm để hoàn tất
                for cont_sel in (
                    "div[role='button']:has-text('Tiếp tục')",
                    "button:has-text('Tiếp tục')",
                    "div[role='button']:has-text('Continue')",
                    "button:has-text('Continue')",
                    "div[role='button']:has-text('Xác nhận')",
                    "button:has-text('Xác nhận')",
                ):
                    try:
                        cont = page.locator(cont_sel).first
                        if await cont.is_visible(timeout=1500):
                            await cont.click()
                            log("   ➡️  Đã bấm Tiếp tục/Xác nhận.")
                            await page.wait_for_timeout(2500)
                            break
                    except Exception:
                        continue
                return True
        except Exception:
            continue
    return False


async def switch_to_authenticator(page) -> bool:
    """
    'Thử cách khác' -> 'Ứng dụng xác thực' (chuyển từ duyệt thiết bị sang nhập TOTP).
    """
    clicked = False
    for sel in (
        "div[role='button']:has-text('Thử cách khác')",
        "a:has-text('Thử cách khác')",
        "button:has-text('Thử cách khác')",
        "span:has-text('Thử cách khác')",
        "div[role='button']:has-text('Try another way')",
        "a:has-text('Try another way')",
        "button:has-text('Try another way')",
    ):
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=2500):
                await el.click()
                clicked = True
                log("   🔀 Bấm 'Thử cách khác'.")
                await page.wait_for_timeout(2000)
                break
        except Exception:
            continue

    picked = False
    for sel in (
        "div[role='radio']:has-text('Ứng dụng xác thực')",
        "div:has-text('Ứng dụng xác thực')",
        "span:has-text('Ứng dụng xác thực')",
        "label:has-text('Ứng dụng xác thực')",
        "div[role='radio']:has-text('Authentication app')",
        "div:has-text('Authentication app')",
        "span:has-text('Authentication app')",
        "div:has-text('Authenticator')",
        "span:has-text('Authenticator')",
    ):
        try:
            el = page.locator(sel).first
            if await el.is_visible(timeout=2000):
                await el.click()
                picked = True
                log("   🔀 Chọn 'Ứng dụng xác thực' (TOTP).")
                await page.wait_for_timeout(1800)
                break
        except Exception:
            continue

    if picked:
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
                    await page.wait_for_timeout(2000)
                    break
            except Exception:
                continue

    return picked


async def submit_totp(page, account_id: str) -> bool:
    """Nhập mã TOTP 6 số (thử lần lượt các secret)."""
    code_input = await find_otp_input(page)
    if code_input is None:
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
        await code_input.type(code, delay=70)
        log(f"   🔑 Đã nhập mã 2FA: {code}  (secret {sec[:8]}...)")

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

        await page.wait_for_timeout(4500)
        if await is_logged_in(page):
            return True
        log("   ⚠️ Mã bị từ chối, thử secret khác...")

        # Quay lại màn hình nhập mã
        for sel in (
            "div[role='button']:has-text('Quay lại')",
            "a:has-text('Quay lại')",
            "div[role='button']:has-text('Back')",
            "a:has-text('Back')",
        ):
            try:
                back = page.locator(sel).first
                if await back.is_visible(timeout=1500):
                    await back.click()
                    await page.wait_for_timeout(1500)
                    break
            except Exception:
                continue
        code_input = await find_otp_input(page)
        if code_input is None:
            return False

    return False


# ---------------------------------------------------------------- save

async def save_session(account_id: str, ctx) -> bool:
    cookies = await ctx.cookies()
    fb = [
        c for c in cookies
        if "facebook.com" in (c.get("domain") or "")
        and c.get("name") in ("c_user", "xs", "datr", "wd", "sb", "fr", "ps_l", "ps_n", "locale")
    ]
    if not fb:
        log("   ⚠️ Không có cookie Facebook nào để lưu.")
        return False

    c_user = next((c.get("value") for c in fb if c.get("name") == "c_user"), "")
    xs = next((c.get("value") for c in fb if c.get("name") == "xs"), "")
    if not c_user or not xs:
        log(f"   ⚠️ Thiếu cookie xác thực (c_user={bool(c_user)}, xs={bool(xs)}).")
        return False

    exp = expected_uid(account_id)
    if exp and c_user != exp:
        log(f"   ❌ UID không khớp: nhận {c_user}, cần {exp}. KHÔNG lưu (tránh nhầm nick).")
        return False

    from session_manager import save_session as sm_save
    if not sm_save(account_id, fb, c_user):
        log("   ⚠️ session_manager.save_session() thất bại.")
        return False

    log(f"   💾 Đã lưu phiên (UID {c_user}) vào session_cache/ + {account_id}_cookies.json")
    return True


def sync_to_vps() -> None:
    script = os.path.join(BASE_DIR, "sync_cookies_to_vps.sh")
    if not os.path.exists(script):
        log("   ℹ️ Không có sync_cookies_to_vps.sh - bỏ qua sync VPS.")
        return
    try:
        r = subprocess.run(
            [script], cwd=BASE_DIR, capture_output=True, text=True, timeout=180,
        )
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        if out:
            log("   " + out[-600:].replace("\n", "\n   "))
        if r.returncode != 0:
            log(f"   ⚠️ Sync thất bại (rc={r.returncode}): {err[-300:]}")
        else:
            log("   ✅ Đã đồng bộ lên VPS.")
    except Exception as e:
        log(f"   ⚠️ Lỗi khi sync VPS: {e}")


# ---------------------------------------------------------------- main flow

async def run(account_id: str, headless: bool, push: bool, timeout: int, step: str = "all",
              no_2fa: bool = False) -> int:
    creds = get_account_credentials(account_id)
    fb_acc = (creds.get("fb_account") or "").strip()
    profile_dir = get_account_profile_path(account_id)

    log("")
    log("=" * 70)
    log(f"🔐 ĐĂNG NHẬP {account_id.upper()} - THEO CÁCH CỦA NICK1")
    log("=" * 70)
    log(f"   Tài khoản : {fb_acc}")
    log(f"   Profile   : {profile_dir}")
    log(f"   UID cần   : {expected_uid(account_id) or '(chưa biết)'}")

    secrets = otp_candidates(account_id)
    if secrets and not no_2fa:
        log(f"   Mã 2FA hiện tại: {get_totp_code(secrets[0])}  (secret {secrets[0][:8]}...)")
    elif no_2fa:
        log("   🔓 Tài khoản đã TẮT 2FA -> không cần mã xác thực.")

    # Chặn an toàn: tránh vượt trần lần thử đăng nhập -> kích hoạt checkpoint
    try:
        from session_manager import can_attempt_login, record_login_attempt
        allowed, reason = can_attempt_login(account_id)
        if not allowed:
            log("")
            log(f"🛑 DỪNG: {reason}")
            return 3
        n = record_login_attempt(account_id)
        log(f"   Lần thử đăng nhập thứ {n} trong 24h.")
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
            log(f"   ℹ️ Không dùng được kênh Chrome ({str(ex)[:70]}), thử Chromium mặc định...")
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
        await page.wait_for_timeout(3500)

        if await is_logged_in(page):
            log("✅ Phiên đã đăng nhập sẵn.")
        else:
            log("📝 Đang điền form đăng nhập...")

            # ---- BƯỚC 2: chỉ điền form, DỪNG trước khi submit (để người dùng xác nhận)
            if step == "2":
                creds_l = get_account_credentials(account_id)
                acc_l = (creds_l.get("fb_account") or "").strip()
                pwd_l = (creds_l.get("fb_password") or "").strip()
                try:
                    email_input = page.locator(
                        "input[name='username'], input[name='email'], input[id='email'], "
                        "input[autocomplete='username']"
                    ).first
                    await email_input.wait_for(state="visible", timeout=15000)
                    await email_input.click()
                    await email_input.fill("")
                    await email_input.type(acc_l, delay=45)
                    log(f"   ✍️  Đã điền tài khoản: {acc_l}")

                    pwd_input = page.locator("input[name='pass'], input[type='password']").first
                    await pwd_input.wait_for(state="visible", timeout=8000)
                    await pwd_input.click()
                    await pwd_input.fill("")
                    await pwd_input.type(pwd_l, delay=45)
                    log("   ✍️  Đã điền mật khẩu (ẩn).")
                except Exception as e:
                    log(f"   ❌ Không điền được form: {e}")

                log("")
                log("🛑 BƯỚC 2 DỪNG LẠI - hãy kiểm tra cửa sổ Chrome:")
                log("   • Tài khoản và mật khẩu đã đúng chưa?")
                log("   • Nếu đúng: bấm 'Đăng nhập' / nhấn Enter trong cửa sổ Chrome.")
                log("   • Sau đó quay lại đây và chạy bước tiếp theo.")
                log("")
                log("⏳ Giữ cửa sổ Chrome mở trong 30 phút...")
                try:
                    await page.wait_for_timeout(1800000)
                except Exception:
                    pass
                return 0

            if step == "3":
                # Không điền form - giả định bạn đã bấm "Đăng nhập" ở Bước 2
                pass
            elif not await fill_login_form(page, account_id):
                log("❌ Không điền được form.")
                return 1
            else:
                await page.wait_for_timeout(6000)

            deadline = time.time() + timeout
            totp_rounds = 0
            tried_switch = False

            # ---- BƯỚC 3: chỉ xử lý 2FA + Lưu trình duyệt (KHÔNG điền form lần nữa)
            if step == "3":
                log("   ⏩ Chế độ BƯỚC 3: chỉ xử lý màn hình 2FA.")
                log("      (Nếu vẫn đang ở màn hình đăng nhập, hãy bấm Đăng nhập tay trong Chrome.)")
                await page.wait_for_timeout(3000)

            # Nick đã TẮT 2FA -> không nhập mã, không tìm "Ứng dụng xác thực"
            if no_2fa:
                log("   ℹ️  Chế độ --no-2fa: bỏ qua toàn bộ bước xác thực 2 lớp.")
                log("      (vẫn bấm 'Lưu/Ghi nhớ trình duyệt' nếu Facebook hiển thị)")

            approval_notified = False
            while time.time() < deadline:
                if await is_logged_in(page):
                    break

                # Màn hình duyệt đăng nhập qua điện thoại -> cần người dùng duyệt
                if await detect_device_approval(page):
                    if not approval_notified:
                        code = await extract_approval_code(page)
                        log("")
                        log("📱 MÀN HÌNH 'ĐĂNG NHẬP Ở ĐÂY' - CẦN DUYỆT TỪ ĐIỆN THOẠI")
                        if code:
                            log(f"   Mã hiển thị: {code}")
                        log("   👉 Mở app Facebook trên điện thoại → kiểm tra thông báo")
                        log("      đăng nhập → bấm DUYỆT (Approve).")
                        log("   ℹ️  Nếu app không có thông báo, dùng 4G hotspot rồi chạy lại.")
                        approval_notified = True
                    await page.wait_for_timeout(3000)
                    continue

                if await detect_captcha(page):
                    log("")
                    log("🛑 PHÁT HIỆN ARKOSE CAPTCHA.")
                    log("   👉 Cửa sổ Chrome đang mở - hãy giải CAPTCHA tay trong cửa sổ đó.")
                    log("   ℹ️  Nếu lặp lại nhiều lần -> đổi sang 4G hotspot rồi chạy lại.")
                    log("   ⏳ Đang chờ bạn (tối đa 5 phút)...")
                    await page.wait_for_timeout(300000)
                    if await is_logged_in(page):
                        break

                # 1) Có ô nhập mã 6 số -> tự sinh TOTP
                #    Mỗi secret được thử tối đa 1 lần (tránh khoá tài khoản do nhập sai nhiều).
                otp_input = None if no_2fa else await find_otp_input(page)
                if otp_input is not None and totp_rounds < len(otp_candidates(account_id)):
                    totp_rounds += 1
                    log(f"   🔢 Thấy ô nhập mã 2FA -> thử tự động nhập TOTP (lần {totp_rounds}).")
                    if await submit_totp(page, account_id):
                        await page.wait_for_timeout(2500)
                        continue
                    if totp_rounds >= len(otp_candidates(account_id)):
                        log("   ⚠️ Đã thử hết các secret 2FA.")

                # 2) Màn hình duyệt thiết bị -> bấm "Lưu/Ghi nhớ trình duyệt"
                if await click_remember_browser(page):
                    await page.wait_for_timeout(2500)
                    continue

                # 3) Chưa có gì -> thử chuyển sang "Ứng dụng xác thực"
                if not no_2fa and not tried_switch:
                    tried_switch = True
                    if await switch_to_authenticator(page):
                        await page.wait_for_timeout(2500)
                        continue

                await page.wait_for_timeout(2500)

        if not await is_logged_in(page):
            log("")
            log("❌ CHƯA ĐĂNG NHẬP ĐƯỢC.")
            log(f"   URL cuối: {page.url}")
            log("   Cửa sổ Chrome vẫn mở - hãy xử lý thủ công rồi đóng.")
            try:
                await page.wait_for_timeout(120000)
            except Exception:
                pass
            return 1

        log("")
        log("🎉 ĐĂNG NHẬP THÀNH CÔNG!")
        log(f"   URL: {page.url}")

        # Đảm bảo đã bấm "Ghi nhớ trình duyệt" (giữ phiên lâu dài)
        if await click_remember_browser(page):
            log("   🔒 Đã xác nhận 'Ghi nhớ trình duyệt'.")

        ok = await save_session(account_id, ctx)

        if push:
            log("")
            log("📤 Đồng bộ cookie lên VPS...")
            sync_to_vps()

        log("")
        log("⏳ Giữ cửa sổ Chrome thêm 5 giây rồi đóng...")
        await page.wait_for_timeout(5000)
        return 0 if ok else 1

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


def run_step4(account_id: str, push: bool) -> int:
    """
    BƯỚC 4: đọc cookie đã đăng nhập sẵn trong profile, kiểm tra UID, lưu cache, sync VPS.
    Không cần mở Chrome.
    """
    log("")
    log("=" * 70)
    log(f"💾 BƯỚC 4 - LƯU PHIÊN & ĐỒNG BỘ VPS - {account_id.upper()}")
    log("=" * 70)

    profile_dir = get_account_profile_path(account_id)
    log(f"   Profile: {profile_dir}")

    # 1) Đọc cookie từ session cache trước
    from session_manager import load_session_cookies
    cookies = load_session_cookies(account_id)
    if not cookies:
        log("   ⚠️ Chưa có cache phiên. Hãy chạy Bước 3 trước để đăng nhập.")
        return 1

    c_user = next((str(c.get("value", "")) for c in cookies if c.get("name") == "c_user"), "")
    xs = next((str(c.get("value", "")) for c in cookies if c.get("name") == "xs"), "")
    log(f"   c_user: {c_user or '(thiếu)'}")
    log(f"   xs    : {'có' if xs else '(thiếu)'}")

    exp = expected_uid(account_id)
    if not c_user or not xs:
        log("   ❌ Thiếu cookie xác thực trong cache.")
        return 1
    if exp and c_user != exp:
        log(f"   ❌ UID không khớp: {c_user} != {exp}. KHÔNG sync (tránh nhầm nick).")
        return 1

    # 2) Kiểm tra cookie thiết bị trong profile (đảm bảo đúng máy/IP)
    try:
        from profile_session import read_cookie_rows
        rows = read_cookie_rows(profile_dir)
        devs = [n for n in ("wd", "datr", "sb", "fr") if n in rows and not rows[n]["expired"]]
        log(f"   Cookie thiết bị trong profile: {', '.join(devs) if devs else '(không có)'}")
        if not devs:
            log("   ⚠️ Profile không có cookie thiết bị - phiên có thể không bền.")
    except Exception as e:
        log(f"   ℹ️ Không đọc được cookie profile ({e}).")

    # 3) Lưu lại cache (đảm bảo định dạng đúng + timestamp mới)
    from session_manager import save_session as sm_save
    if sm_save(account_id, cookies, c_user):
        log("   💾 Đã cập nhật session_cache/ + file legacy.")
    else:
        log("   ⚠️ save_session() thất bại.")

    # 4) Sync VPS
    if push:
        log("")
        log("📤 Đồng bộ cookie lên VPS...")
        sync_to_vps()
    else:
        log("")
        log("ℹ️ Bỏ qua sync VPS (--no-push).")

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Đăng nhập theo cách của nick1 (hỗ trợ chạy từng bước)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Các bước:
  --step 2   Mở Chrome + điền form, DỪNG (bạn tự bấm Đăng nhập)
  --step 3   Xử lý màn hình 2FA + bấm "Lưu trình duyệt"
  --step 4   Chỉ lưu cookie vào session_cache/ + sync VPS
  --step all (mặc định) Chạy tất cả tự động

Ví dụ:
  python3 login_like_nick1.py nick2 --step 2 --no-push
  python3 login_like_nick1.py nick2 --step 3 --no-push
  python3 login_like_nick1.py nick2 --step 4
""",
    )
    ap.add_argument("account_id", help="nick1 | nick2 | nick3")
    ap.add_argument("--no-push", action="store_true", help="Không đồng bộ lên VPS")
    ap.add_argument("--headless", action="store_true", help="Chạy ẩn")
    ap.add_argument("--timeout", type=int, default=900, help="Giới hạn chờ (giây)")
    ap.add_argument(
        "--step", default="all", choices=["all", "2", "3", "4"],
        help="Chạy bước nào (2 = điền form, 3 = 2FA, 4 = lưu+sync, all = tự động)",
    )
    ap.add_argument(
        "--no-2fa", action="store_true",
        help="Tài khoản đã TẮT xác thực 2 lớp -> bỏ qua nhập mã TOTP",
    )
    args = ap.parse_args()

    valid = {a.get("id") for a in load_accounts_config()}
    if args.account_id not in valid:
        log(f"❌ Nick không hợp lệ: {args.account_id}. Chọn trong {sorted(valid)}")
        return 2

    if args.step == "4":
        # Bước 4 không cần mở Chrome -> chỉ đọc cookie đã lưu rồi sync
        return run_step4(args.account_id, push=not args.no_push)

    return asyncio.run(
        run(
            args.account_id,
            headless=args.headless,
            push=not args.no_push,
            timeout=args.timeout,
            step=args.step,
            no_2fa=args.no_2fa,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
