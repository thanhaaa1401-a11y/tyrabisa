#!/usr/bin/env python3
"""
Mở đồng thời 3 cửa sổ trình duyệt tương ứng với 3 Nick Facebook:
- Nick 1 (Quận 1): Profile .chrome_user_data
- Nick 2 (Quận 3): Profile .chrome_nick2
- Nick 3 (Quận 10): Profile .chrome_nick3
"""

import asyncio
import os
import sys
from playwright.async_api import async_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PROFILES = [
    {
        "id": "nick1",
        "name": "Nick 1 (Quận 1)",
        "dir": os.path.join(BASE_DIR, ".chrome_user_data"),
        "x": 0,
        "y": 0,
        "width": 640,
        "height": 700
    },
    {
        "id": "nick2",
        "name": "Nick 2 (Quận 3)",
        "dir": os.path.join(BASE_DIR, ".chrome_nick2"),
        "x": 640,
        "y": 0,
        "width": 640,
        "height": 700
    },
    {
        "id": "nick3",
        "name": "Nick 3 (Quận 10)",
        "dir": os.path.join(BASE_DIR, ".chrome_nick3"),
        "x": 320,
        "y": 100,
        "width": 640,
        "height": 700
    }
]

def clean_locks():
    for p in PROFILES:
        for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
            fpath = os.path.join(p["dir"], fname)
            if os.path.islink(fpath) or os.path.exists(fpath):
                try:
                    os.unlink(fpath)
                except Exception:
                    pass

async def launch_account(playwright, p_info):
    args = [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        f"--window-position={p_info['x']},{p_info['y']}",
        f"--window-size={p_info['width']},{p_info['height']}"
    ]
    
    print(f"🚀 Đang mở trình duyệt cho: {p_info['name']}...")
    try:
        ctx = await playwright.chromium.launch_persistent_context(
            user_data_dir=p_info["dir"],
            headless=False,
            args=args,
            viewport=None
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30000)
        return ctx, page
    except Exception as e:
        print(f"❌ Lỗi mở {p_info['name']}: {e}")
        return None, None

async def main():
    clean_locks()
    async with async_playwright() as p:
        contexts = []
        for p_info in PROFILES:
            ctx, page = await launch_account(p, p_info)
            if ctx:
                contexts.append((ctx, p_info))
            await asyncio.sleep(1.5)

        print("\n" + "=" * 60)
        print("🎉 ĐÃ MỞ ĐỒNG THỜI CẢ 3 TRÌNH DUYỆT TRÊN MÀN HÌNH!")
        print("👉 Bạn có thể xem và kiểm tra trực tiếp trạng thái của 3 Nick.")
        print("⏳ Trình duyệt sẽ mở duy trì. (Bấm Ctrl+C hoặc đóng các cửa sổ để kết thúc)")
        print("=" * 60 + "\n")

        # Giữ các cửa sổ mở
        try:
            while True:
                # Kiểm tra xem các context còn mở không
                alive_count = sum(1 for ctx, _ in contexts if len(ctx.pages) > 0)
                if alive_count == 0:
                    print("🚪 Tất cả cửa sổ đã được đóng.")
                    break
                await asyncio.sleep(2.0)
        except KeyboardInterrupt:
            print("\n🛑 Nhận tín hiệu dừng, đang đóng các trình duyệt...")
        finally:
            for ctx, _ in contexts:
                try:
                    await ctx.close()
                except Exception:
                    pass

if __name__ == "__main__":
    asyncio.run(main())
