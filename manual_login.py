#!/usr/bin/env python3
"""
One-Click Cookie Bridge cho Mac (phien ban chinh xac).

Van de: cookie Chrome mac dinh duoc MA HOA (encrypted_value).
=> Doc truc tiep tu SQLite ra chuoi rong, khong dung duoc.
=> Giai phap: dung Chrome DevTools Protocol de doc cookie da decrypt san.

Cach dung:
    python3 manual_login.py            # ca 3 nick
    python3 manual_login.py nick1      # chi 1 nick
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from multi_account_manager import (  # noqa: E402
    load_accounts_config,
    get_account_profile_path,
    get_chrome_app,
    clean_singleton_lock_for_dir,
)

CHROME = get_chrome_app()


def log(msg: str) -> None:
    print(msg, flush=True)


def open_chrome_with_debug(account_id: str, port: int) -> bool:
    """
    Mo Chrome that voi remote debugging de doc cookie da decrypt.
    """
    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)
    clean_singleton_lock_for_dir(profile_dir)

    cmd = [
        "/usr/bin/open", "-n", "-a", CHROME,
        "--args",
        f"--user-data-dir={profile_dir}",
        "--profile-directory=Default",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=ProfilePicker",
        "https://www.facebook.com/",
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    log(f"   Chrome da mo (debug port {port})")
    return True


async def read_cookies_via_cdp(port: int, timeout: int = 30) -> list:
    """
    Doc cookie qua CDP -> Chrome tu decrypt, khong can keychain.
    """
    import aiohttp

    deadline = time.time() + timeout
    target_ws = None

    while time.time() < deadline:
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.get(f"http://127.0.0.1:{port}/json/list") as r:
                    data = await r.json()
                for t in data:
                    if t.get("type") == "page" and "facebook" in (t.get("url") or ""):
                        target_ws = t.get("webSocketDebuggerUrl")
                        break
                if target_ws:
                    break
                if data:
                    target_ws = data[0].get("webSocketDebuggerUrl")
                    break
        except Exception:
            pass
        await asyncio.sleep(1.5)

    if not target_ws:
        raise RuntimeError("Khong ket noi duoc Chrome DevTools")

    # Dung websocket-client (sync) de goi Storage.getCookies
    import websocket  # websocket-client

    ws = websocket.create_connection(target_ws, timeout=20)
    try:
        ws.send(json.dumps({
            "id": 1,
            "method": "Storage.getCookies",
        }))
        for _ in range(20):
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                if "error" in msg:
                    raise RuntimeError(f"CDP error: {msg['error']}")
                return msg.get("result", {}).get("cookies", [])
    finally:
        try:
            ws.close()
        except Exception:
            pass
    return []


async def wait_and_export(account_id: str, port: int, wait_seconds: int = 300) -> bool:
    """
    Poll cookie qua CDP cho den khi co c_user + xs.
    """
    deadline = time.time() + wait_seconds
    last_report = 0

    while time.time() < deadline:
        try:
            cookies = await read_cookies_via_cdp(port, timeout=10)
            fb = [c for c in cookies if "facebook.com" in str(c.get("domain", ""))]
            names = {c.get("name") for c in fb}
            c_user = next((str(c.get("value", "")) for c in fb if c.get("name") == "c_user"), "")

            if "c_user" in names and "xs" in names:
                log(f"   [OK] {account_id.upper()}: c_user={c_user}, {len(fb)} cookie FB")
                return await _save_session(account_id, fb, c_user)

            # Bao cao moi 20 giay
            if time.time() - last_report > 20:
                have = ", ".join(sorted(n for n in names if n in ("c_user", "xs", "datr", "sb"))) or "chua co"
                log(f"   ...{account_id.upper()}: cookie hien co [{have}]")
                last_report = time.time()
        except Exception as e:
            if time.time() - last_report > 20:
                log(f"   ...{account_id.upper()}: {str(e)[:60]}")
                last_report = time.time()

        await asyncio.sleep(3)

    return False


async def _save_session(account_id: str, fb_cookies: list, c_user: str) -> bool:
    """Luu cookie vao session_cache theo format Session Keeper."""
    from session_manager import save_session

    out = []
    for c in fb_cookies:
        exp = c.get("expires", -1)
        try:
            exp = float(exp)
        except (TypeError, ValueError):
            exp = -1
        if exp <= 0:
            # Cookie session se CHET NGAY khi Chrome dong.
            # Gan han mac dinh 30 ngay de phien song dai tren VPS.
            exp = time.time() + (30 * 86400)
        out.append({
            "name": c.get("name"),
            "value": c.get("value"),
            "domain": c.get("domain", ".facebook.com"),
            "path": c.get("path", "/"),
            "expires": int(exp),
            "httpOnly": bool(c.get("httpOnly")),
            "secure": bool(c.get("secure")),
            "sameSite": c.get("sameSite", "Lax"),
        })

    save_session(account_id, out, c_user=c_user)
    log(f"   [OK] {account_id.upper()}: da luu {len(out)} cookie vao session_cache")
    return True


async def main() -> None:
    nick_filter = sys.argv[1] if len(sys.argv) > 1 else ""
    accounts = [a for a in load_accounts_config()
                if a.get("id") and (not nick_filter or a["id"] == nick_filter)]

    log("")
    log("=" * 62)
    log("🍪  ONE-CLICK COOKIE BRIDGE")
    log("=" * 62)
    log("")
    log("  1. Chrome se mo tu dung tung nick.")
    log("  2. BAN dang nhap Facebook bang TAY (mat khau + 6 so 2FA).")
    log("  3. Script tu dong doc cookie -> day len VPS.")
    log("")
    log("  💡 Mã 2FA 6 số: xem bảng trong chat, hoặc mở Google Authenticator.")
    log("  ⚠️  Nếu gặp CAPTCHA -> dùng 4G hotspot rồi chạy lại.")
    log("")

    results = {}
    port = 9333

    for a in accounts:
        acc_id = a["id"]
        name = a.get("name") or acc_id
        log(f"{'=' * 62}")
        log(f"👉 {acc_id.upper()}  ({name})")
        log(f"{'=' * 62}")

        port += 1
        open_chrome_with_debug(acc_id, port)

        log("   👉 Hay dang nhap trong cua so Chrome vua mo...")
        log("      (script cho toi 5 phut)")
        log("")

        ok = await wait_and_export(acc_id, port)
        results[acc_id] = ok
        log(f"   -> {'✅ THANH CONG' if ok else '❌ THAT BAI'}")
        log("")

        # Dong Chrome cua nick vua xong
        subprocess.run(["osascript", "-e", "quit app \"Google Chrome\""],
                       capture_output=True, timeout=10)
        await asyncio.sleep(3)

    ok_n = sum(1 for v in results.values() if v)
    log("=" * 62)
    log(f"📊  Ket qua: {ok_n}/{len(results)} thanh cong")
    log("=" * 62)

    if ok_n:
        log("")
        log("📤  Day cookie len VPS...")
        try:
            subprocess.run([os.path.join(BASE_DIR, "sync_cookies_to_vps.sh")],
                           check=False, timeout=180)
        except Exception as e:
            log(f"   Loi push: {e}")
        log("")
        log("✅  Xong! Bot tren VPS tu dong dung cookie nay.")
        log("    Xem tai http://165.101.46.97:8501 -> tab 'Quan Ly Nick'")
    else:
        log("")
        log("❌  Chua duoc cookie. Thu lai voi 4G hotspot.")


if __name__ == "__main__":
    asyncio.run(main())
