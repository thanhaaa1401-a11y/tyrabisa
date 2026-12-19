#!/usr/bin/env python3
"""
login_helper.py - Huong dan dang nhap tay cho 1 nick, step-by-step.

Vai tro:
  Facebook chan auto-login tu IP datacenter (VPS) bang Arkose MatchKey CAPTCHA
  -> khong the giai bang code. Cach duy nhat la DANG NHAP TAY tren may Mac
     (IP dan cung), roi script doc cookie -> day len VPS.

  Script nay lam viec chay duoc:
    1. Kiem tra profile co dang nhap nham nick khac khong -> xoa neu co.
    2. Kiem tra secret 2FA co dung khong (trung secret = chung ma TOTP).
    3. Mo Chrome that voi profile dung -> ban dang nhap tay.
    4. Doc cookie da decrypt (qua CDP) -> luu vao session_cache.
    5. Day len VPS.

Cach dung:
    python3 login_helper.py nick2
    python3 login_helper.py nick3 --no-push     # chi luu local
"""

from __future__ import annotations

import argparse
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
    get_account_credentials,
    get_chrome_app,
    clean_singleton_lock_for_dir,
)
from session_manager import clear_session, load_session_cookies  # noqa: E402
from profile_session import read_profile_session  # noqa: E402

CHROME = get_chrome_app()


def log(msg: str) -> None:
    print(msg, flush=True)


def check_nick_mixup(account_id: str) -> bool:
    """
    Kiem tra profile co dang chua phien cua nick khac khong.
    Tra ve True neu da bi xoa (can dang nhap lai).
    """
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    expected = str(acc.get("c_user") or "")
    profile_dir = get_account_profile_path(account_id)

    prof = read_profile_session(profile_dir)
    # Doc UID thuc te tu cache (gia tri da decrypt)
    cached = load_session_cookies(account_id)
    actual = next((str(c.get("value", "")) for c in cached if c.get("name") == "c_user"), "")

    if not actual or not expected:
        return False
    if actual == expected:
        return False

    log(f"⚠️ CẢNH BÁO UID KHÔNG TRÙNG KHỚP:")
    log(f"   Profile UID : {actual}")
    log(f"   Config UID  : {expected}")
    log(f"   🛡️ Giữ nguyên Profile, không xoá dữ liệu.")
    return False


def check_secret(account_id: str) -> list:
    """
    Kiem tra secret 2FA co bi dung chung khong.
    Tra ve danh sach secret cua cac nick (de xoay vong khi can).
    """
    accounts = load_accounts_config()
    own = (get_account_credentials(account_id).get("two_factor_secret") or "").strip()
    all_secrets = []
    for a in accounts:
        s = (a.get("two_factor_secret") or "").strip()
        if s and s not in all_secrets:
            all_secrets.append(s)

    shared_with = []
    for a in accounts:
        if a.get("id") == account_id:
            continue
        s = (a.get("two_factor_secret") or "").strip()
        if s and s == own:
            shared_with.append(a.get("id"))

    if shared_with:
        log(f"⚠️  Secret 2FA của {account_id.upper()} đang DÙNG CHUNG với: {', '.join(shared_with)}")
        log(f"   → Hai nick sẽ sinh cùng mã TOTP. Facebook sẽ từ chối mã và chuyển bạn")
        log(f"     sang tài khoản đã đăng nhập gần nhất nhất -> checkpoint liên tục.")
        log(f"")
        log(f"   ⚠️  QUAN TRỌNG: chỉ MỘT trong các nick trên thực sự dùng secret này.")
        log(f"      Secret {own[:8]}... là của 1 tài khoản duy nhất. Facebook sinh secret")
        log(f"      riêng cho từng tài khoản.")
        log(f"")
        log(f"   → CÁCH XỬ LÝ (không cần biết secret của ai):")
        log(f"     1. Vào https://www.facebook.com/security_settings")
        log(f"     2. 'Two-factor authentication' → 'Authentication app'")
        log(f"     3. Sẽ thấy Secret Key hiện tại của TÀI KHOẢN ĐANG ĐĂNG NHẬP")
        log(f"     4. So sánh với secret trong accounts_config.json:")
        for nid in [account_id] + shared_with:
            cfg = next((x for x in load_accounts_config() if x.get("id") == nid), {})
            cs = (cfg.get("two_factor_secret") or "").strip()
            mark = "  <== TRÙNG" if cs == own else ""
            log(f"        {nid.upper():<7} = {cs[:8] if cs else '(chưa có)'}...{mark}")
        log(f"     5. Nick nào có secret KHÔNG khớp -> lấy secret đúng cho nick đó")
        log(f"        và sửa trong accounts_config.json.")
        log(f"")
        log(f"   (Robot sẽ tự xoay vòng thử cả các secret khi đăng nhập, nhưng nếu")
        log(f"    secret của nick bị sai thì sẽ không bao giờ đăng nhập được.)")
        log("")
    return all_secrets


