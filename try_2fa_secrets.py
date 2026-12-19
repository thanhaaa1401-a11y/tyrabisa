#!/usr/bin/env python3
"""Thử các 2FA secret khả dĩ cho một nick, tự động điền và báo kết quả.

Dùng khi Facebook báo 'Mã này không đúng' -> thử secret khác (nick 1 và nick 3
có thể dùng chung secret trong config, hoặc config bị gán nhầm).

Usage: .venv/bin/python3 try_2fa_secrets.py nick1
"""
import asyncio
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import (  # noqa: E402
    get_account_profile_path,
    get_account_credentials,
    get_totp_code,
    load_accounts_config,
    clean_singleton_lock_for_dir,
)
from tracker import add_tracker_log  # noqa: E402

CHROME_MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


async def export_and_close(ctx, nick, acc):
    """Xuất phiên từ context đang chạy rồi đóng."""
    try:
        from export_session import export_from_context
        await export_from_context(ctx, nick, os.path.join(BASE_DIR, "session_cache"),
                                 declared_uid=str(acc.get("c_user", "") or ""))
    except Exception as e:
        print(f"   ⚠️  Lỗi xuất phiên: {e}")
    await asyncio.sleep(2)
    try:
        await ctx.close()
    except Exception:
        pass


async def fill_code(page, code):
    """Điền mã vào ô Mã của trang 2FA và bấm Tiếp tục.

    LƯU Ý: ô Mã có thể còn giá trị mã cũ từ lần thử trước (bị Facebook từ
    chối) -> phải luôn xoá rồi điền, KHÔNG được bỏ qua ô vì "đã có giá trị".
    """
    ins = page.locator("input[type='text']")
    n = await ins.count()
    target = None
    for i in range(n):
        el = ins.nth(i)
        try:
            if not await el.is_visible():
                continue
            v = (await el.input_value() or "").strip()
            # Ô Mã: value chỉ gồm 6 chữ số (hoặc rỗng). Ô email luôn chứa '@'.
            if "@" not in v:
                target = el
                break
        except Exception:
            continue
    if target is None:
        return False, "không thấy ô nhập mã"

    await target.click()
    await target.fill("")
    await target.fill(code)
    await asyncio.sleep(0.6)

    # nút submit của FB là input[type=submit] ẩn
    for sel in ("input[type='submit']", "button[type='submit']",
                "button:has-text('Tiếp tục')", "div[role='button']:has-text('Tiếp tục')",
                "button:has-text('Continue')", "div[role='button']:has-text('Continue')"):
        try:
            bs = page.locator(sel)
            cnt = await bs.count()
            for i in range(cnt):
                await bs.nth(i).click(timeout=3000, force=True)
                break
            else:
                continue
            break
        except Exception:
            continue
    await asyncio.sleep(4.5)
    return True, "đã gửi"


async def main():
    nick = sys.argv[1] if len(sys.argv) > 1 else "nick1"
    cfg = {a.get("id"): a for a in load_accounts_config()}
    acc = cfg.get(nick, {})
    creds = get_account_credentials(nick)
    fb_acc = creds.get("fb_account", "")
    fb_pwd = creds.get("fb_password", "")

    # Gom mọi secret khả dĩ trong hệ thống (trừ trùng)
    secrets = []
    for a in load_accounts_config():
        s = (a.get("two_factor_secret") or "").strip()
        if s and s not in [x[1] for x in secrets]:
            secrets.append((a.get("id"), s))
    own = (acc.get("two_factor_secret") or "").strip()
    if own and all(s != own for _, s in secrets):
        secrets.insert(0, (nick, own))
    # ưu tiên secret của chính nick
    secrets.sort(key=lambda x: 0 if x[0] == nick else 1)

    print(f"🔐 Thử {len(secrets)} 2FA secret cho {nick.upper()} ({fb_acc})")
    for src, s in secrets:
        print(f"   - secret của {src}: {s}")

    prof = get_account_profile_path(nick)
    clean_singleton_lock_for_dir(prof)

    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            executable_path=CHROME_MAC, user_data_dir=prof, headless=False,
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  "--disable-blink-features=AutomationControlled"],
            viewport=None,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
        await asyncio.sleep(4)

        em = page.locator("input[name='email'], input#email").first
        pw = page.locator("input[name='pass'], input#pass").first
        if await em.count() > 0 and await pw.count() > 0:
            await em.fill(fb_acc)
            await pw.fill(fb_pwd)
            await page.locator("button[name='login'], button[type='submit']").first.click()
            await asyncio.sleep(7)
        print(f"   URL sau đăng nhập: {page.url[:100]}")
        txt = await page.evaluate("() => document.body ? document.body.innerText.slice(0,200) : ''")
        print(f"   Trang: {txt.replace(chr(10), ' | ')[:160]}")

        for src, s in secrets:
            code = get_totp_code(s)
            ok, msg = await fill_code(page, code)
            print(f"\n   ▶ Thử secret của {src} -> mã {code} ({msg})")
            await asyncio.sleep(2)
            t2 = await page.evaluate("() => document.body ? document.body.innerText.slice(0,300) : ''")
            flat = t2.replace("\n", " | ")
            print(f"     Phản hồi: {flat[:220]}")

            cks = await ctx.cookies("https://www.facebook.com")
            cu = next((str(c["value"]) for c in cks if c.get("name") == "c_user" and c.get("value")), None)
            if cu:
                print(f"\n   🎉 ĐĂNG NHẬP THÀNH CÔNG! UID = {cu} (dùng secret của {src})")
                await export_and_close(ctx, nick, acc)
                return 0

            if "không đúng" in flat:
                print("     → Mã bị từ chối")
                await asyncio.sleep(1.5)
                continue

            if "không tồn tại" in flat or "Email hoặc" in flat:
                print("     → Facebook báo tài khoản không tồn tại -> sai định danh/mật khẩu")
                break

        # ---- Chuyển sang chế độ NHẬP TAY ----
        print()
        print("=" * 66)
        print("⚠️  Cả hai secret trong config đều bị Facebook từ chối.")
        print(f"👉  Hãy mở app xác thực và nhập mã 6 số TRỰC TIẾP vào cửa sổ Chrome này.")
        print("    Script sẽ tự động lưu phiên khi bạn vào được trang chủ (tối đa 5 phút).")
        print("=" * 66)
        print()
        add_tracker_log(
            f"⚠️  {nick.upper()}: cần nhập mã 2FA thủ công (cả 2 secret trong config đều sai)"
        )

        deadline = time.time() + 300
        while time.time() < deadline:
            if not ctx.pages or all(pg.is_closed() for pg in ctx.pages):
                break
            try:
                cks = await ctx.cookies("https://www.facebook.com")
                cu = next((str(c["value"]) for c in cks if c.get("name") == "c_user" and c.get("value")), None)
                if cu:
                    print(f"\n   🎉 ĐĂNG NHẬP THÀNH CÔNG! UID = {cu}")
                    await export_and_close(ctx, nick, acc)
                    return 0
            except Exception:
                pass
            await asyncio.sleep(2)

        await ctx.close()
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
