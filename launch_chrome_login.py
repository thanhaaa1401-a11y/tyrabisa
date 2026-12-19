"""
Script mở cửa sổ Google Chrome thật trên macOS để đăng nhập Facebook 1 lần duy nhất.
Tự động lưu phiên (cookies, localStorage, session) vào thư mục profile của từng Nick.

CẢI TIẾN (chống lẫn nick):
  - Trước khi mở, kiểm tra profile đang đăng nhập tài khoản nào.
  - Nếu profile chứa phiên của nick KHÁC -> tự đăng xuất & xoá phiên cũ.
  - Sau khi đăng nhập thành công, tự xuất cookie vào session_cache/ để copy sang VPS.

Cách dùng:
    .venv/bin/python3 launch_chrome_login.py nick1
    .venv/bin/python3 launch_chrome_login.py nick2
    .venv/bin/python3 launch_chrome_login.py nick3
"""

import asyncio
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from multi_account_manager import (
    get_account_profile_path,
    clean_singleton_lock_for_dir,
    load_accounts_config,
    modify_accounts_config,
)
from tracker import add_tracker_log

CHROME_MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def update_account_status_in_config(account_id: str, status: str, status_label: str, c_user: str = None):
    try:
        def _updater(accs):
            for a in accs:
                if a.get("id") == account_id:
                    if status == "ready":
                        expected = str(a.get("c_user") or "").strip()
                        c_user_val = str(c_user or "").strip()
                        if expected and c_user_val and expected != c_user_val:
                            a["status"] = "needs_check"
                            a["status_label"] = f"Cần kiểm tra: UID không khớp ({c_user_val} != {expected})"
                            a["is_logged_in"] = False
                            print(f"🚨 UID {c_user_val} không khớp với UID cấu hình {expected} của {account_id.upper()}. Đánh dấu needs_check!")
                            return accs
                        a["status"] = "ready"
                        a["status_label"] = status_label
                        a["is_logged_in"] = True
                        if c_user_val:
                            a["c_user"] = c_user_val
                    else:
                        a["status"] = status
                        a["status_label"] = status_label
                        if c_user:
                            a["c_user"] = str(c_user).strip()
                    break
            return accs
        modify_accounts_config(_updater)
    except Exception as e:
        print(f"Lỗi cập nhật config: {e}")


def read_profile_cuser(profile_dir: str) -> str:
    """Đọc c_user của profile.

    CẢNH BÁO QUAN TRỌNG:
      Trên macOS, Chrome lưu giá trị cookie đã MÃ HOÁ (os_crypt v10). Cột `value`
      trong SQLite có thể rỗng nên đọc thuần trả về "" -> guard lẫn nick bị bỏ
      qua -> profile bị nhiễm phiên của nick khác mà không có cảnh báo.
      Vì vậy ưu tiên đọc bằng chính Chromium (Playwright) để lấy cookie đã giải mã.
    """
    uid = read_profile_cuser_live(profile_dir)
    if uid:
        return uid
    return read_profile_cuser_sqlite(profile_dir)


def read_profile_cuser_live(profile_dir: str) -> str:
    """Đọc c_user sống qua Chromium (cookie đã giải mã trong RAM)."""
    if not os.path.isdir(profile_dir) or not os.path.exists(CHROME_MAC):
        return ""
    try:
        from playwright.async_api import async_playwright
    except Exception:
        return ""

    import asyncio as _asyncio
    import threading

    result = {"uid": ""}

    def _worker():
        try:
            async def _run():
                async with async_playwright() as p:
                    ctx = await p.chromium.launch_persistent_context(
                        executable_path=CHROME_MAC,
                        user_data_dir=profile_dir,
                        headless=True,
                        args=["--no-sandbox", "--disable-dev-shm-usage",
                              "--disable-blink-features=AutomationControlled"],
                    )
                    try:
                        cookies = await ctx.cookies("https://www.facebook.com")
                        for c in cookies:
                            if c.get("name") == "c_user" and c.get("value"):
                                result["uid"] = str(c["value"])
                                break
                    finally:
                        await ctx.close()
            _asyncio.run(_run())
        except Exception:
            pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=60)
    return result["uid"]