def show_totp_codes(secrets: list) -> None:
    """In ma TOTP hien tai cho tat ca secret (de nguoi dung nhin khi dang nhap tay)."""
    from multi_account_manager import get_totp_code
    log("   Mã 2FA 6 số hiện tại (Google Authenticator):")
    for s in secrets:
        code = get_totp_code(s)
        log(f"     secret {s[:8]}...  →  {code}")
    log("   (Mã đổi mỗi 30 giây)")


def open_chrome(account_id: str, port: int) -> bool:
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
    subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    return True


async def read_cookies_cdp(port: int, timeout: int = 300) -> tuple:
    """Doc cookie da decrypt qua CDP. Tra (cookies, c_user)."""
    import aiohttp

    deadline = time.time() + timeout
    ws_url = None
    while time.time() < deadline:
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.get(f"http://127.0.0.1:{port}/json/list") as r:
                    data = await r.json()
                for t in data:
                    if t.get("type") == "page" and "facebook" in (t.get("url") or ""):
                        ws_url = t.get("webSocketDebuggerUrl")
                        break
                if ws_url:
                    break
                if data:
                    ws_url = data[0].get("webSocketDebuggerUrl")
                    break
        except Exception:
            pass
        await asyncio.sleep(1.5)

    if not ws_url:
        return [], ""

    try:
        import websockets
    except ImportError:
        return [], ""

    try:
        async with websockets.connect(ws_url, max_size=50 * 1024 * 1024) as ws:
            await ws.send(json.dumps({
                "id": 1, "method": "Storage.getCookies",
                "params": {"browserContextId": "default"},
            }))
            deadline = time.time() + 30
            while time.time() < deadline:
                raw = await asyncio.wait_for(ws.recv(), timeout=30)
                msg = json.loads(raw)
                if msg.get("id") == 1:
                    res = msg.get("result", {}).get("cookies", [])
                    fb = [c for c in res if "facebook" in (c.get("domain") or "")]
                    c_user = next((str(c.get("value", "")) for c in fb if c.get("name") == "c_user"), "")
                    return fb, c_user
    except Exception as e:
        log(f"   ⚠️  CDP lỗi: {e}")
    return [], ""


