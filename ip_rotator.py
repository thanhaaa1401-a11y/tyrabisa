#!/usr/bin/env python3
"""
IP Rotator - Tự động thử các IP khác khi bị Facebook chặn (Arkose).

Nguyên lý:
    Facebook đánh dấu IP sau N lần login tự động. Cách 0 đồng để "làm mới" IP
    là dùng các kết nối di động (4G/5G) hoặc các mạng khác.

Cách hoạt động:
    1. Kiểm tra IP hiện tại có bị chặn không (gọi cookie_bridge test).
    2. Nếu bị chặn -> thử đổi sang network khác trên macOS
       (Wi-Fi -> iPhone Hotspot, hoặc đảo interface WiFi để lấy IP mới).
    3. Lặp lại cho tới khi thành công hoặc hết số lần thử.

CÁCH DÙNG:
    python3 ip_rotator.py                    # tự xoay IP rồi export
    python3 ip_rotator.py --check            # chỉ kiểm tra IP hiện tại
    python3 ip_rotator.py --max-attempts 5  # tối đa 5 lần thử
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)


def log(msg: str):
    print(f"🔄 [IPRotator] {msg}", flush=True)


def run(cmd: list, timeout: int = 30) -> tuple:
    """Chạy lệnh hệ thống, trả về (returncode, output)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return 1, str(e)


def get_public_ip() -> str:
    """Lấy IP public hiện tại."""
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "12", "https://api.ipify.org"],
                           capture_output=True, text=True, timeout=20)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def list_network_services() -> list:
    """Liệt kê các network service trên macOS."""
    rc, out = run(["networksetup", "-listallnetworkservices"])
    if rc != 0:
        return []
    lines = out.splitlines()
    return [l.strip() for l in lines[1:] if l.strip() and not l.startswith("*")]


def get_wifi_interface() -> str:
    """Tìm tên Wi-Fi interface (thường là en0)."""
    rc, out = run(["networksetup", "-listallhardwareports"])
    if rc != 0:
        return ""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Hardware Port: Wi-Fi") or line.startswith("Hardware Port: AirPort"):
            if i + 1 < len(lines) and lines[i + 1].startswith("Device:"):
                return lines[i + 1].split("Device:")[1].strip()
    return ""


def toggle_wifi() -> bool:
    """
    Tắt/bật Wi-Fi để lấy IP mới từ router (nhiều router cấp IP động).
    Yêu cầu: đang dùng Ethernet thì không có tác dụng.
    """
    iface = get_wifi_interface()
    if not iface:
        log("⚠️ Không tìm thấy Wi-Fi interface.")
        return False

    log(f"📡 Tắt/bật Wi-Fi ({iface}) để lấy IP mới...")
    run(["networksetup", "-setairportpower", iface, "off"])
    time.sleep(6)
    run(["networksetup", "-setairportpower", iface, "on"])
    time.sleep(14)
    return True


def disable_enable_service(service: str) -> bool:
    """Tắt/bật 1 network service (đổi interface -> IP mới)."""
    log(f"🔌 Đổi network service: {service}")
    run(["networksetup", "-setnetworkserviceenabled", service, "off"])
    time.sleep(6)
    run(["networksetup", "-setnetworkserviceenabled", service, "on"])
    time.sleep(12)
    return True


def check_ip_blocked() -> bool:
    """
    Kiểm tra IP hiện tại có bị Facebook chặn không.
    Trả về True = BỊ CHẶN, False = OK.
    """
    ip = get_public_ip()
    log(f"🌐 IP hiện tại: {ip or 'không lấy được'}")
    if not ip:
        return True

    try:
        from cookie_bridge import test_current_ip
        asyncio.run(test_current_ip())
    except Exception as e:
        log(f"⚠️ Lỗi kiểm tra: {e}")
        return True

    # test_current_ip in ra "BỊ CHẶN" -> parse output
    # Đơn giản hơn: kiểm tra trực tiếp bằng cách đếm arkose trong page
    return _last_check_blocked


# Biến toàn cục được set bởi wrapper
_last_check_blocked = True


