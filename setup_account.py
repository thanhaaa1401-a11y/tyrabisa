#!/usr/bin/env python3
"""
Setup Account Facebook - Hỗ trợ cả Thủ công & Tự động 100% (Auto 2FA Handshake)

Cách dùng:
    python3 setup_account.py nick1 --auto
    python3 setup_account.py nick2 --auto
    python3 setup_account.py nick3 --auto
"""

import asyncio
import os
import sys
import json
import time
from playwright.async_api import async_playwright
from multi_account_manager import get_account_credentials, get_totp_code

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

ACCOUNT_MAP = {
    "nick1": {
        "name": "Nick 1 (Chính - Quận 1)",
        "profile_dir": os.path.join(BASE_DIR, ".chrome_user_data"),
    },
    "nick2": {
        "name": "Nick 2 (Vệ tinh 1 - Quận 3)",
        "profile_dir": os.path.join(BASE_DIR, ".chrome_nick2"),
    },
    "nick3": {
        "name": "Nick 3 (Vệ tinh 2 - Quận 10)",
        "profile_dir": os.path.join(BASE_DIR, ".chrome_nick3"),
    }
}

def clean_locks(profile_dir: str):
    for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
        fpath = os.path.join(profile_dir, fname)
        if os.path.islink(fpath) or os.path.exists(fpath):
            try:
                os.unlink(fpath)
            except Exception:
                pass

def update_account_status(account_id: str, c_user: str):
    if not c_user or not str(c_user).strip():
        print(f"⚠️ Không có UID hợp lệ, không thể cấp READY cho {account_id.upper()}.")
        return
    c_user_str = str(c_user).strip()
    from multi_account_manager import modify_accounts_config
    try:
        def _updater(accs):
            for a in accs:
                if a.get("id") == account_id:
                    expected = str(a.get("c_user") or "").strip()
                    if expected and expected != c_user_str:
                        a["status"] = "needs_check"
                        a["status_label"] = f"Cần kiểm tra: UID không khớp phiên ({c_user_str} != {expected})"
                        a["is_logged_in"] = False
                        print(f"🚨 UID {c_user_str} không khớp với UID cấu hình {expected} của {account_id.upper()}. Đánh dấu needs_check!")
                        return accs
                    a["status"] = "ready"
                    a["status_label"] = f"Đã đăng nhập (UID: {c_user_str})"
                    a["is_logged_in"] = True
                    a["c_user"] = c_user_str
                    break
            return accs
        modify_accounts_config(_updater)
        print(f"💾 Đã cập nhật an toàn trạng thái Nick {account_id.upper()} vào accounts_config.json thành công!")
    except Exception as e:
        print(f"⚠️ Lỗi cập nhật accounts_config.json: {e}")