async def main_async(account_id: str, push: bool) -> int:
    acc = next((a for a in load_accounts_config() if a.get("id") == account_id), {})
    creds = get_account_credentials(account_id)
    fb_acc = (creds.get("fb_account") or "").strip()
    expected_uid = str(acc.get("c_user") or "")

    log("")
    log("=" * 68)
    log(f"🔑 ĐĂNG NHẬP TAY - {account_id.upper()} ({acc.get('name', '')})")
    log("=" * 68)
    log(f"   Tài khoản : {fb_acc}")
    log(f"   UID cần   : {expected_uid or '(chưa biết)'}")
    log("")

    # 1. Check trộn nick
    if check_nick_mixup(account_id):
        log("")

    # 2. Check secret 2FA
    secrets = check_secret(account_id)
    log("")

    # 3. Mã TOTP hiện tại (nếu có secret riêng)
    own_secret = (creds.get("two_factor_secret") or "").strip()
    if own_secret:
        show_totp_codes([own_secret])
    log("")

    # 4. Mở Chrome
    port = 9400 + (hash(account_id) % 200)
    log("🌐 Đang mở Chrome...")
    open_chrome(account_id, port)
    await asyncio.sleep(4)

    log("")
    log("👉 BÂY GIỜ HÃY ĐĂNG NHẬP TRONG CỬA SỔ CHROME:")
    log(f"   1. Nhập tài khoản: {fb_acc}")
    log(f"   2. Nhập mật khẩu")
    if own_secret:
        log(f"   3. Nhập mã 2FA 6 số (xem ở trên / Google Authenticator)")
    log(f"   4. Chọn 'Lưu trình duyệt' / 'Trust this device' nếu hiện")
    log(f"   5. Đợi tới khi thấy trang chủ Facebook")
    log("")
    log("   ⚠️  Nếu gặp CAPTCHA → dùng 4G hotspot rồi chạy lại lệnh này.")
    log("   ⏳  Script chờ tối đa 5 phút...")
    log("")

    cookies, c_user = await read_cookies_cdp(port, timeout=300)

    if not cookies or not c_user:
        log("")
        log("❌ Chưa đọc được cookie đăng nhập.")
        log("   Có thể bạn chưa đăng nhập xong, hoặc Facebook đang chặn IP này.")
        log("   → Thử lại bằng 4G hotspot.")
        return 1

    if expected_uid and c_user != expected_uid:
        log("")
        log(f"🚨 SAI TÀI KHOẢN!")
        log(f"   Đăng nhập vào UID {c_user}, nhưng {account_id.upper()} cần {expected_uid}")
        log(f"   → Đăng xuất, đăng nhập đúng tài khoản {fb_acc}, rồi chạy lại.")
        return 1

    # 5. Lưu cookie
    out = []
    for c in cookies:
        exp = c.get("expires", -1)
        try:
            exp = float(exp)
        except (TypeError, ValueError):
            exp = -1
        if exp <= 0:
            # Cookie session sẽ CHẾT NGAY khi Chrome đóng -> gán hạn 30 ngày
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
    from session_manager import save_session
    save_session(account_id, out, c_user=c_user)
    log("")
    log(f"✅ {account_id.upper()}: đã lưu {len(out)} cookie (UID: {c_user})")

    # 6. Đóng Chrome
    subprocess.run(["osascript", "-e", "quit app \"Google Chrome\""],
                   capture_output=True, timeout=10)

    # 7. Đẩy lên VPS
    if push:
        log("")
        log("📤 Đẩy cookie lên VPS...")
        try:
            subprocess.run([os.path.join(BASE_DIR, "sync_cookies_to_vps.sh")],
                           check=False, timeout=180)
        except Exception as e:
            log(f"   ⚠️  Lỗi push: {e}")
    else:
        log("")
        log("ℹ️  Bỏ qua đẩy VPS (--no-push).")
        log(f"   Đẩy sau bằng: ./sync_cookies_to_vps.sh")

    log("")
    log("=" * 68)
    log("🎉 XONG! Bot trên VPS sẽ tự dùng phiên này.")
    log("=" * 68)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("account_id", help="nick1 / nick2 / nick3")
    ap.add_argument("--no-push", action="store_true", help="Chỉ lưu local, không đẩy VPS")
    args = ap.parse_args()

    ids = [a.get("id") for a in load_accounts_config()]
    if args.account_id not in ids:
        log(f"❌ Nick không hợp lệ: {args.account_id}. Chọn trong: {', '.join(ids)}")
        return 1

    return asyncio.run(main_async(args.account_id, push=not args.no_push))


if __name__ == "__main__":
    sys.exit(main())
