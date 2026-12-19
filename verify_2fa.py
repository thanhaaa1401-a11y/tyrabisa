#!/usr/bin/env python3
"""Kiểm chứng TOTP: đăng nhập 1 nick trên profile sạch, thử các secret có sẵn.

Dùng để xác định secret 2FA nào thuộc tài khoản nào (config có thể gán nhầm).
Usage: .venv/bin/python3 verify_2fa.py <nick>
"""
import asyncio
import os
import shutil
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import (  # noqa: E402
    get_account_credentials,
    get_totp_code,
    load_accounts_config,
)
from tracker import add_tracker_log  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


async def main():
    nick = sys.argv[1] if len(sys.argv) > 1 else "nick1"
    cfg = {a.get("id"): a for a in load_accounts_config()}
    creds = get_account_credentials(nick)
    fb_acc = creds.get("fb_account", "")
    fb_pwd = creds.get("fb_password", "")

    secrets = []
    own = (cfg.get(nick, {}).get("two_factor_secret") or "").strip()
    if own:
        secrets.append((nick, own))
    for a in load_accounts_config():
        s = (a.get("two_factor_secret") or "").strip()
        if s and all(s != x[1] for x in secrets):
            secrets.append((a.get("id", "?"), s))

    print(f"🔎 Kiểm chứng 2FA cho {nick.upper()} | {fb_acc}")
    print(f"   Mật khẩu: {'***' if fb_pwd else '(trống)'}")
    for src, s in secrets:
        print(f"   - secret của {src}: {s}")

    prof = os.environ.get("VERIFY_PROFILE") or tempfile.mkdtemp(prefix=f"v2fa_{nick}_")
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            executable_path=CHROME, user_data_dir=prof, headless=False,
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  "--disable-blink-features=AutomationControlled"],
            viewport=None,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        if True:
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
            await asyncio.sleep(4)
            em = page.locator("input[name='email'], input#email").first
            pw = page.locator("input[name='pass'], input#pass").first
            if await em.count() > 0 and await pw.count() > 0:
                await em.fill(fb_acc)
                await pw.fill(fb_pwd)
                await asyncio.sleep(0.5)
                # Nút login của FB đôi lúc không render kịp -> thử click, nếu
                # lỗi thì nhấn Enter trong ô mật khẩu.
                try:
                    await page.locator("button[name='login'], button[type='submit']").first.click(
                        timeout=4000, no_wait_after=True)
                except Exception:
                    await pw.press("Enter")
                await asyncio.sleep(9)
            print(f"   URL: {page.url[:100]}")
            t = await page.evaluate("() => document.body?document.body.innerText.slice(0,250):''")
            flat = t.replace("\n", " | ")
            print(f"   Trang: {flat[:200]}")

            if "không tồn tại" in flat or "Email hoặc" in flat:
                print("   ❌ SAI ĐỊNH DANH hoặc SAI MẬT KHẨU")
                await ctx.close()
                return 1

            if "Mã" not in flat and "mã" not in flat:
                # Trường hợp 2FA kiểu "duyệt thông báo trên thiết bị khác"
                if ("Kiểm tra thông báo" in flat or "thông báo đến" in flat
                        or "notification" in flat.lower()):
                    print("   📱 Facebook yêu cầu DUYỆT THÔNG BÁO trên điện thoại")
                    print("      → Mở app Facebook trên điện thoại và bấm 'Đăng nhập'/'Approve login'")
                    # Chờ bạn duyệt, tối đa 4 phút
                    import time as _t
                    dl = _t.time() + 240
                    while _t.time() < dl:
                        cks = await ctx.cookies("https://www.facebook.com")
                        cu = next((str(c["value"]) for c in cks
                                   if c.get("name") == "c_user" and c.get("value")), None)
                        if cu:
                            print(f"   🎉 ĐÃ ĐĂNG NHẬP! UID = {cu}")
                            await ctx.close()
                            return 0
                        await asyncio.sleep(2)
                    print("   ⏰ Hết thời gian chờ duyệt.")
                    await ctx.close()
                    return 1
                print("   ℹ️  Không thấy màn hình 2FA (có thể đã đăng nhập)")
                await ctx.close()
                return 0

            for src, s in secrets:
                code = get_totp_code(s)
                ins = page.locator("input[type='text']")
                target = None
                for i in range(await ins.count()):
                    el = ins.nth(i)
                    try:
                        if await el.is_visible() and "@" not in (await el.input_value() or ""):
                            target = el
                            break
                    except Exception:
                        continue
                if target is None:
                    print(f"   ▶ secret {src}: không tìm thấy ô nhập")
                    continue
                await target.fill("")
                await target.fill(code)
                await asyncio.sleep(0.5)
                try:
                    await page.locator("input[type='submit']").first.click(
                        timeout=4000, force=True, no_wait_after=True)
                except Exception:
                    await target.press("Enter")
                await asyncio.sleep(6)

                # Đọc tên hiển thị thật của account (để đối chiếu nick nào)
                disp = ""
                try:
                    disp = await page.evaluate("""() => {
                        const h = document.querySelector('h1 span, h2 span,
                            [data-testid="profile_name"], h1');
                        return h ? (h.innerText||'').trim() : '';
                    }""")
                except Exception:
                    disp = ""
                if not disp:
                    try:
                        txt3 = await page.evaluate(
                            "() => document.body?document.body.innerText.slice(0,80):''")
                        disp = txt3.split("\\n")[0].replace(" • Facebook", "").strip()
                    except Exception:
                        disp = ""

                t2 = await page.evaluate("() => document.body?document.body.innerText.slice(0,300):''")
                f2 = t2.replace("\n", " | ")
                cks = await ctx.cookies("https://www.facebook.com")
                cu = next((str(c["value"]) for c in cks
                           if c.get("name") == "c_user" and c.get("value")), None)
                print(f"   ▶ secret của {src} (mã {code}): tên='{disp}' | {f2[:150]}")
                if cu:
                    print(f"\n   🎉 THÀNH CÔNG! UID = {cu}, dùng secret của {src}")
                    add_tracker_log(
                        f"✅ Xác minh 2FA {nick.upper()}: secret đúng thuộc {src} (UID {cu})")
                    # Ghi lại secret đúng vào config của nick này
                    if s != (cfg.get(nick, {}).get("two_factor_secret") or "").strip():
                        print(f"   💡 Secret đúng cho {nick.upper()} là secret của {src}")
                    await ctx.close()
                    return 0
                if "không đúng" in f2:
                    print(f"      → bị từ chối, thử secret tiếp theo")
                    await asyncio.sleep(1.5)
                    continue
            print("\n   ❌ Không secret nào được chấp nhận.")
            await ctx.close()
            return 1
    shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