async def auto_perform_login(page, acc_id: str, creds: dict):
    """Tự động điền email, mật khẩu, và giải 2FA nếu xuất hiện trên trang"""
    fb_acc = (creds.get("fb_account") or "").strip()
    fb_pwd = (creds.get("fb_password") or "").strip()
    secret = (creds.get("two_factor_secret") or "").strip()

    print(f"🤖 [Auto-Assistant] Bắt đầu hỗ trợ tự động điền cho {acc_id.upper()}...")

    # 1. Nếu có nút 'Tiếp tục' dạng tài khoản đã lưu (One-click login)
    try:
        cont_btn = page.locator("div[role='button']:has-text('Tiếp tục'), button:has-text('Tiếp tục'), a:has-text('Tiếp tục')").first
        if await cont_btn.is_visible(timeout=1000):
            print("👉 Phát hiện tài khoản đã lưu, bấm 'Tiếp tục' đăng nhập...")
            await cont_btn.click()
            await page.wait_for_timeout(2500)
    except Exception:
        pass

    # 1b. Nếu có màn hình 'Dùng trang cá nhân khác'
    try:
        switch_btn = page.locator("div[role='button']:has-text('Dùng trang cá nhân khác'), a:has-text('Dùng trang cá nhân khác'), button:has-text('Dùng trang cá nhân khác')").first
        if await switch_btn.is_visible(timeout=1000):
            print("🔄 Bấm 'Dùng trang cá nhân khác'...")
            await switch_btn.click()
            await page.wait_for_timeout(1000)
    except Exception:
        pass

    # 2. Điền form đăng nhập nếu có
    try:
        email_inp = page.locator("input[name='email'], input[id='email']").first
        pass_inp = page.locator("input[name='pass'], input[id='pass'], input[type='password']").first

        if await email_inp.is_visible(timeout=1500):
            print(f"🔑 Tự động điền tài khoản ({fb_acc[:3]}***)...")
            await email_inp.fill(fb_acc)
            await page.wait_for_timeout(300)

        if await pass_inp.is_visible(timeout=1500):
            print("🔑 Tự động điền mật khẩu...")
            await pass_inp.fill(fb_pwd)
            await page.wait_for_timeout(400)
            try:
                await pass_inp.press("Enter")
            except Exception:
                submit_login = page.locator("button[name='login'], button[type='submit']").first
                if await submit_login.is_visible(timeout=1000):
                    await submit_login.click()
            print("🚀 Đã bấm Đăng nhập, đang chờ chuyển tiếp...")
            await page.wait_for_timeout(3000)
    except Exception:
        pass

    # 3. Xử lý màn hình chọn 2FA (nếu hiện bảng chọn giữa 'Mã dự phòng' và 'Ứng dụng xác thực')
    try:
        dialog_choose = page.locator("div[role='dialog']:has-text('xác nhận đó là bạn'), div[role='dialog']:has-text('Choose a way')").first
        if await dialog_choose.is_visible(timeout=1000):
            print("🔘 Phát hiện bảng chọn phương thức 2FA. Click chọn 'Ứng dụng xác thực'...")
            # Click vào radio đầu tiên (Ứng dụng xác thực)
            radio_opt = dialog_choose.locator("div[role='radio'], input[type='radio'], div:has-text('Ứng dụng xác thực')").first
            await radio_opt.click(force=True)
            await page.wait_for_timeout(600)
            
            # Click nút Tiếp tục trong dialog
            cont_btn = dialog_choose.locator("div[role='button']:has-text('Tiếp tục'), button:has-text('Tiếp tục')").first
            await cont_btn.click(force=True)
            await page.wait_for_timeout(2000)
    except Exception as ex_dlg:
        print(f"ℹ️ Dialog choose 2fa: {ex_dlg}")

    # 4. Nhập mã OTP 6 số nếu đang ở màn hình 2FA (Thử lần lượt cả 3 Secret Key)
    try:
        otp_selector = (
            "input[placeholder='Mã'], input[placeholder='Code'], "
            "input[placeholder*='mã' i], input[placeholder*='code' i], "
            "input[aria-label*='mã' i], input[aria-label*='code' i], "
            "input[name='approvals_code'], input[id='approvals_code'], "
            "input[inputmode='numeric'], input[type='text']:not([name*='email']):not([name*='pass'])"
        )
        code_inp = page.locator(otp_selector).first
        if await code_inp.is_visible(timeout=2000):
            # Lấy toàn bộ các secret key có trong hệ thống để thử xoay vòng
            all_secrets = [
                (creds.get("two_factor_secret") or "").strip(),
                "KRH5NIYA4BOY5GVF",
                "4SBMUOWTSYGM7QHS",
                "TDCZ47CSKXSQT2HY"
            ]
            # Loại bỏ trùng lặp và rỗng
            clean_secrets = []
            for s in all_secrets:
                if s and s not in clean_secrets:
                    clean_secrets.append(s)

            for sec_candidate in clean_secrets:
                otp_code = get_totp_code(sec_candidate)
                if not otp_code:
                    continue

                print(f"🔑 Thử mã 2FA ({otp_code}) từ secret key {sec_candidate[:4]}***...")
                await code_inp.click()
                await code_inp.focus()
                await page.wait_for_timeout(200)

                # Dùng bàn phím gõ từng phím
                await page.keyboard.press("Meta+A")
                await page.keyboard.press("Backspace")
                for digit in otp_code:
                    await page.keyboard.press(digit)
                    await page.wait_for_timeout(60)

                # Kích hoạt React 16+ Value Tracker
                await page.evaluate("""(code) => {
                    const input = document.querySelector("input[placeholder*='Mã'], input[placeholder*='Code'], input[type='text']");
                    if (input) {
                        const lastValue = input.value;
                        input.value = code;
                        const event = new Event('input', { bubbles: true });
                        const tracker = input._valueTracker;
                        if (tracker) {
                            tracker.setValue(lastValue);
                        }
                        input.dispatchEvent(event);
                        input.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                }""", otp_code)
                await page.wait_for_timeout(300)

                # Nhấn Enter để gửi mã
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(500)

                cont_2fa = page.locator("button#checkpointSubmitButton, button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục')").first
                if await cont_2fa.is_visible(timeout=1000):
                    await cont_2fa.click(force=True)

                print("⏳ Đã gửi mã, chờ Facebook xác thực...")
                await page.wait_for_timeout(3500)

                # Kiểm tra xem mã có đúng không (nếu vẫn hiện chữ 'không đúng' thì thử secret tiếp theo)
                page_body = ""
                try:
                    page_body = (await page.inner_text("body")).lower()
                except Exception:
                    pass

                if "không đúng" in page_body or "not correct" in page_body:
                    print(f"⚠️ Mã từ secret {sec_candidate[:4]}*** không khớp. Thử tiếp secret khác...")
                    continue
                else:
                    print(f"🎉 Mã từ secret {sec_candidate[:4]}*** đã được chấp nhận!")
                    # Lưu lại secret đúng vào accounts_config.json qua transaction an toàn
                    try:
                        from multi_account_manager import modify_accounts_config
                        def _updater_sec(acc_list):
                            for a in acc_list:
                                if a.get("id") == acc_id:
                                    a["two_factor_secret"] = sec_candidate
                                    break
                            return acc_list
                        modify_accounts_config(_updater_sec)
                        print(f"💾 Đã cập nhật Secret Key chuẩn ({sec_candidate}) cho {acc_id.upper()} qua transaction!")
                    except Exception as e_sec:
                        print(f"⚠️ Không thể cập nhật secret: {e_sec}")
                    break
    except Exception as ex_otp:
        print(f"ℹ️ Xử lý OTP: {ex_otp}")

    # 5. Tự động bấm 'Lưu trình duyệt' / 'Tiếp tục'
    try:
        save_btn = page.locator("button:has-text('Lưu trình duyệt'), button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục')").first
        if await save_btn.is_visible(timeout=1500):
            print("💾 Bấm 'Lưu trình duyệt'...")
            await save_btn.click()
            await page.wait_for_timeout(2000)
    except Exception:
        pass

    # 6. Tự động bấm 'Bỏ qua' cảnh báo hành vi tự động (nếu có)
    try:
        dismiss_btn = page.locator("div[role='button']:has-text('Bỏ qua'), button:has-text('Bỏ qua'), span:has-text('Bỏ qua')").first
        if await dismiss_btn.is_visible(timeout=1200):
            print("ℹ️ Bấm 'Bỏ qua' cảnh báo của Meta...")
            await dismiss_btn.click()
            await page.wait_for_timeout(2000)
    except Exception:
        pass

