#!/usr/bin/env python3
"""
Cookie Bridge - Đồng bộ cookie phiên đăng nhập từ máy local (Mac) sang VPS.

Bối cảnh:
    Facebook chặn auto-login từ IP datacenter (VPS) bằng Arkose MatchKey CAPTCHA.
    Nhưng phiên cookie (c_user + xs) đã tạo từ IP nhà (residential) vẫn chạy tốt trên VPS.
    -> Đây là đường dự phòng CHUẨN để giữ "tự động 100%".

Cách chạy (trên máy Mac, định kỳ bằng cron/launchd):
    python3 cookie_bridge.py export          # xuất cookie từ profile Chrome local
    python3 cookie_bridge.py push           # đẩy cookie lên VPS
    python3 cookie_bridge.py sync           # export + push (khuyến nghị)
    python3 cookie_bridge.py push --nick nick2

Cơ chế:
    1. Mở Chrome profile local của nick (IP nhà -> qua được Arkose).
    2. Nếu profile đã đăng nhập -> export cookie từ RAM (ctx.cookies()).
    3. Nếu profile chưa đăng nhập -> tự động đăng nhập bằng form + TOTP xoay vòng.
    4. Lưu vào session_cache/<nick>_session.json (đúng format Session Keeper).
    5. rsync/scp lên VPS: /root/tyrabisa/session_cache/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from typing import List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from session_manager import (
    save_session,
    load_session_cookies,
    clear_session,
    get_session_info,
)
from multi_account_manager import (
    load_accounts_config,
    get_account_profile_path,
    get_account_credentials,
    get_totp_code,
)
from anti_detect import get_context_options, get_proxy_options, apply_anti_detect

COMMON_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-blink-features=AutomationControlled",
]

VPS_HOST = os.environ.get("TYRA_VPS_HOST", "165.101.46.97")
VPS_USER = os.environ.get("TYRA_VPS_USER", "root")
VPS_DIR = os.environ.get("TYRA_VPS_DIR", "/root/tyrabisa")


def log(msg: str):
    print(f"🌉 [CookieBridge] {msg}", flush=True)


# ----------------------------------------------------------------------
async def _fill_otp(page, secret: str) -> bool:
    """Điền mã TOTP 6 số vào ô mã 2FA (loại trừ ô email/password)."""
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


async def _detect_blocker(page, body_text: str = "") -> str:
    """
    Xác định chính xác lý do Facebook chặn.
    Trả về: 'arkose' | 'captcha' | 'push_2fa' | 'wrong_password' | 'saved_profile' | '' (không rõ)
    """
    html_low = ""
    body_low = (body_text or "").lower()
    try:
        html_low = (await page.content()).lower()
    except Exception:
        pass

    if "arkose" in html_low or "matchkey" in html_low or "funcaptcha" in html_low:
        return "arkose"
    if "recaptcha" in html_low or "hcaptcha" in html_low or "không phải là người máy" in body_low:
        return "captcha"
    if any(m in body_low for m in ["duyệt đăng nhập", "approve login", "gửi thông báo",
                                    "thông báo đẩy", "push notification", "đăng nhập trên thiết bị"]):
        return "push_2fa"
    if "dùng trang cá nhân khác" in body_low or "use another profile" in body_low:
        return "saved_profile"
    if any(m in body_low for m in ["mật khẩu không đúng", "incorrect password", "wrong password",
                                    "sai mật khẩu"]):
        return "wrong_password"
    return ""


# Danh sách proxy dự phòng (đọc từ proxy_config.json -> key "bridge_pool")
def _load_bridge_pool() -> list:
    """
    Proxy dùng cho bước export trên máy Mac.
    Ưu tiên 'bridge_pool' trong proxy_config.json (danh sách proxy dân cưng VN).
    Nếu không có -> dùng 'default'.
    """
    from multi_account_manager import BASE_DIR
    pf = os.path.join(BASE_DIR, "proxy_config.json")
    if not os.path.exists(pf):
        return []
    try:
        with open(pf, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return []
    if not isinstance(cfg, dict):
        return []
    pool = cfg.get("bridge_pool") or []
    if isinstance(pool, str):
        pool = [p for p in pool.split(",") if p.strip()]
    if not isinstance(pool, list):
        pool = []
    out = [str(p).strip() for p in pool if str(p).strip()]
    if not out:
        d = cfg.get("default")
        if d:
            out = [str(d).strip()]
    return out


async def export_nick(account_id: str, proxy_override: str = "", allow_login: bool = True) -> bool:
    """
    Xuất cookie phiên của 1 nick từ profile Chrome local.
    Nếu profile chưa đăng nhập -> tự động đăng nhập bằng form + TOTP.

    LƯU Ý: allow_login=False -> chỉ xuất cookie đang có, KHÔNG điền form.
    Dùng cho cron/launchd: tự điền form từ IP dân cưng làm Facebook đánh dấu IP.
    """
    from playwright.async_api import async_playwright

    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), None)
    if not acc:
        log(f"❌ Không tìm thấy cấu hình cho {account_id.upper()}")
        return False

    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)
    creds = get_account_credentials(account_id)

    # Secret 2FA: CHỈ dùng secret của chính tài khoản này.
    #
    # LÝ DO (sửa lỗi gây checkpoint): trước đây code gom secret 2FA của TẤT CẢ
    # các account rồi thử lần lượt. Facebook đếm số lần nhập mã SAI trên một
    # tài khoản -> sau vài lần là tự kích hoạt checkpoint "đăng nhập bất thường"
    # và huỷ phiên, tức là chính tấn công do lỗi này gây ra tài khoản bị out.
    # Ngoài ra, thử secret của nick khác là hành vi rất dễ bị Meta gắn cờ.
    own_secret = (creds.get("two_factor_secret") or "").strip()
    if not own_secret:
        # Fallback: đọc trực tiếp entry của account này trong accounts_config.json
        try:
            _own = next((a for a in load_accounts_config() if a.get("id") == account_id), None)
            own_secret = str((_own or {}).get("two_factor_secret") or "").strip()
        except Exception:
            own_secret = ""
    secrets = [own_secret] if own_secret else []

    log(f"📦 {account_id.upper()}: mở profile {os.path.basename(profile_dir)}...")

    ctx = None
    try:
        async with async_playwright() as pw:
            from anti_detect import build_launch_kwargs
            from multi_account_manager import parse_proxy_url
            launch_kw = build_launch_kwargs(
                user_data_dir=profile_dir,
                account_id=account_id,                headless=True,
                use_local_chrome=True,
                extra_args=COMMON_ARGS,
            )
            # build_launch_kwargs đã thêm user_agent/locale/timezone/proxy
            # nhưng Chrome thật không nhận 'viewport'/'screen' -> loại bỏ
            for k in ("viewport", "screen", "device_scale_factor", "is_mobile", "has_touch"):
                launch_kw.pop(k, None)

            # Proxy ưu tiên cho bước export (giúp né Arkose khi IP nhà bị đánh dấu)
            if proxy_override:
                p = parse_proxy_url(proxy_override)
                if p:
                    launch_kw["proxy"] = p
                    log(f"🌐 {account_id.upper()}: dùng proxy {p.get('server', '')}")

            try:
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)
            except Exception as e:
                log(f"⚠️ Chrome thật lỗi ({str(e)[:60]}), thử lại với channel chrome...")
                launch_kw.pop("executable_path", None)
                launch_kw["channel"] = "chrome"
                ctx = await pw.chromium.launch_persistent_context(**launch_kw)

            await apply_anti_detect(ctx, account_id)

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

            # ---- Đã đăng nhập sẵn -> xuất cookie ----
            if "c_user" in names and not any(m in url for m in auth_markers):
                all_cks = await ctx.cookies()
                save_session(account_id, all_cks, c_user=c_user)
                log(f"✅ {account_id.upper()}: đã xuất cookie (UID: {c_user or 'N/A'}, {len(all_cks)} cookie)")
                return True

            if not allow_login:
                # Chế độ an toàn cho cron/launchd: KHÔNG điền form, KHÔNG bấm "Tiếp tục".
                # Chỉ xuất được nếu profile vốn đã có phiên hợp lệ.
                log(f"⚪ {account_id.upper()}: profile chưa có phiên hợp lệ -> bỏ qua "
                    f"(chế độ --no-login, không tự điền form để tránh đánh dấu IP).")
                log(f"   → Đăng nhập tay 1 lần: ./login_now.sh {account_id}")
                return False

            # ---- Màn hình "đăng nhập với hồ sơ đã lưu" ----
            # Facebook đã nhận diện user -> chỉ cần bấm "Tiếp tục", KHÔNG cần mật khẩu.
            # Đây là đường vào ưu tiên (ít bị nghi ngờ nhất).
            from anti_detect import try_continue_saved_profile
            if await try_continue_saved_profile(page):
                log(f"🔵 {account_id.upper()}: bấm 'Tiếp tục' (hồ sơ đã lưu) - không cần mật khẩu")
                for _ in range(15):
                    await page.wait_for_timeout(1000)
                    cks2 = await ctx.cookies("https://www.facebook.com")
                    nm2 = {c.get("name") for c in cks2}
                    u2 = next((str(c.get("value", "")) for c in cks2 if c.get("name") == "c_user"), "")
                    if "c_user" in nm2 and not any(m in page.url.lower() for m in auth_markers):
                        all_cks = await ctx.cookies()
                        save_session(account_id, all_cks, c_user=u2)
                        log(f"✅ {account_id.upper()}: đăng nhập qua hồ sơ đã lưu thành công (UID: {u2 or 'N/A'})")
                        return True
                    if any(m in page.url.lower() for m in ["checkpoint", "two_step"]):
                        break

            # ---- Chưa đăng nhập -> tự động đăng nhập ----
            fb_acc = (creds.get("fb_account") or "").strip()
            fb_pwd = (creds.get("fb_password") or "").strip()
            if not fb_acc or not fb_pwd:
                log(f"❌ {account_id.upper()}: thiếu tài khoản/mật khẩu.")
                return False

            log(f"🔑 {account_id.upper()}: đang đăng nhập từ IP nhà (bypass được Arkose)...")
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

            try:
                email_field = page.locator("input[name='email'], input[id='email']").first
                pass_field = page.locator("input[name='pass'], input[id='pass']").first
                await email_field.wait_for(state="visible", timeout=15000)
                await email_field.fill("")
                await email_field.fill(fb_acc)
                await page.wait_for_timeout(400)
                await pass_field.wait_for(state="visible", timeout=8000)
                await pass_field.fill("")
                await pass_field.fill(fb_pwd)
                await page.wait_for_timeout(400)
            except Exception as e:
                log(f"⚠️ {account_id.upper()}: không điền được form: {str(e)[:70]}")
                # Trường hợp Facebook đang ở chế độ "hồ sơ đã lưu" -> ép quay về form
                try:
                    alt = page.locator(
                        "span:has-text('dùng trang cá nhân khác'), "
                        "div[role='button']:has-text('dùng trang cá nhân khác')"
                    ).first
                    if await alt.is_visible(timeout=3000):
                        await alt.click(force=True)
                        await page.wait_for_timeout(5000)
                        email_field = page.locator("input[name='email'], input[id='email']").first
                        await email_field.wait_for(state="visible", timeout=12000)
                        await email_field.fill(fb_acc)
                        await page.wait_for_timeout(400)
                        pass_field = page.locator("input[name='pass'], input[id='pass']").first
                        await pass_field.wait_for(state="visible", timeout=8000)
                        await pass_field.fill(fb_pwd)
                        await page.wait_for_timeout(400)
                        log(f"🔄 {account_id.upper()}: đã ép về form đăng nhập.")
                except Exception as e2:
                    log(f"⚠️ {account_id.upper()}: vẫn không vào được form: {str(e2)[:60]}")
                    return False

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
            for _ in range(25):
                await page.wait_for_timeout(1000)
                url = page.url.lower()
                cks = await ctx.cookies("https://www.facebook.com")
                names = {c.get("name") for c in cks}
                if "c_user" in names and not any(m in url for m in auth_markers):
                    break
                if any(m in url for m in ["checkpoint", "two_step"]):
                    break

            url = page.url.lower()
            if any(m in url for m in ["checkpoint", "two_step"]):
                # Chuyển sang ứng dụng xác thực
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
                    log(f"❌ {account_id.upper()}: cần 2FA nhưng không có secret của riêng tài khoản này.")
                    log(f"👉 Hãy thêm 'two_factor_secret' cho {account_id.upper()} trong accounts_config.json.")
                    return False

                # CHỈ có tối đa 1 secret (của chính account) -> tối đa 2 lần nhập mã.
                # Không bao giờ thử mã của nick khác (gây checkpoint).
                for sec in secrets:
                    if not await _fill_otp(page, sec):
                        continue
                    log("⏳ Đã gửi mã 2FA, đang chờ...")
                    await page.wait_for_timeout(4000)
                    url = page.url.lower()
                    cks = await ctx.cookies("https://www.facebook.com")
                    names = {c.get("name") for c in cks}
                    if "c_user" in names and not any(m in url for m in auth_markers):
                        break
                    try:
                        bt = (await page.inner_text("body")).lower()
                    except Exception:
                        bt = ""
                    if "không đúng" in bt or "not correct" in bt or "incorrect" in bt:
                        log(f"⚠️ [{account_id.upper()}] Mã OTP bị từ chối. "
                            f"Không thử lại (tránh checkpoint) - hãy kiểm tra lại 'two_factor_secret'.")
                        await page.wait_for_timeout(1500)
                        continue
                    break

            # Trust this device / Save browser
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

            await page.wait_for_timeout(1500)
            url = page.url.lower()
            cks = await ctx.cookies("https://www.facebook.com")
            names = {c.get("name") for c in cks}
            c_user = next((str(c.get("value", "")) for c in cks if c.get("name") == "c_user"), "")

            if "c_user" in names and not any(m in url for m in auth_markers):
                all_cks = await ctx.cookies()
                save_session(account_id, all_cks, c_user=c_user)
                log(f"🎉 {account_id.upper()}: đăng nhập + xuất cookie thành công (UID: {c_user or 'N/A'})")
                return True

            # Báo rõ nguyên nhân bị chặn
            try:
                bt = await page.inner_text("body")
            except Exception:
                bt = ""
            blocker = await _detect_blocker(page, bt)
            reasons = {
                "arkose": "Arkose MatchKey CAPTCHA (IP bị đánh dấu / datacenter)",
                "captcha": "CAPTCHA (không phải là người máy)",
                "push_2fa": "Facebook yêu cầu DUYỆT đăng nhập trên thiết bị (bật TOTP để tránh)",
                "saved_profile": "Facebook yêu cầu xác nhận hồ sơ đã lưu (CAA chưa qua được)",
                "wrong_password": "Mật khẩu sai",
            }
            if blocker:
                log(f"❌ {account_id.upper()}: bị chặn bởi {reasons.get(blocker, blocker)}")
            else:
                log(f"❌ {account_id.upper()}: không đăng nhập được (URL: {url[:60]}).")
            return False

    except Exception as e:
        log(f"❌ {account_id.upper()}: lỗi: {e}")
        return False
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


async def export_all(nick_filter: str = "", use_pool: bool = True, allow_login: bool = True) -> dict:
    """
    Xuất cookie cho tất cả nick (hoặc 1 nick).

    Chiến lược 0 đồng:
      1. Thử với IP hiện tại (IP nhà).
      2. Nếu bị Arkose -> thử lại với từng proxy trong `bridge_pool`
         (proxy dân cưng VN, 1 cái là đủ cho cả 3 nick).
      3. Nếu vẫn fail -> báo rõ để user đổi IP (reset router / dùng 4G).

    allow_login=False -> không tự điền form đăng nhập (chỉ xuất cookie có sẵn).
    """
    pool = _load_bridge_pool() if use_pool else []
    results = {}

    for a in load_accounts_config():
        acc_id = a.get("id", "")
        if not acc_id:
            continue
        if nick_filter and acc_id != nick_filter:
            continue

        # Thử 1: IP hiện tại
        ok = await export_nick(acc_id, allow_login=allow_login)
        if ok:
            results[acc_id] = True
            continue

        # Thử 2: lần lượt qua proxy pool
        if pool:
            log(f"🔄 {acc_id.upper()}: IP hiện tại bị chặn -> thử {len(pool)} proxy dân cưng...")
            for idx, proxy in enumerate(pool, 1):
                log(f"   [{idx}/{len(pool)}] proxy {proxy[:45]}...")
                if await export_nick(acc_id, proxy_override=proxy, allow_login=allow_login):
                    results[acc_id] = True
                    break
                await asyncio.sleep(3)
            else:
                results[acc_id] = False
        else:
            results[acc_id] = False

    return results


# ----------------------------------------------------------------------
def push_to_vps(nick_filter: str = "") -> bool:
    """Đẩy session_cache lên VPS bằng rsync (giữ nguyên quyền file)."""
    import shutil

    if shutil.which("rsync") is None:
        log("❌ Cần cài rsync để đồng bộ lên VPS.")
        return False

    cache_dir = os.path.join(BASE_DIR, "session_cache")
    os.makedirs(cache_dir, exist_ok=True)

    ssh_key = os.environ.get("TYRA_SSH_KEY", "")
    if not ssh_key:
        # Tự động phát hiện SSH key
        for k in ("id_ed25519", "id_rsa"):
            p = os.path.expanduser(f"~/.ssh/{k}")
            if os.path.exists(p):
                ssh_key = p
                break
    ssh_opt = []
    if ssh_key:
        ssh_opt = ["-e", f"ssh -i {ssh_key} -o StrictHostKeyChecking=no -o BatchMode=yes"]

    cmd = [
        "rsync", "-az", "--timeout=60",
        *ssh_opt,
        f"{cache_dir}/", f"{VPS_USER}@{VPS_HOST}:{VPS_DIR}/session_cache/",
    ]
    log(f"📤 rsync -> {VPS_USER}@{VPS_HOST}:{VPS_DIR}/session_cache/")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            log("✅ Đã đồng bộ session_cache lên VPS.")
            return True
        log(f"❌ rsync thất bại: {(r.stderr or '')[:200]}")
        return False
    except Exception as e:
        log(f"❌ Lỗi rsync: {e}")
        return False


async def test_current_ip() -> None:
    """
    Kiểm tra IP hiện tại có bị Facebook chặn (Arkose) hay không.
    Dùng để biết nhanh có cần đổi IP/proxy trước khi export.
    """
    from playwright.async_api import async_playwright
    from anti_detect import build_launch_kwargs, apply_anti_detect, try_continue_saved_profile
    from multi_account_manager import get_account_profile_path

    profile_dir = get_account_profile_path("nick1")
    os.makedirs(profile_dir, exist_ok=True)

    log("🔍 Đang kiểm tra IP hiện tại với Facebook...")
    ctx = None
    try:
        async with async_playwright() as pw:
            kw = build_launch_kwargs(profile_dir, "nick1", headless=True, use_local_chrome=True,
                                    extra_args=COMMON_ARGS)
            for k in ("viewport", "screen", "device_scale_factor", "is_mobile", "has_touch"):
                kw.pop(k, None)
            try:
                ctx = await pw.chromium.launch_persistent_context(**kw)
            except Exception:
                kw.pop("executable_path", None)
                kw["channel"] = "chrome"
                ctx = await pw.chromium.launch_persistent_context(**kw)

            await apply_anti_detect(ctx, "nick1")
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=40000)
            await page.wait_for_timeout(5000)

            try:
                bt = await page.inner_text("body")
            except Exception:
                bt = ""
            blocker = await _detect_blocker(page, bt)

            # Có form login không?
            em = await page.locator("input[name='email'], input[id='email']").count()
            saved = "dùng trang cá nhân khác" in bt.lower()

            print()
            print("=" * 56)
            if em > 0:
                print("✅ IP HIỆN TẠI: OK - thấy form đăng nhập (có thể export)")
            elif saved and blocker != "arkose":
                print("🟡 IP HIỆN TẠI: màn hình hồ sơ đã lưu (CAA) - có thể thử bấm 'Tiếp tục'")
            elif blocker == "arkose":
                print("❌ IP HIỆN TẠI: BỊ CHẶN bởi Arkose MatchKey CAPTCHA")
                print("   → Cần đổi IP (reset router / dùng 4G) hoặc dùng proxy dân cưng.")
            elif blocker:
                print(f"⚠️  IP HIỆN TẠI: bị chặn ({blocker})")
            else:
                print("⚠️  IP HIỆN TẠI: trạng thái không xác định")
            print("=" * 56)
            print()
    except Exception as e:
        log(f"❌ Lỗi kiểm tra: {e}")
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


async def await_export_with_proxy(account_id: str, proxy: str) -> bool:
    """Export 1 nick qua proxy cụ thể."""
    return await export_nick(account_id, proxy_override=proxy)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["export", "push", "sync", "status", "test"])
    parser.add_argument("--nick", default="", help="Chỉ xử lý 1 nick (vd: nick1)")
    parser.add_argument("--no-pool", action="store_true",
                        help="Không dùng proxy pool (chỉ thử IP hiện tại)")
    parser.add_argument("--proxy", default="", help="Dùng proxy cụ thể cho lần export này")
    parser.add_argument("--no-login", action="store_true",
                        help="CHỈ xuất cookie đang có sẵn, KHÔNG tự điền form đăng nhập. "
                             "Dùng cho cron/launchd để tránh đánh dấu IP dân cưng.")
    args = parser.parse_args()

    if args.action == "status":
        for a in load_accounts_config():
            acc_id = a.get("id", "")
            info = get_session_info(acc_id)
            age = info.get("age_minutes")
            age_txt = f"{round(age)} phút trước" if age is not None else "—"
            state = "🟢" if info.get("has_session") else "⚪"
            print(f"  {state} {acc_id.upper():8s} cookie={info.get('cookie_count', 0):3d} "
                  f"UID={info.get('c_user') or '-':18s} lưu: {age_txt}")
        pool = _load_bridge_pool()
        print(f"\n  Proxy pool: {len(pool)} proxy dân cưng")
        for p in pool:
            print(f"    - {p[:60]}")
        return

    if args.action == "test":
        # Kiểm tra IP hiện tại có bị Facebook chặn không
        asyncio.run(test_current_ip())
        return

    if args.action in ("export", "sync"):
        if args.no_login:
            results = asyncio.run(export_all(args.nick, use_pool=False, allow_login=False))
        elif args.proxy:
            results = {args.nick or "nick1": await_export_with_proxy(args.nick, args.proxy)}
        else:
            results = asyncio.run(export_all(args.nick, use_pool=not args.no_pool))
        ok = sum(1 for v in results.values() if v)
        log(f"📊 Kết quả export: {ok}/{len(results)} thành công")

    if args.action in ("push", "sync"):
        push_to_vps(args.nick)


if __name__ == "__main__":
    main()
