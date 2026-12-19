#!/usr/bin/env python3
"""
Session Seeder - Nạp & lưu phiên đăng nhập cho tất cả các nick.

Mục đích: đảm bảo Session Keeper có cache phiên ngay từ đầu, kể cả khi
Chrome profile đã đăng nhập sẵn (nên bot không cần login lại lần nào).

Cách chạy trên VPS:
    .venv/bin/python3 seed_sessions.py
"""

import asyncio
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from playwright.async_api import async_playwright

from session_manager import (
    save_session,
    load_session_cookies,
    clear_session,
    get_session_info,
)
from multi_account_manager import load_accounts_config, get_account_profile_path

COMMON_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--profile-directory=Default",
    "--disable-features=ProfilePicker",
    "--disable-blink-features=AutomationControlled",
]

AUTH_MARKERS = ["login", "checkpoint", "two_step", "recover", "log_in"]


async def probe_nick(pw, acc_id: str, nick_name: str) -> str:
    """Mở Chrome profile của nick, kiểm tra phiên còn sống, lưu vào cache nếu OK."""
    profile_dir = get_account_profile_path(acc_id)
    if not os.path.isdir(profile_dir):
        print(f"  ⚠️  {acc_id}: chưa có Chrome profile ({profile_dir}) - bỏ qua")
        return "skip"

    ctx = None
    try:
        try:
            ctx = await pw.chromium.launch_persistent_context(
                user_data_dir=profile_dir,
                headless=True,
                args=COMMON_ARGS,
            )
        except Exception:
            ctx = await pw.chromium.launch_persistent_context(
                user_data_dir=profile_dir,
                headless=True,
                args=COMMON_ARGS,
            )

        # Nạp cache phiên nếu có (ưu tiên phiên đã lưu)
        # CHỈ nạp cookie ĐỊNH DANH PHIÊN (c_user/xs) - bỏ cookie thiết bị
        # (wd/datr/sb/fr) vì chúng gắn với fingerprint/IP gốc.
        cached = load_session_cookies(acc_id)
        if cached:
            try:
                from session_manager import portable_session_cookies
                portable = portable_session_cookies(cached)
                if portable:
                    await ctx.add_cookies(portable)
                    print(f"  ♻️  {acc_id}: đã nạp {len(portable)}/{len(cached)} cookie định danh phiên từ cache")
            except Exception:
                pass

        page = await ctx.new_page()
        try:
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2500)
        except Exception as e:
            print(f"  ⚠️  {acc_id}: không tải được trang FB ({str(e)[:50]})")
            return "fail"

        url = page.url.lower()
        cookies = await ctx.cookies("https://www.facebook.com")
        names = {c.get("name") for c in cookies}
        c_user = next((str(c.get("value", "")) for c in cookies if c.get("name") == "c_user"), "")

        redirected = any(m in url for m in AUTH_MARKERS)
        has_session = "c_user" in names and "xs" in names

        if redirected or not has_session:
            reason = "bị chuyển tới trang login/checkpoint" if redirected else "thiếu cookie c_user/xs"
            print(f"  ❌ {acc_id} ({nick_name}): phiên KHÔNG hợp lệ ({reason})")
            clear_session(acc_id)
            return "invalid"

        # Lưu toàn bộ cookie (kể cả Tyrahome) vào Session Keeper
        all_cookies = await ctx.cookies()
        save_session(acc_id, all_cookies, c_user=c_user)
        print(f"  ✅ {acc_id} ({nick_name}): phiên hợp lệ - đã lưu cache (UID: {c_user or 'N/A'}, {len(all_cookies)} cookie)")
        return "saved"

    except Exception as e:
        print(f"  ❌ {acc_id}: lỗi - {e}")
        return "fail"
    finally:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass


async def main():
    print("=" * 62)
    print("🌱 SEED PHIÊN ĐĂNG NHẬP CHO CÁC NICK")
    print("=" * 62)

    accounts = load_accounts_config()
    async with async_playwright() as pw:
        for a in accounts:
            acc_id = a.get("id", "")
            nick_name = a.get("name", acc_id.upper())
            print(f"\n🔍 {acc_id.upper()} - {nick_name}")
            await probe_nick(pw, acc_id, nick_name)

    print("\n" + "=" * 62)
    print("📊 KẾT QUẢ:")
    for a in accounts:
        acc_id = a.get("id", "")
        info = get_session_info(acc_id)
        state = "🟢 Hoạt động" if info.get("has_session") and not info.get("is_stale") else (
            "🟡 Đã lưu (cũ)" if info.get("has_session") else "⚪ Chưa có")
        print(f"  {acc_id.upper():8s} {state:18s} cookie={info.get('cookie_count', 0):3d}  UID={info.get('c_user') or '-'}")
    print("=" * 62)


if __name__ == "__main__":
    asyncio.run(main())
