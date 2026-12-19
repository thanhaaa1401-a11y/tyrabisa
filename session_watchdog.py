"""
Session Watchdog - Tự động giám sát & phục hồi phiên đăng nhập Facebook.

Mục tiêu: giữ "tự động 100%" mà KHÔNG cần người can thiệp tay.
  - Theo dõi định kỳ cookie phiên của từng nick.
  - Khi phát hiện phiên chết (mất c_user/xs hoặc Facebook đã thu hồi),
    tự khởi động lại trình duyệt riêng của nick đó và đăng nhập lại.
  - Tôn trọng Login Guard (tối đa N lần/24h) + backoff để không chạm checkpoint.
  - Tự động thử nhiều phương án khi fail:
      1. Nạp cookie từ Session Keeper
      2. Đăng nhập form (email + mật khẩu + TOTP xoay vòng secret)
      3. Dùng cookie dự phòng từ file backup khác (nickX_cookies.json)
  - Nếu tất cả fail -> đánh dấu NEEDS_CHECK + ghi log rõ ràng (không spam thử).

Cách chạy:
    python3 session_watchdog.py           # chạy vô hạn (dùng cho systemd)
    python3 session_watchdog.py --once    # kiểm tra 1 lần rồi thoát
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import logging
import os

logger = logging.getLogger("session_watchdog")
import signal
import sys
import time
from typing import Dict, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from session_manager import (
    load_session_cookies,
    clear_session,
    get_session_info,
    can_attempt_login,
    record_login_attempt,
    get_backoff_delay,
    reset_login_guard,
    save_session,
)
from multi_account_manager import (
    load_accounts_config,
    save_accounts_config,
    modify_accounts_config,
    get_account_profile_path,
    get_account_credentials,
    get_totp_code,
)
from anti_detect import get_context_options, get_proxy_options, apply_anti_detect
from profile_session import read_profile_session, profile_has_live_session, describe_session

COMMON_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-blink-features=AutomationControlled",
]

# Chu kỳ kiểm tra (giây)
CHECK_INTERVAL = 300           # 5 phút/lần
DEEP_PROBE_INTERVAL = 1800    # 30 phút -> probe thật bằng cách mở trang FB
NEEDS_CHECK_RETRY_INTERVAL = 3600  # Nick ở needs_check: thử lại tối đa 1 lần/giờ

STATE_FILE = os.path.join(BASE_DIR, "session_cache", "watchdog_state.json")

_stop = False


def log(msg: str):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    line = f"[Watchdog {ts}] {msg}"
    print(line, flush=True)
    try:
        from tracker import add_tracker_log
        add_tracker_log(line)
    except Exception:
        pass


def _load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save_state(state: dict):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _mark_needs_check(account_id: str, reason: str):
    def _updater(accs: list):
        for a in accs:
            if a.get("id") == account_id:
                a["status"] = "NEEDS_CHECK"
                a["status_label"] = f"⚠️ Cần kiểm tra ({reason})"
                a["is_logged_in"] = False
                break
        return accs

    try:
        modify_accounts_config(_updater)
    except Exception as e:
        logger.error(f"Lỗi _mark_needs_check cho {account_id}: {e}")


def _mark_ready(account_id: str, c_user: str, force: bool = False):
    """
    Đánh dấu tài khoản là READY.

    `force=False` (mặc định): TUYỆT ĐỐI không gỡ trạng thái `needs_check` /
    `pending_enrollment`. Đây là cờ "cần người duyệt" - chỉ người vận hành
    mới được gỡ (qua Web UI / confirm-enrollment). Việc watchdog tự ý gỡ
    sẽ che mất dấu vết checkpoint.

    `force=True`: CHỈ dùng sau khi watchdog TỰ ĐĂNG NHẬP THÀNH CÔNG bằng
    đúng email/mật khẩu/2FA của nick đó và UID phiên khớp 100% với UID cấu
    hình. Đây là bằng chứng mạnh nhất (phiên vừa được tạo ra bởi chính
    tài khoản) nên được phép gỡ cờ needs_check.

    Args:
        account_id: id nick
        c_user: UID đọc được từ phiên
        force: cho phép gỡ cờ needs_check hay không
    """
    clean_c_user = str(c_user or "").strip()

    def _updater(accs: list):
        for a in accs:
            if a.get("id") == account_id:
                # 1. Nếu không đọc được UID hợp lệ (c_user rỗng) -> Không thể cấp ready
                if not clean_c_user:
                    logger.warning(f"⚠️ [{account_id.upper()}] Không đọc được UID từ phiên (c_user rỗng). Không thể cấp ready.")
                    return False

                expected_uid = str(a.get("c_user", "") or "").strip()

                # 2. Nếu expected_uid rỗng (tài khoản chưa từng hoàn tất xác nhận enrollment):
                # KHÔNG cấp ready, KHÔNG ghi c_user mới, chuyển sang pending_enrollment
                if not expected_uid:
                    logger.warning(f"⚠️ [{account_id.upper()}] Tài khoản chưa có UID cấu hình (expected_uid rỗng). Phát hiện c_user={clean_c_user} nhưng KHÔNG tự cấp ready. Chuyển sang pending_enrollment.")
                    a["status"] = "pending_enrollment"
                    a["status_label"] = "Chờ xác nhận danh tính lần đầu"
                    a["is_logged_in"] = False
                    return accs

                # 3. Nếu expected_uid != clean_c_user (Session UID Mismatch):
                # Chuyển needs_check, KHÔNG thay đổi UID đã xác nhận, KHÔNG xóa profile/session
                if expected_uid != clean_c_user:
                    logger.warning(f"🚨 [{account_id.upper()}] Watchdog phát hiện UID ({clean_c_user}) KHÔNG khớp cấu hình ({expected_uid})! Chuyển sang needs_check.")
                    a["status"] = "needs_check"
                    a["status_label"] = f"Cần kiểm tra: UID không khớp phiên ({clean_c_user} != {expected_uid})"
                    a["is_logged_in"] = False
                    return accs

                # 4. UID khớp hoàn toàn (expected_uid == clean_c_user):
                curr_status = str(a.get("status") or "").lower()
                if curr_status in ("needs_check", "pending_enrollment") and not force:
                    # GIỮ NGUYÊN cờ cần người duyệt (trừ khi force=True).
                    logger.warning(f"⚠️ [{account_id.upper()}] Đang ở trạng thái {curr_status}, watchdog không tự ý đổi sang ready.")
                    return False

                a["status"] = "ready"
                a["status_label"] = f"Đã đăng nhập (UID: {expected_uid})"
                a["is_logged_in"] = True
                break
        return accs

    try:
        modify_accounts_config(_updater)
    except Exception as e:
        logger.error(f"Lỗi _mark_ready cho {account_id}: {e}")


def _clear_needs_check(account_id: str):
    def _updater(accs: list):
        for a in accs:
            if a.get("id") == account_id and a.get("status") in ("NEEDS_CHECK", "needs_check"):
                a["status"] = "not_logged_in"
                a["status_label"] = "Chưa đăng nhập"
                a["is_logged_in"] = False
                break
        return accs

    try:
        modify_accounts_config(_updater)
    except Exception as e:
        logger.error(f"Lỗi _clear_needs_check cho {account_id}: {e}")


# ----------------------------------------------------------------------
# Kiểm tra phiên (không mở trình duyệt)
# ----------------------------------------------------------------------
def check_session_quick(account_id: str) -> tuple:
    """
    Kiểm tra nhanh dựa trên cookie trong Session Keeper.
    Trả về (alive: bool, reason: str, c_user: str)
    """
    cached = load_session_cookies(account_id)
    if not cached:
        return False, "Không có cache phiên", ""
    names = {c.get("name") for c in cached}
    c_user = next((str(c.get("value", "")) for c in cached if c.get("name") == "c_user"), "")
    if "c_user" not in names:
        return False, "Cache thiếu cookie c_user", ""
    if "xs" not in names:
        return False, "Cache thiếu cookie xs (phiên đã chết)", c_user
    return True, "Cookie phiên đầy đủ", c_user


# Cookie ràng buộc thiết bị: KHÔNG được nạp từ cache vào profile khác
DEVICE_BOUND_COOKIES = ("wd", "datr", "sb", "fr", "dpr", "ps_l", "ps_n")


def _filter_injectable_cookies(cached: list, profile_st: dict) -> list:
    """
    Chọn bộ cookie AN TOÀN để nạp vào profile.

    BẤT BIẾN BẢO VỆ (sửa lỗi làm Facebook thu hồi phiên):
      Cookie `wd`/`datr`/`sb`/`fr` được Facebook gắn với ĐÚNG 1 fingerprint
      và ĐÚNG 1 IP. Nạp chúng từ máy Mac (IP nhà) sang VPS (IP datacenter),
      hoặc từ profile A sang profile B, sẽ khiến Facebook phát hiện phiên
      bị "nhân bản / dùng trên nhiều thiết bị" và THU HỒI `xs` sau vài ngày.

      -> Ta CHỈ nạp nhóm cookie định danh phiên (c_user, xs, ...).
      -> Cookie thiết bị của profile luôn được giữ nguyên (nếu có).

    Args:
        cached: toàn bộ cookie đọc từ session_cache
        profile_st: trạng thái cookie hiện tại của profile (từ profile_session)
    """
    if not cached:
        return []
    from session_manager import portable_session_cookies
    return portable_session_cookies(cached)


# ----------------------------------------------------------------------
# Phục hồi phiên
# ----------------------------------------------------------------------
async def _fill_otp(page, secret: str) -> bool:
    """Điền mã TOTP 6 số vào đúng ô mã 2FA (loại trừ ô email/password)."""
    from playwright.async_api import async_playwright  # noqa: F401  (giữ import cục bộ)

    code = get_totp_code(secret)
    if not code:
        return False

    exclude = (
        ":not([name*='email' i]):not([id*='email' i])"
        ":not([name*='user' i]):not([id*='user' i])"
        ":not([name*='pass' i]):not([id*='pass' i])"
        ":not([autocomplete='username']):not([autocomplete='current-password'])"
    )
    selector = (
        "input[name='approvals_code'], input[id='approvals_code'], "
        "input[inputmode='numeric'], input[autocomplete='one-time-code'], "
        "input[type='tel'], input[type='number'], "
        "input[placeholder*='mã' i], input[placeholder*='code' i], "
        "input[type='text']" + exclude
    )
    loc = page.locator(selector).first
    try:
        await loc.wait_for(state="visible", timeout=8000)
    except Exception:
        return False

    try:
        cur = (await loc.input_value() or "").strip()
        if "@" in cur:
            return False
    except Exception:
        pass

    try:
        await loc.click()
    except Exception:
        pass
    try:
        await loc.fill("")
        await loc.fill(code)
    except Exception:
        return False
    await page.wait_for_timeout(600)

    submit = page.locator(
        "button#checkpointSubmitButton, input[type='submit'], button[type='submit'], "
        "button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục'), "
        "button:has-text('Xác nhận'), button:has-text('Continue'), "
        "div[role='button']:has-text('Continue')"
    ).first
    try:
        if await submit.is_visible(timeout=2000):
            await submit.click(force=True)
        else:
            await loc.press("Enter")
    except Exception:
        try:
            await loc.press("Enter")
        except Exception:
            pass
    return True


async def recover_session(account_id: str, deep: bool = False) -> bool:
    """
    Thử phục hồi phiên đăng nhập của 1 nick.
    Trả về True nếu đăng nhập thành công.
    """
    from playwright.async_api import async_playwright

    creds = get_account_credentials(account_id)
    if not creds.get("auto_login_enabled", True):
        log(f"⏸️ {account_id.upper()}: auto_login_enabled = False -> bỏ qua.")
        return False

    allowed, reason = can_attempt_login(account_id)
    if not allowed:
        log(f"🛑 {account_id.upper()}: {reason}")
        return False

    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)

    # Kiểm tra an toàn: Không can thiệp nếu profile đang được tiến trình khác sử dụng
    from multi_account_manager import is_profile_locked
    locked, pid, lock_reason = is_profile_locked(profile_dir)
    if locked:
        log(f"⏸️ {account_id.upper()}: Profile đang được sử dụng bởi tiến trình PID {pid}. Bỏ qua để tránh xung đột.")
        return False

    # Chỉ sử dụng secret 2FA của chính tài khoản này (không dùng chéo secret)
    own_secret = (creds.get("two_factor_secret") or "").strip()
    secrets = [own_secret] if own_secret else []

    log(f"🔧 {account_id.upper()}: bắt đầu phục hồi phiên (profile: {os.path.basename(profile_dir)})...")

    ctx = None
    try:
        async with async_playwright() as pw:
            launch_kw = {
                "user_data_dir": profile_dir,
                "channel": "chrome",
                "headless": True,
                "ignore_default_args": ["--enable-automation"],
                "args": COMMON_ARGS,
            }
            launch_kw.update(get_context_options(account_id))
            proxy = get_proxy_options(account_id)
            if proxy:
                launch_kw["proxy"] = proxy
                log(f"🌐 {account_id.upper()}: dùng proxy {proxy.get('server', '')}")

            try:
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)
            except Exception:
                launch_kw.pop("channel", None)
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)

            await apply_anti_detect(ctx, account_id)

            # --- BƯỚC 1: Nạp cookie từ Session Keeper (CẨN THẬN) ---
            #
            # Nguyên tắc quan trọng: KHÔNG ghi đè cookie ràng buộc thiết bị (wd/datr/sb)
            # của profile. Cookie `wd` gắn phiên với đúng 1 fingerprint + IP.
            # Nạp cookie `wd` từ file cache (sinh ở máy/IP khác) sang profile khác
            # là nguyên nhân chính khiến Facebook thu hồi phiên sau vài ngày.
            try:
                profile_st = read_profile_session(profile_dir)
            except Exception:
                profile_st = {}
            cached = load_session_cookies(account_id)
            if cached:
                try:
                    to_inject = _filter_injectable_cookies(cached, profile_st)
                    if to_inject:
                        await ctx.add_cookies(to_inject)
                        log(f"🍪 {account_id.upper()}: đã nạp {len(to_inject)}/{len(cached)} cookie "
                            f"định danh phiên từ Session Keeper "
                            f"(BỎ QUA cookie thiết bị wd/datr/sb/fr để không bị Facebook thu hồi phiên).")
                    else:
                        log(f"🍪 {account_id.upper()}: profile đã có phiên riêng, không nạp cookie từ cache.")
                except Exception as e:
                    log(f"⚠️ {account_id.upper()}: lỗi nạp cookie: {e}")

            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            try:
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(2500)
            except Exception as e:
                log(f"⚠️ {account_id.upper()}: không tải được FB: {str(e)[:60]}")
                return False

            url = page.url.lower()
            cks = await ctx.cookies("https://www.facebook.com")
            names = {c.get("name") for c in cks}
            c_user = next((str(c.get("value", "")) for c in cks if c.get("name") == "c_user"), "")
            auth_markers = ["login", "checkpoint", "two_step", "recover"]

            if "c_user" in names and not any(m in url for m in auth_markers):
                save_session(account_id, await ctx.cookies(), c_user=c_user)
                # Phiên lấy từ cache (không phải login mới) -> KHÔNG force,
                # giữ nguyên cờ needs_check nếu có.
                _mark_ready(account_id, c_user)
                reset_login_guard(account_id)
                log(f"✅ {account_id.upper()}: phiên hợp lệ (UID: {c_user or 'N/A'}).")
                return True

            # --- BƯỚC 2: Đăng nhập form ---
            # Trên Linux VPS không có DISPLAY và không có Proxy dân cư:
            # Tuyệt đối KHÔNG đăng nhập bằng form từ IP Datacenter vì Meta 100% chặn bằng Arkose CAPTCHA
            is_linux_vps = sys.platform != "darwin" and not os.environ.get("DISPLAY")
            if is_linux_vps and not proxy:
                log(f"⚠️ {account_id.upper()}: Phiên cookie chưa hợp lệ trên VPS. Bỏ qua form login để tránh dính Arkose CAPTCHA từ IP Datacenter.")
                log(f"   → Vui lòng nạp lại cookie cho {account_id.upper()} từ máy Mac!")
                return False

            fb_acc = (creds.get("fb_account") or "").strip()
            fb_pwd = (creds.get("fb_password") or "").strip()
            if not fb_acc or not fb_pwd:
                log(f"❌ {account_id.upper()}: thiếu tài khoản/mật khẩu trong cấu hình.")
                return False

            # Bỏ qua nếu Facebook đang yêu cầu CAPTCHA (không giải được tự động)
            body_txt = ""
            try:
                body_txt = (await page.inner_text("body")).lower()
            except Exception:
                pass
            html_txt = ""
            try:
                html_txt = (await page.content()).lower()
            except Exception:
                pass
            arkose_markers = ["arkoselabs", "matchkey", "funcaptcha", "arkose"]
            captcha_markers = ["recaptcha", "hcaptcha", "i am not a robot", "không phải là người máy"]
            is_arkose = any(m in html_txt for m in arkose_markers)
            is_captcha = is_arkose or any(m in html_txt or m in body_txt for m in captcha_markers)
            if is_captcha:
                if is_arkose:
                    log(f"🛑 {account_id.upper()}: Facebook chặn bằng ARKOSE MatchKey CAPTCHA (IP datacenter bị phát hiện).")
                    log(f"   → GIẢI PHÁP: cấu hình proxy DÂN CƯNG cho nick này trong proxy_config.json")
                    log(f"   → Sau khi có proxy, chạy lại: POST /api/sessions/watchdog/run")
                    _mark_needs_check(account_id, "Arkose CAPTCHA - cần proxy dân cưng")
                else:
                    log(f"🛑 {account_id.upper()}: Facebook yêu cầu CAPTCHA (không phải là người máy).")
                    _mark_needs_check(account_id, "Yêu cầu CAPTCHA (cần proxy dân cưng)")
                return False

            log(f"🔑 {account_id.upper()}: đang đăng nhập bằng form...")
            try:
                await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(2000)
            except Exception:
                pass

            try:
                cookie_btn = page.locator(
                    "button:has-text('Cho phép tất cả cookie'), button:has-text('Allow all cookies'), "
                    "button:has-text('Chấp nhận tất cả')"
                ).first
                if await cookie_btn.is_visible(timeout=1500):
                    await cookie_btn.click()
                    await page.wait_for_timeout(300)
            except Exception:
                pass

            email_field = page.locator("input[name='email'], input[id='email']").first
            pass_field = page.locator("input[name='pass'], input[id='pass']").first
            try:
                await email_field.wait_for(state="visible", timeout=12000)
                await email_field.fill("")
                await email_field.fill(fb_acc)
                await page.wait_for_timeout(400)
                await pass_field.wait_for(state="visible", timeout=8000)
                await pass_field.fill("")
                await pass_field.fill(fb_pwd)
                await page.wait_for_timeout(400)
            except Exception as e:
                log(f"⚠️ {account_id.upper()}: không điền được form: {str(e)[:70]}")
                return False

            # Chỉ đếm 1 lần khi thực sự gửi form
            record_login_attempt(account_id)
            try:
                await pass_field.press("Enter")
            except Exception:
                try:
                    login_btn = page.locator("input[type='submit'], button[type='submit'], button[name='login']").first
                    if await login_btn.is_visible(timeout=2000):
                        await login_btn.click()
                except Exception:
                    pass

            log("🚀 Đã gửi thông tin đăng nhập, đang chờ Facebook xác thực...")
            for _ in range(20):
                await page.wait_for_timeout(1000)
                url = page.url.lower()
                cks = await ctx.cookies("https://www.facebook.com")
                names = {c.get("name") for c in cks}
                if "c_user" in names and not any(m in url for m in auth_markers):
                    break
                if any(m in url for m in ["checkpoint", "two_step"]):
                    break

            # --- BƯỚC 3: Xử lý 2FA (xoay vòng secret) ---
            url = page.url.lower()
            if any(m in url for m in ["checkpoint", "two_step"]):
                # Chuyển sang "Ứng dụng xác thực" nếu đang chờ duyệt điện thoại
                try:
                    try_another = page.locator(
                        "a:has-text('Thử cách khác'), button:has-text('Thử cách khác'), "
                        "div[role='button']:has-text('Thử cách khác'), "
                        "a:has-text('Try another way'), button:has-text('Try another way')"
                    ).first
                    if await try_another.is_visible(timeout=2500):
                        await try_another.click()
                        await page.wait_for_timeout(1800)
                        auth_opt = page.locator(
                            "div:has-text('Ứng dụng xác thực'), span:has-text('Ứng dụng xác thực'), "
                            "label:has-text('Ứng dụng xác thực'), div:has-text('Authentication app')"
                        ).first
                        if await auth_opt.is_visible(timeout=2500):
                            await auth_opt.click()
                            await page.wait_for_timeout(1000)
                            cont = page.locator(
                                "button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục'), "
                                "button:has-text('Continue')"
                            ).first
                            if await cont.is_visible(timeout=2000):
                                await cont.click()
                                await page.wait_for_timeout(2000)
                except Exception:
                    pass

                if not secrets:
                    log(f"❌ {account_id.upper()}: cần 2FA nhưng chưa có secret nào.")
                    _mark_needs_check(account_id, "Cần 2FA nhưng thiếu secret")
                    return False

                otp_ok = False
                for sec in secrets:
                    if not await _fill_otp(page, sec):
                        continue
                    log("⏳ Đã gửi mã 2FA, đang chờ Facebook xác thực...")
                    await page.wait_for_timeout(4000)
                    url = page.url.lower()
                    cks = await ctx.cookies("https://www.facebook.com")
                    names = {c.get("name") for c in cks}
                    if "c_user" in names and not any(m in url for m in auth_markers):
                        otp_ok = True
                        break
                    try:
                        bt = (await page.inner_text("body")).lower()
                    except Exception:
                        bt = ""
                    if "không đúng" in bt or "not correct" in bt or "incorrect" in bt:
                        log(f"⚠️ Mã OTP của {account_id.upper()} bị từ chối (Mã không đúng).")
                        _mark_needs_check(account_id, "Mã 2FA không đúng - cần kiểm tra secret")
                        return False
                    break

                if not otp_ok:
                    # Phân biệt 2 nguyên nhân: mã sai vs Facebook yêu cầu duyệt thiết bị
                    try:
                        bt = (await page.inner_text("body")).lower()
                    except Exception:
                        bt = ""
                    push_markers = [
                        "duyệt đăng nhập", "approve login", "đăng nhập trên thiết bị",
                        "thông báo đẩy", "push notification", "gửi thông báo",
                        "iphone", "android", "thiết bị đã đăng nhập",
                    ]
                    is_push = any(m in bt for m in push_markers)
                    if is_push:
                        log(f"📱 {account_id.upper()}: Facebook đang yêu cầu DUYỆT ĐĂNG NHẬP trên thiết bị (không dùng mã 6 số).")
                        log(f"   → Cần bật 'Ứng dụng xác thực' (TOTP) cho tài khoản này trong Facebook, "
                            f"hoặc duyệt thủ công 1 lần trên điện thoại.")
                        _mark_needs_check(account_id, "Facebook yêu cầu duyệt đăng nhập trên thiết bị")
                    else:
                        log(f"❌ {account_id.upper()}: 2FA thất bại với tất cả {len(secrets)} secret.")
                        log(f"   → Cần lấy lại 2FA Secret Key đúng cho tài khoản này.")
                        _mark_needs_check(account_id, "2FA thất bại (cần kiểm tra secret)")
                    return False

            # --- BƯỚC 4: Trust this device / Save browser ---
            for _ in range(6):
                try:
                    save_radio = page.locator(
                        "input[value='save_device'], label:has-text('Lưu trình duyệt'), "
                        "label:has-text('Save browser'), label:has-text('Tin cậy thiết bị'), "
                        "label:has-text('Trust this device')"
                    ).first
                    if await save_radio.is_visible(timeout=1200):
                        await save_radio.click()
                        await page.wait_for_timeout(500)
                    next_btn = page.locator(
                        "button#checkpointSubmitButton, button[type='submit']:has-text('Tiếp tục'), "
                        "button:has-text('Lưu trình duyệt'), button:has-text('Tiếp tục'), "
                        "div[role='button']:has-text('Tiếp tục'), button:has-text('Continue'), "
                        "div[role='button']:has-text('Continue'), button:has-text('Đây là tôi'), "
                        "button:has-text('Đóng')"
                    ).first
                    if await next_btn.is_visible(timeout=1800):
                        await next_btn.click()
                        await page.wait_for_timeout(2000)
                    else:
                        break
                except Exception:
                    break

            # --- BƯỚC 5: Xác nhận ---
            await page.wait_for_timeout(1500)
            url = page.url.lower()
            cks = await ctx.cookies("https://www.facebook.com")
            names = {c.get("name") for c in cks}
            c_user = next((str(c.get("value", "")) for c in cks if c.get("name") == "c_user"), "")

            if "c_user" in names and not any(m in url for m in auth_markers):
                save_session(account_id, await ctx.cookies(), c_user=c_user)
                # force=True: đây là phiên VỪA ĐĂNG NHẬP THÀNH CÔNG bằng đúng
                # email/mật khẩu/2FA của nick + UID khớp 100% -> được phép gỡ
                # cờ needs_check (bằng chứng mạnh nhất).
                _mark_ready(account_id, c_user, force=True)
                reset_login_guard(account_id)
                log(f"🎉 {account_id.upper()}: đăng nhập lại thành công (UID: {c_user or 'N/A'}).")
                return True

            log(f"❌ {account_id.upper()}: không xác nhận được phiên sau đăng nhập (URL: {url[:60]}).")
            return False

    except Exception as e:
        log(f"❌ {account_id.upper()}: lỗi phục hồi phiên: {e}")
        return False
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


# ----------------------------------------------------------------------
# Vòng lặp chính
# ----------------------------------------------------------------------
async def check_all_once(deep: bool = False) -> dict:
    accounts = load_accounts_config()
    state = _load_state()
    now = time.time()
    result = {}

    for a in accounts:
        acc_id = a.get("id", "")
        if not acc_id:
            continue

        status = str(a.get("status") or "").lower()
        alive, reason, c_user = check_session_quick(acc_id)

        # Profile Chrome la nguon su that su. Neu profile van con phien thi
        # KHONG duoc coi la chet (cache co the da cu nhung profile van dung).
        profile_dir = get_account_profile_path(acc_id)
        prof_st = read_profile_session(profile_dir)
        profile_alive = prof_st.get("has_c_user") and prof_st.get("has_xs")
        if profile_alive:
            alive = True
            reason = f"Profile Chrome con phien ({describe_session(profile_dir)})"

        # Probe that dinh ky (mo trang FB) de phat hien Facebook da thu hoi phien
        last_deep = float(state.get(acc_id, {}).get("last_deep_probe", 0) or 0)
        need_deep = deep or (now - last_deep) >= DEEP_PROBE_INTERVAL

        # --- XỬ LÝ needs_check (sửa lỗi kẹt vĩnh viễn) ---
        # Trước đây mọi nick ở NEEDS_CHECK bị `continue` ngay -> watchdog
        # KHÔNG BAO GIỜ tự phục hồi được nữa, dù phiên đã hợp lệ trở lại.
        # Nay: nếu profile/cache đã khớp UID -> gỡ needs_check ngay.
        # Nếu chưa khớp -> vẫn thử phục hồi, nhưng giới hạn tần suất để
        # không spam login (tôn trọng Login Guard).
        if status in ("needs_check", "pending_enrollment"):
            expected_uid = str(a.get("c_user", "") or "").strip()
            if expected_uid and c_user and c_user == expected_uid:
                _mark_ready(acc_id, c_user, force=True)
                result[acc_id] = "ready"
                continue

            last_try = float(state.get(acc_id, {}).get("last_needs_check_try", 0) or 0)
            if now - last_try < NEEDS_CHECK_RETRY_INTERVAL:
                result[acc_id] = status
                continue

            state.setdefault(acc_id, {})["last_needs_check_try"] = now
            log(f"🔄 {acc_id.upper()}: đang ở trạng thái {status} -> thử phục hồi lại "
                f"(giới hạn 1 lần/{NEEDS_CHECK_RETRY_INTERVAL // 60} phút).")
            ok = await recover_session(acc_id, deep=False)
            if ok:
                state.setdefault(acc_id, {})["last_recovery"] = now
                state.setdefault(acc_id, {})["last_deep_probe"] = now
                result[acc_id] = "recovered"
            else:
                result[acc_id] = status
            continue

        if alive and not need_deep:
            result[acc_id] = "alive"
            continue

        if alive and need_deep:
            # Probe sâu: dùng context nhẹ để mở FB và kiểm tra
            ok = await _deep_probe(acc_id)
            state.setdefault(acc_id, {})["last_deep_probe"] = now
            if ok:
                result[acc_id] = "alive"
                _save_state(state)
                continue
            log(f"⚠️ {acc_id.upper()}: probe sâu thất bại -> coi như phiên chết.")
            alive = False

        # Phiên chết -> thử phục hồi
        log(f"🚨 {acc_id.upper()}: phiên không hợp lệ ({reason}). Đang phục hồi...")
        _clear_needs_check(acc_id)
        ok = await recover_session(acc_id, deep=need_deep)
        if ok:
            state.setdefault(acc_id, {})["last_recovery"] = now
            state.setdefault(acc_id, {})["last_deep_probe"] = now
            result[acc_id] = "recovered"
        else:
            result[acc_id] = "failed"

    _save_state(state)
    return result


async def _deep_probe(account_id: str) -> bool:
    """
    Mo Facebook bang chinh profile Chrome de kiem tra phien that.

    KHONG nap cookie tu cache vao day. Profile da chua san cookie `wd`/`datr`/
    `sb` khop voi dung thiet bi - nap them cookie tu may khac se lam Facebook
    thay phien bi nhan ban va thu hoi `xs`.
    """
    from playwright.async_api import async_playwright

    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)

    # Neu profile hoan toan khong co cookie va khong co cache thi bo qua - probe se khong co y nghia
    if not profile_has_live_session(profile_dir) and not load_session_cookies(account_id):
        if not read_profile_session(profile_dir).get("has_c_user"):
            return False

    ctx = None
    try:
        async with async_playwright() as pw:
            launch_kw = {
                "user_data_dir": profile_dir,
                "channel": "chrome",
                "headless": True,
                "ignore_default_args": ["--enable-automation"],
                "args": COMMON_ARGS,
            }
            launch_kw.update(get_context_options(account_id))
            proxy = get_proxy_options(account_id)
            if proxy:
                launch_kw["proxy"] = proxy
            try:
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)
            except Exception:
                launch_kw.pop("channel", None)
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)

            await apply_anti_detect(ctx, account_id)
            # KHÔNG nạp cookie từ cache vào đây: profile đã chứa sẵn cookie
            # thiết bị (wd/datr/sb/fr) khớp với fingerprint của profile.
            # Nạp thêm cookie từ máy khác sẽ làm Facebook thấy phiên bị
            # nhân bản và thu hồi `xs`. Việc kiểm tra được đẩy sang _deep_probe
            # chỉ dùng profile thuần (read-only).
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            try:
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_timeout(2500)
            except Exception:
                return True  # Khong tai duoc -> coi nhu con phien
            url = page.url.lower()
            return not any(m in url for m in ["login", "checkpoint", "two_step", "recover"])
    except Exception:
        return True
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Kiểm tra 1 lần rồi thoát")
    parser.add_argument("--interval", type=int, default=CHECK_INTERVAL, help="Chu kỳ kiểm tra (giây)")
    args = parser.parse_args()

    def _handle_stop(signum, frame):
        global _stop
        _stop = True
        log("⏹️ Nhận tín hiệu dừng.")

    try:
        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)
    except Exception:
        pass

    log("🛡️ SESSION WATCHDOG khởi động (tự động giám sát & phục hồi phiên).")

    if args.once:
        res = await check_all_once(deep=True)
        log(f"📊 Kết quả: {res}")
        return

    while not _stop:
        try:
            await check_all_once(deep=False)
        except Exception as e:
            log(f"❌ Lỗi vòng lặp: {e}")
        # Chờ chu kỳ
        waited = 0
        while waited < args.interval and not _stop:
            await asyncio.sleep(min(5, args.interval - waited))
            waited += 5

    log("👋 Watchdog đã dừng.")


if __name__ == "__main__":
    asyncio.run(main())