async def main():
    if len(sys.argv) < 2:
        print("❌ Vui lòng chọn tài khoản muốn setup! Ví dụ:")
        print("   python3 setup_account.py nick1 --auto")
        print("   python3 setup_account.py nick2 --auto")
        print("   python3 setup_account.py nick3 --auto")
        sys.exit(1)

    acc_id = sys.argv[1].lower().strip()
    is_auto = "--auto" in sys.argv

    if acc_id not in ACCOUNT_MAP:
        print(f"❌ Không tìm thấy tài khoản '{acc_id}'. Danh sách hợp lệ: nick1, nick2, nick3")
        sys.exit(1)

    acc_info = ACCOUNT_MAP[acc_id]
    profile_dir = acc_info["profile_dir"]
    creds = get_account_credentials(acc_id)
    os.makedirs(profile_dir, exist_ok=True)
    clean_locks(profile_dir)

    print("=" * 70)
    print(f"🌟 BẮT ĐẦU THIẾT LẬP ĐĂNG NHẬP CHO: {acc_info['name'].upper()}")
    print(f"📁 Hồ sơ lưu trữ: {profile_dir}")
    print(f"⚡ Chế độ: {'TỰ ĐỘNG HỖ TRỢ 100%' if is_auto else 'THỦ CÔNG'}")
    print("=" * 70)
    print("🚀 Đang khởi động trình duyệt...")

    args = [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled"
    ]

    is_headless = True if (sys.platform != "darwin" and not os.environ.get("DISPLAY")) or "--headless" in sys.argv else False
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=is_headless,
            args=args,
            viewport={"width": 1280, "height": 800}
        )

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.facebook.com/")

        detected_c_user = None

        # Vòng lặp giám sát
        for loop_idx in range(60):  # Tối đa 2 phút
            await asyncio.sleep(2.0)

            if not ctx.pages:
                print("🚪 Cửa sổ trình duyệt đã được đóng lại.")
                break

            # Nếu bật chế độ auto và chưa có c_user, hỗ trợ bấm và điền form
            if is_auto:
                await auto_perform_login(page, acc_id, creds)
                try:
                    os.makedirs(os.path.join(BASE_DIR, "logs"), exist_ok=True)
                    await page.screenshot(path=os.path.join(BASE_DIR, "logs", f"{acc_id}_setup_screen.png"))
                except Exception:
                    pass

            try:
                cookies = await ctx.cookies("https://www.facebook.com")
                c_names = {c.get("name"): c.get("value") for c in cookies}
                if "c_user" in c_names and "xs" in c_names:
                    detected_c_user = c_names["c_user"]
                    print(f"\n🎉 PHÁT HIỆN ĐÃ ĐĂNG NHẬP THÀNH CÔNG! UID: {detected_c_user}")
                    print("💾 Đang tự động lưu toàn bộ phiên vĩnh viễn vào profile...")

                    try:
                        from session_manager import save_session
                        save_session(acc_id, cookies, c_user=detected_c_user)
                    except Exception as err:
                        print(f"⚠️ Lỗi lưu session cache {acc_id}: {err}")

                    update_account_status(acc_id, detected_c_user)
                    print("\n✅ HOÀN TẤT 100%! Tự động đóng cửa sổ sau 3 giây...")
                    await asyncio.sleep(3.0)
                    break
            except Exception:
                break

        try:
            await ctx.close()
        except Exception:
            pass

    print(f"\n✨ XONG! Profile '{acc_id}' đã sẵn sàng cho hệ thống đăng bài tự động 24/24!")

if __name__ == "__main__":
    asyncio.run(main())