async def _probe_blocked() -> bool:
    """Probe trực tiếp xem IP có bị chặn không."""
    from playwright.async_api import async_playwright
    from anti_detect import build_launch_kwargs, apply_anti_detect
    from multi_account_manager import get_account_profile_path
    import tempfile

    tmp = tempfile.mkdtemp(prefix="ipprobe_")
    try:
        async with async_playwright() as pw:
            kw = build_launch_kwargs(tmp, "nick1", headless=True, use_local_chrome=True,
                                    extra_args=["--no-sandbox", "--disable-dev-shm-usage",
                                                "--disable-blink-features=AutomationControlled"])
            for k in ("viewport", "screen", "device_scale_factor", "is_mobile", "has_touch"):
                kw.pop(k, None)
            try:
                ctx = await pw.chromium.launch_persistent_context(**kw)
            except Exception:
                kw.pop("executable_path", None)
                kw["channel"] = "chrome"
                ctx = await pw.chromium.launch_persistent_context(**kw)

            await apply_anti_detect(ctx, "nick1")
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=40000)
            await page.wait_for_timeout(5000)

            html = (await page.content()).lower()
            em = await page.locator("input[name='email'], input[id='email']").count()
            body = ""
            try:
                body = (await page.inner_text("body")).lower()
            except Exception:
                pass

            saved_profile = "dùng trang cá nhân khác" in body or "use another profile" in body
            blocked = ("arkose" in html or "matchkey" in html) and em == 0 and not saved_profile

            try:
                await ctx.close()
            except Exception:
                pass

            if em > 0:
                log("✅ IP này OK (thấy form đăng nhập)")
                return False
            if saved_profile:
                log("🟡 Màn hình hồ sơ đã lưu - có thể dùng được nhưng cần thử")
                return False
            log("❌ IP này bị chặn (Arkose)")
            return blocked
    except Exception as e:
        log(f"⚠️ Lỗi probe: {e}")
        return True


def rotate_ip(method: str = "wifi") -> bool:
    """Đổi IP theo phương thức chỉ định."""
    if method == "wifi":
        return toggle_wifi()

    if method == "services":
        services = list_network_services()
        if not services:
            log("⚠️ Không có network service nào.")
            return False
        for svc in services:
            if svc.lower().startswith("wi-fi") or svc.lower().startswith("wifi"):
                if disable_enable_service(svc):
                    return True
        return False

    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Chỉ kiểm tra IP hiện tại")
    parser.add_argument("--max-attempts", type=int, default=3, help="Số lần đổi IP tối đa")
    parser.add_argument("--method", default="wifi",
                        choices=["wifi", "services"], help="Cách đổi IP")
    parser.add_argument("--nick", default="", help="Chỉ export nick này")
    args = parser.parse_args()

    ip = get_public_ip()
    log(f"🌐 IP hiện tại: {ip or '?'}")

    blocked = asyncio.run(_probe_blocked())
    if args.check:
        print(f"\n{'❌ BỊ CHẶN' if blocked else '✅ KHÔNG BỊ CHẶN'}\n")
        sys.exit(1 if blocked else 0)

    if not blocked:
        log("✅ IP hiện tại dùng được -> export ngay.")
        from cookie_bridge import export_all
        res = asyncio.run(export_all(args.nick))
        ok = sum(1 for v in res.values() if v)
        print(f"\n📊 Kết quả: {ok}/{len(res)} thành công")
        sys.exit(0 if ok == len(res) and res else 1)

    # Bị chặn -> xoay IP
    log("🔄 Bắt đầu xoay IP...")
    for attempt in range(1, args.max_attempts + 1):
        log(f"--- Lần {attempt}/{args.max_attempts} ---")
        rotate_ip(args.method)
        new_ip = get_public_ip()
        log(f"   IP sau khi đổi: {new_ip or '?'}")
        if new_ip and new_ip == ip:
            log("   ⚠️  IP không đổi -> thử phương thức khác.")
            rotate_ip("services")
            new_ip = get_public_ip()

        blocked = asyncio.run(_probe_blocked())
        if not blocked:
            log(f"✅ Tìm được IP dùng được: {get_public_ip()}")
            from cookie_bridge import export_all
            res = asyncio.run(export_all(args.nick))
            ok = sum(1 for v in res.values() if v)
            print(f"\n📊 Kết quả export: {ok}/{len(res)} thành công")
            sys.exit(0 if ok == len(res) and res else 1)

        time.sleep(5)

    log("❌ Đã thử hết số lần đổi IP mà vẫn bị chặn.")
    log("   → Cần dùng proxy dân cưng, hoặc đợi 24-72h để Facebook 'quên' IP.")
    sys.exit(1)


if __name__ == "__main__":
    main()
