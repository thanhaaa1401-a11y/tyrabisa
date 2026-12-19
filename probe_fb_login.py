#!/usr/bin/env python3
"""Probe trang đăng nhập Facebook để tìm đúng selector cho từng bước (2FA, checkpoint...)"""
import asyncio
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from playwright.async_api import async_playwright
from multi_account_manager import load_accounts_config, get_account_profile_path, get_totp_code

ACC = sys.argv[1] if len(sys.argv) > 1 else "nick1"


async def main():
    acc = next((a for a in load_accounts_config() if a.get("id") == ACC), {})
    prof = get_account_profile_path(ACC)
    fb_acc = (acc.get("fb_account") or "").strip()
    fb_pwd = (acc.get("fb_password") or "").strip()
    secret = (acc.get("two_factor_secret") or "").strip()

    async with async_playwright() as pw:
        ctx = await pw.chromium.launch_persistent_context(
            user_data_dir=prof, headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"])
        page = await ctx.new_page()
        await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=40000)
        await page.wait_for_timeout(2500)

        try:
            b = page.locator("button:has-text('Cho phép tất cả cookie'), button:has-text('Allow all cookies')").first
            if await b.is_visible(timeout=1200):
                await b.click()
                await page.wait_for_timeout(400)
        except Exception:
            pass

        # Bước 1: email + pass
        try:
            em = page.locator("input[name='email'], input[id='email'], input[type='text'], input[type='email']").first
            await em.wait_for(state="visible", timeout=15000)
            await em.fill(fb_acc)
            pf = page.locator("input[name='pass'], input[id='pass'], input[type='password']").first
            await pf.wait_for(state="visible", timeout=15000)
            await pf.fill(fb_pwd)
            await pf.press("Enter")
        except Exception as e:
            print("login-form err:", e)
        await page.wait_for_timeout(6000)

        print("=== URL sau khi submit ===")
        print(page.url)
        print()
        print("=== INPUTS ===")
        inputs = await page.evaluate(
            "() => Array.from(document.querySelectorAll('input')).map(i => ({name:i.name,id:i.id,type:i.type,ph:i.placeholder,aria:i.getAttribute('aria-label')}))"
        )
        print(json.dumps(inputs, ensure_ascii=False, indent=1))
        print()
        print("=== BUTTONS ===")
        btns = await page.evaluate(
            "() => Array.from(document.querySelectorAll('button,[role=button]')).map(b => (b.innerText||'').trim()).filter(t => t).slice(0, 30)"
        )
        print(json.dumps(btns, ensure_ascii=False))
        print()
        print("=== TEXT ===")
        try:
            print(await page.evaluate("() => document.body.innerText.slice(0, 800)"))
        except Exception:
            pass
        print()
        print("=== 2FA INPUT? ===")
        for sel in ["input[name='approvals_code']", "input[id='approvals_code']",
                    "input[name='code']", "input[type='tel']", "input[type='text']"]:
            try:
                n = await page.locator(sel).count()
                print(f"  {sel} -> {n}")
            except Exception:
                pass

        await page.screenshot(path=os.path.join(BASE_DIR, "logs", "debug", f"probe_{ACC}.png"))
        print(f"\n(ảnh: logs/debug/probe_{ACC}.png)")
        await ctx.close()


asyncio.run(main())