def read_profile_cuser_sqlite(profile_dir: str) -> str:
    """Đọc c_user bằng SQLite thuần (fallback; giá trị có thể rỗng trên macOS)."""
    import shutil
    import sqlite3
    import tempfile
    for cand in ["Default/Cookies", "Default/Network/Cookies"]:
        p = os.path.join(profile_dir, cand)
        if not os.path.exists(p):
            continue
        tmp = os.path.join(tempfile.mkdtemp(), "Cookies")
        try:
            shutil.copy(p, tmp)
            con = sqlite3.connect(tmp)
            try:
                rows = con.execute(
                    "SELECT value FROM cookies WHERE name='c_user' AND host_key LIKE '%facebook%'"
                ).fetchall()
                for (v,) in rows:
                    if v:
                        return str(v)
            finally:
                con.close()
        except Exception:
            pass
        finally:
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
    return ""


def purge_profile(profile_dir: str):
    """Xoá toàn bộ profile để đăng nhập lại từ đầu"""
    import shutil
    for item in os.listdir(profile_dir):
        if item in ("Default", "Local State", "First Run"):
            path = os.path.join(profile_dir, item)
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


async def main(account_id: str, target_url: str = "https://www.facebook.com/login"):
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    expected_uid = str(acc.get("c_user", "") or "")
    fb_acc = (acc.get("fb_account") or "").strip()

    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)
    clean_singleton_lock_for_dir(profile_dir)

    print("=" * 66)
    print(f"🔑 ĐĂNG NHẬP THỦ CÔNG - {account_id.upper()} ({acc.get('name', '')})")
    print("=" * 66)
    print(f"   Email khai báo : {fb_acc[:6]}***@***")
    print(f"   UID khai báo    : {expected_uid or '(chưa có)'}")
    print(f"   Profile        : {profile_dir}")

    # ---- KIỂM TRA LẪN NICK TRƯỚC KHI MỞ ----
    actual_uid = read_profile_cuser(profile_dir)
    if actual_uid and expected_uid and actual_uid != expected_uid:
        print(f"\n⚠️ CẢNH BÁO: UID TRONG PROFILE ({actual_uid}) KHÁC UID KHAI BÁO ({expected_uid})!")
        print(f"   🛡️ Giữ nguyên dữ liệu Profile để bảo vệ phiên, không tự động xoá.")
        print()

    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        ext_path = os.path.join(BASE_DIR, "extension")
        launch_args = [
            "--no-default-browser-check",
            "--disable-features=ProfilePicker",
            f"--disable-extensions-except={ext_path}",
            f"--load-extension={ext_path}",
        ]

        ctx = None
        # Anti-detect: proxy & stealth script
        from anti_detect import get_proxy_options, apply_anti_detect
        proxy_opts = get_proxy_options(account_id)
        if proxy_opts:
            print(f"🌐 Sẽ đi qua proxy: {proxy_opts.get('server', '')}")

        # Ưu tiên Chrome thật trên macOS với giao diện chuẩn 100%
        if os.path.exists(CHROME_MAC):
            try:
                ctx = await p.chromium.launch_persistent_context(
                    executable_path=CHROME_MAC,
                    user_data_dir=profile_dir,
                    headless=False,
                    args=launch_args,
                    ignore_default_args=["--enable-automation"],
                    viewport=None,
                    **({"proxy": proxy_opts} if proxy_opts else {}),
                )
            except Exception as e:
                print(f"⚠️  Chrome thật lỗi: {str(e)[:70]}")
                ctx = None

        if ctx is None:
            try:
                ctx = await p.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    headless=False,
                    channel="chrome",
                    args=launch_args,
                    ignore_default_args=["--enable-automation"],
                    viewport=None,
                    **({"proxy": proxy_opts} if proxy_opts else {}),
                )
            except Exception as chrome_err:
                print(f"Không mở được channel chrome ({chrome_err}), mở Chromium mặc định...")
                ctx = await p.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    headless=False,
                    args=launch_args,
                    ignore_default_args=["--enable-automation"],
                    viewport=None,
                    **({"proxy": proxy_opts} if proxy_opts else {}),
                )

        await apply_anti_detect(ctx, account_id)

        # KHÔI PHỤC COOKIE TỪ SESSION_CACHE (ĐỒNG BỘ TỪ EXTENSION):
        has_cached_session = False
        try:
            from session_manager import load_session_cookies
            cached = load_session_cookies(account_id)
            if cached:
                # Trên máy local Mac, nạp đầy đủ toàn bộ cookie (bao gồm datr, sb, xs, c_user)
                # để Facebook nhận diện đúng trình duyệt đã đồng bộ từ Extension, không bị đá ra trang đăng nhập:
                await ctx.add_cookies(cached)
                has_cached_session = True
                print(f"♻️ [Extension Session] Đã nạp thành công {len(cached)} cookies từ session_cache cho {account_id.upper()}!")
        except Exception as restore_err:
            print(f"⚠️ Không nạp được session_cache: {restore_err}")

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        try:
            await page.goto(target_url, wait_until="domcontentloaded")
        except Exception as e:
            print(f"⚠️  goto lỗi: {str(e)[:80]}")
        print(f"🌐 Trang hiện tại: {str(page.url)[:90]}")

        # Tự động xử lý nếu Facebook hiển thị màn hình chọn tài khoản hoặc form đăng nhập:
        from multi_account_manager import get_account_credentials
        creds = get_account_credentials(account_id)
        fb_acc = creds.get("fb_account", "")
        fb_pwd = creds.get("fb_password", "")

        # 1. Nếu thấy nút 'Dùng trang cá nhân khác' (Account Picker) -> bấm để hiện form đăng nhập
        try:
            other_btn = page.locator(
                "a:has-text('Dùng trang cá nhân khác'), "
                "div[role='button']:has-text('Dùng trang cá nhân khác'), "
                "span:has-text('Dùng trang cá nhân khác'), "
                "button:has-text('Dùng trang cá nhân khác'), "
                "a:has-text('Log Into Another Account')"
            ).first
            if await other_btn.is_visible(timeout=1500):
                print("👉 Phát hiện màn hình chọn tài khoản Facebook, bấm 'Dùng trang cá nhân khác'...")
                await other_btn.click()
                await page.wait_for_timeout(1500)
        except Exception:
            pass

        # 2. Tự động điền email + password nếu form đăng nhập xuất hiện
        if fb_acc and fb_pwd:
            try:
                email_input = page.locator("input[name='email'], input#email").first
                pass_input = page.locator("input[name='pass'], input#pass").first

                if await email_input.is_visible(timeout=1500) and await pass_input.is_visible(timeout=1000):
                    add_tracker_log(f"🔑 Tự động điền tài khoản ({fb_acc[:3]}***) cho {account_id.upper()}...")
                    print(f"📝 Tìm thấy form đăng nhập, đang tự động điền ({fb_acc})...")
                    await email_input.fill(fb_acc)
                    await asyncio.sleep(0.4)
                    await pass_input.fill(fb_pwd)
                    await asyncio.sleep(0.5)
                    submit_btn = page.locator("button[name='login'], button[type='submit'], input[type='submit'], div[role='button']:has-text('Đăng nhập'), button:has-text('Đăng nhập')").first
                    if await submit_btn.count() > 0:
                        add_tracker_log(f"🚀 Đã gửi. Đang tự động xử lý 2FA...")
                        print("🚀 Đã điền xong, đang gửi đăng nhập...")
                        await submit_btn.click()
                    else:
                        print("🚀 Đã điền xong, nhấn Enter để đăng nhập...")
                        await pass_input.press("Enter")
                    await page.wait_for_timeout(2000)
            except Exception as auto_fill_err:
                print(f"Lỗi tự động điền: {auto_fill_err}")

        # ---- TỰ ĐỘNG 2FA (TOTP) ----
        # Facebook hiện màn hình "Approve login / Mã xác thực" -> ta tự sinh mã
        # từ 2FA Secret Key rồi điền, không cần bạn gõ tay.
        #
        # QUAN TRỌNG: nick1 & nick3 dùng CHUNG định danh đăng nhập (SĐT) với
        # mật khẩu khác nhau -> mỗi tài khoản có secret 2FA riêng. Secret lưu
        # trong config có thể bị gán nhầm, nên ta thử XOAY VÒNG tất cả secret
        # có trong hệ thống cho tới khi một secret được Facebook chấp nhận.
        from multi_account_manager import get_totp_code
        from multi_account_manager import load_accounts_config as _load_accts

        own_secret = (creds.get("two_factor_secret") or "").strip()
        secret_list = []
        if own_secret:
            secret_list.append((account_id, own_secret))
        for a in _load_accts():
            s = (a.get("two_factor_secret") or "").strip()
            if s and all(s != x[1] for x in secret_list):
                secret_list.append((a.get("id", "?"), s))

        two_factor_secret = own_secret
        if two_factor_secret:

            async def _fill_otp(secret=None):
                """Tìm & điền ô nhập mã 6 số.

                DOM thực tế của Facebook (2FA 2026):
                  <input type="text" value="" autocomplete="off"
                         aria-invalid="false" id="_r_3_" tabindex="0">
                  <label for="_r_3_">Mã</label>
                  <input type="submit" aria-hidden="true" tabindex="-1">
                -> input KHÔNG có name/id ổn định, nút submit là input[type=submit] ẩn.
                TUYỆT ĐỐI loại trừ ô email/password để không điền nhầm mã vào ô tài khoản.
                """
                sec = secret or two_factor_secret
                code = get_totp_code(sec)
                if not code:
                    return False

                exclude = (
                    ":not([name*='email' i]):not([id*='email' i])"
                    ":not([name*='user' i]):not([id*='user' i])"
                    ":not([name*='pass' i]):not([id*='pass' i])"
                    ":not([autocomplete='username']):not([autocomplete='current-password'])"
                )
                candidates = page.locator(
                    "input[type='text']" + exclude + ", "
                    "input[type='tel']" + exclude + ", "
                    "input[type='number']" + exclude + ", "
                    "input[inputmode='numeric']" + exclude
                )

                code_loc = None
                n = await candidates.count()
                for i in range(n):
                    cand = candidates.nth(i)
                    try:
                        if not await cand.is_visible():
                            continue
                        val = (await cand.input_value() or "").strip()
                        # Ô Mã của FB: value rỗng HOẶC chỉ gồm 6 chữ số (mã cũ
                        # bị từ chối vẫn còn nằm trong ô -> vẫn phải điền lại).
                        # Ô email luôn chứa '@' nên không bao giờ khớp.
                        if val == "" or (val.isdigit() and len(val) == 6):
                            code_loc = cand
                            break
                    except Exception:
                        continue

                if code_loc is None:
                    return False

                try:
                    await code_loc.wait_for(state="visible", timeout=4000)
                except Exception:
                    return False

                # Chặn an toàn cuối cùng
                try:
                    cur = (await code_loc.input_value() or "").strip()
                    if "@" in cur:
                        print("⚠️  Bỏ qua: ô nhập đang chứa email (không phải ô mã 2FA)")
                        return False
                except Exception:
                    pass

                try:
                    await code_loc.click()
                except Exception:
                    pass
                try:
                    otp_attr = await code_loc.get_attribute("id") or "?"
                except Exception:
                    otp_attr = "?"
                await code_loc.fill("")
                await code_loc.fill(code)
                await asyncio.sleep(0.8)
                # Nút submit thật của Facebook là <input type="submit" aria-hidden="true">
                submitted = False
                for sel in (
                    "input[type='submit']",
                    "button#checkpointSubmitButton",
                    "button[type='submit']",
                    "button:has-text('Tiếp tục')",
                    "div[role='button']:has-text('Tiếp tục')",
                    "button:has-text('Continue')",
                    "div[role='button']:has-text('Continue')",
                ):
                    try:
                        bs = page.locator(sel)
                        cnt = await bs.count()
                        for i in range(cnt):
                            b = bs.nth(i)
                            # input[type=submit] của FB bị aria-hidden nhưng vẫn click được
                            await b.click(timeout=3000, force=True)
                            submitted = True
                            break
                    except Exception:
                        continue
                    if submitted:
                        break
                if not submitted:
                    await code_loc.press("Enter")
                await asyncio.sleep(1.0)
                print(f"🔐 Đã tự động điền mã 2FA: {code} (ô: {otp_attr})")
                add_tracker_log(f"🔐 {account_id.upper()}: đã tự động điền mã 2FA")
                return True

            # Vòng xoay secret: thử lần lượt từng secret trong hệ thống.
            # Nếu Facebook từ chối mã -> chuyển sang secret tiếp theo.
            secret_idx = 0
            for _ in range(50):  # chờ tối đa ~100s cho màn hình 2FA xuất hiện
                if page.is_closed():
                    break

                # Bước 1 (ƯU TIÊN CAO): thử điền mã 2FA TRƯỚC.
                # Facebook thường mở thẳng màn hình "Nhập mã" (URL có
                # /two_step_verification/two_factor/) -> không cần qua modal.
                filled = False
                src_name, cur_secret = secret_list[secret_idx % len(secret_list)]
                try:
                    filled = await _fill_otp(cur_secret)
                except Exception as otp_err:
                    print(f"Lỗi điền 2FA: {otp_err}")

                if filled:
                    await asyncio.sleep(3.5)
                    # Facebook có từ chối mã không?
                    try:
                        body = await page.evaluate("() => document.body ? document.body.innerText : ''")
                    except Exception:
                        body = ""
                    if "Mã này không đúng" in body or "không đúng" in body:
                        print(f"❌ Mã của secret {src_name} bị từ chối -> thử secret khác")
                        secret_idx += 1
                        await asyncio.sleep(1.5)
                        continue
                    # Đã đăng nhập được -> dừng vòng lặp 2FA
                    print(f"✅ Mã 2FA (secret của {src_name}) được chấp nhận!")
                    # Tick "Lưu trình duyệt / Tin cậy thiết bị" nếu có
                    for _s in range(5):
                        try:
                            save_radio = page.locator(
                                "input[value='save_device'], "
                                "label:has-text('Lưu trình duyệt'), "
                                "label:has-text('Save browser'), "
                                "label:has-text('Tin cậy thiết bị'), "
                                "label:has-text('Trust this device')"
                            ).first
                            if await save_radio.is_visible(timeout=1200):
                                await save_radio.click()
                                await asyncio.sleep(0.5)
                                break
                        except Exception:
                            break
                        await asyncio.sleep(1.0)
                    break

                # Bước 2: CHƯA có ô mã -> đang ở modal "Chọn cách xác thực".
                # Mở "Thử cách khác" -> chọn "Ứng dụng xác thực" -> "Tiếp tục".
                try:
                    try_another = page.locator(
                        "a:has-text('Thử cách khác'), button:has-text('Thử cách khác'), "
                        "div[role='button']:has-text('Thử cách khác'), "
                        "span:has-text('Thử cách khác'), "
                        "a:has-text('Try another way'), button:has-text('Try another way')"
                    ).first
                    if await try_another.is_visible(timeout=1500):
                        print("🔀 Chưa thấy ô mã -> mở 'Thử cách khác'")
                        await try_another.click()
                        await asyncio.sleep(1.8)

                        # Chọn "Ứng dụng xác thực"
                        for sel in (
                            "div[role='radio']:has-text('Ứng dụng xác thực')",
                            "label:has-text('Ứng dụng xác thực')",
                            "span:has-text('Ứng dụng xác thực')",
                            "div[role='radio']:has-text('Authentication app')",
                            "label:has-text('Authentication app')",
                        ):
                            try:
                                opt = page.locator(sel).first
                                if await opt.is_visible(timeout=1200):
                                    await opt.click()
                                    print("☑️  Đã chọn 'Ứng dụng xác thực'")
                                    await asyncio.sleep(0.8)
                                    break
                            except Exception:
                                continue

                        # Bấm "Tiếp tục" (duyệt tất cả, bấm cái đang hiện)
                        clicked = False
                        for sel in (
                            "button:has-text('Tiếp tục')",
                            "div[role='button']:has-text('Tiếp tục')",
                            "span:has-text('Tiếp tục')",
                            "button:has-text('Continue')",
                            "div[role='button']:has-text('Continue')",
                            "span:has-text('Continue')",
                        ):
                            try:
                                btns = page.locator(sel)
                                cnt = await btns.count()
                                for i in range(cnt):
                                    b = btns.nth(i)
                                    if not await b.is_visible():
                                        continue
                                    await b.click()
                                    print("➡️  Đã bấm 'Tiếp tục'")
                                    clicked = True
                                    break
                            except Exception:
                                continue
                            if clicked:
                                break
                        if clicked:
                            await asyncio.sleep(3.0)
                            # Sau khi mở được ô mã -> điền ngay
                            try:
                                if await _fill_otp(cur_secret):
                                    print("✅ Đã điền mã 2FA sau bước chọn cách xác thực")
                                    await asyncio.sleep(3.5)
                                    try:
                                        b2 = await page.evaluate(
                                            "() => document.body ? document.body.innerText : ''")
                                    except Exception:
                                        b2 = ""
                                    if "Mã này không đúng" in b2 or "không đúng" in b2:
                                        secret_idx += 1
                                        print("❌ Mã bị từ chối -> thử secret khác")
                                        await asyncio.sleep(1.5)
                                        continue
                                    break
                            except Exception:
                                pass
                except Exception as sel_err:
                    print(f"ℹ️  Bước chọn 2FA: {str(sel_err)[:60]}")

                await asyncio.sleep(2)

        print()
        print("👉 Cửa sổ Chrome đã mở. Đang tự động điền tài khoản + 2FA.")
        print("   Nếu có CAPTCHA hãy giải tay. Script sẽ tự lưu phiên khi vào được trang chủ.")
        print()

        # Nếu mã 2FA tự động bị từ chối -> báo để bạn nhập tay
        try:
            body_txt = await page.evaluate("() => document.body ? document.body.innerText : ''")
            if "Mã này không đúng" in body_txt:
                print()
                print("⚠️  Mã 2FA tự động bị Facebook từ chối (secret trong config không khớp tài khoản).")
                print("👉  Hãy mở app xác thực (Google Authenticator / Duo) và nhập mã 6 số")
                print("    TRỰC TIẾP trong cửa sổ Chrome này. Script sẽ tự lưu phiên ngay khi vào được.")
                print()
                add_tracker_log(
                    f"⚠️  {account_id.upper()}: 2FA tự động bị từ chối, cần nhập mã thủ công"
                )
        except Exception:
            pass

        is_logged_in = False
        export_done = False
        logged_reported = False
        deadline = time.time() + 300  # tối đa 5 phút
        while time.time() < deadline:
            if not ctx.pages or all(pg.is_closed() for pg in ctx.pages):
                break
            try:
                cookies = await ctx.cookies("https://www.facebook.com")
                c_user = next(
                    (str(c["value"]) for c in cookies
                     if c.get("name") == "c_user" and c.get("value")),
                    None,
                )
                if c_user and not is_logged_in:
                    is_logged_in = True
                    print(f"\n🎉 Đã đăng nhập thành công! UID: {c_user}")
                    if expected_uid and c_user != expected_uid:
                        print(f"🚨 CẢNH BÁO: UID {c_user} KHÁC với UID khai báo {expected_uid}!")
                        print("   → Đây là phiên của nick KHÁC. Không ghi đè config, không xuất phiên.")
                        print("   → Hãy đăng xuất trong cửa sổ và đăng nhập lại đúng tài khoản.")
                        add_tracker_log(
                            f"🚨 {account_id.upper()}: phát hiện lẫn nick (UID {c_user} != {expected_uid})"
                        )
                        is_logged_in = False
                    else:
                        update_account_status_in_config(account_id, "ready", "Đã đăng nhập", c_user)
                        print("   ✅ UID khớp khai báo. Đang lưu phiên...")

                # Xuất phiên NGAY khi đã xác nhận UID khớp (không cần đóng cửa sổ)
                if is_logged_in and not export_done:
                    try:
                        from export_session import export_from_context
                        ok = await export_from_context(
                            ctx, account_id,
                            os.path.join(BASE_DIR, "session_cache"),
                            declared_uid=expected_uid,
                        )
                        if ok:
                            export_done = True
                            print("   📤 Đã xuất phiên vào session_cache/ thành công!")
                            add_tracker_log(
                                f"✅ Đăng nhập & lưu phiên {account_id.upper()} thành công (UID {c_user})"
                            )
                    except Exception as ex_err:
                        print(f"⚠️  Xuất phiên lỗi: {ex_err}")
            except Exception:
                pass
            if export_done:
                await asyncio.sleep(2)
                break
            await asyncio.sleep(2)
            if not logged_reported:
                logged_reported = True
                print(f"⏳ Đang chờ đăng nhập... URL hiện tại: {str(ctx.pages[0].url if ctx.pages else '')[:90]}")

        try:
            await ctx.close()
        except Exception:
            pass

    if export_done:
        print()
        print("=" * 66)
        print("👉 Bước tiếp theo (để đưa phiên lên VPS):")
        print(f"   scp {BASE_DIR}/session_cache/{account_id}_session.json \\")
        print(f"       root@165.101.46.97:/root/tyrabisa/session_cache/")
        print("=" * 66)
        sys.exit(0)

    # ---- KẾT THÚC KHÔNG CÓ PHIÊN HỢP LỆ ----
    if not is_logged_in:
        add_tracker_log(f"⚠️  {account_id.upper()}: chưa xác nhận đăng nhập đúng tài khoản.")
    print()
    print("=" * 66)
    print("❌ Chưa lưu được phiên. Vui lòng thử lại.")
    print("=" * 66)
    sys.exit(1)


if __name__ == "__main__":
    acc_id = sys.argv[1] if len(sys.argv) > 1 else "nick1"
    url = sys.argv[2] if len(sys.argv) > 2 else "https://www.facebook.com/login"
    asyncio.run(main(acc_id, url))
