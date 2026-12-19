#!/usr/bin/env python3
"""Probe sống: mở profile Chrome từng nick, đọc c_user thật + tên hiển thị.

Vì sao cần script này:
  - Đọc c_user bằng SQLite thuần bị FAIL trên Chrome macOS (cookie value rỗng do
    Chrome lưu ở WAL và mã hoá value, hoặc session chưa flush).
  - Nên ta dùng chính Playwright (Chromium CDP) để đọc cookie đã giải mã trong RAM.
Usage: .venv/bin/python3 probe_profiles.py [nick1 nick2 nick3 ...]
"""
import asyncio
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import get_account_profile_path, load_accounts_config

CHROME_MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


async def probe_one(pw, account_id):
    prof = get_account_profile_path(account_id)
    if not os.path.isdir(prof):
        return {"id": account_id, "profile": prof, "error": "profile không tồn tại"}
    ctx = None
    try:
        ctx = await pw.chromium.launch_persistent_context(
            executable_path=CHROME_MAC,
            user_data_dir=prof,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"],
        )
        page = await ctx.new_page()
        try:
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=40000)
            await page.wait_for_timeout(3500)
        except Exception as e:
            pass
        cookies = await ctx.cookies("https://www.facebook.com")
        c_user = next((str(c["value"]) for c in cookies if c.get("name") == "c_user" and c.get("value")), None)
        # Lấy tên hiển thị từ trang chủ
        name = ""
        try:
            name = await page.evaluate(
                "() => { const el = document.querySelector('h1 span, h2 span, [data-testid=\"profile_name\"]');"
                "return el ? el.innerText.trim() : ''; }"
            )
        except Exception:
            pass
        logged_in = bool(c_user)
        return {
            "id": account_id,
            "profile": prof,
            "c_user": c_user or "",
            "logged_in": logged_in,
            "display_name": name,
        }
    except Exception as e:
        return {"id": account_id, "profile": prof, "error": str(e)[:120]}
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


async def main():
    ids = sys.argv[1:] or ["nick1", "nick2", "nick3"]
    cfg = {a.get("id"): a for a in load_accounts_config()}
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        for aid in ids:
            r = await probe_one(pw, aid)
            exp = str(cfg.get(aid, {}).get("c_user", "") or "")
            mark = "✅" if r.get("c_user") == exp and r.get("c_user") else ("❌ LẪN" if r.get("c_user") else "⚠️  CHƯA ĐĂNG NHẬP")
            print(f"{mark} {aid}: thực={r.get('c_user') or '-'}  khai_bao={exp or '-'}  tên={r.get('display_name') or '-'}")
            if r.get("error"):
                print(f"      lỗi: {r['error']}")
    print()


if __name__ == "__main__":
    asyncio.run(main())
