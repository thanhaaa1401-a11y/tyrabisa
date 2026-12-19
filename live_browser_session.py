"""
Live Browser Login Manager (Cloud Antidetect-style VNC/noVNC Remote Login).

Cho phép người dùng mở trực tiếp cửa sổ Chrome thật của từng nick (chạy qua Proxy riêng
của nick đó trên VPS) và điều khiển ngay từ điện thoại hoặc trình duyệt web thông qua
noVNC WebSocket stream, không phụ thuộc máy Mac ở nhà.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

from playwright.async_api import async_playwright

from anti_detect import apply_anti_detect, get_context_options, get_proxy_options, find_local_chrome
from multi_account_manager import (
    clean_singleton_lock_for_dir,
    get_account_credentials,
    get_account_profile_path,
    get_totp_code,
    load_accounts_config,
    modify_accounts_config,
)
from session_manager import (
    filter_session_cookies,
    load_session_cookies,
    reset_login_guard,
    save_session,
)

VNC_DISPLAY = ":99"
VNC_PORT = 5999
DESKTOP_SCREEN_GEOM = "1280x800x24"
MOBILE_SCREEN_GEOM = "520x920x24"
SESSION_IDLE_TIMEOUT_SEC = 900  # Tự động đóng sau 15 phút để tránh rò rỉ RAM
LIVE_PROFILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".live_profiles")
MOBILE_CHROME_UA = (
    "Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)


def get_live_profile_path(account_id: str) -> str:
    """Profile gọn nhẹ riêng cho Chrome Live (tránh treo do cache 1GB+ copy từ Mac)."""
    clean_id = (account_id or "nick1").lower().strip()
    return os.path.join(LIVE_PROFILES_DIR, clean_id)


def _kill_stale_profile_browsers_sync(profile_dir: str) -> None:
    """Dọn sạch các tiến trình Chrome/Chromium kẹt trên đúng profile_dir (chỉ match argv[0] là chrome/chromium)."""
    if not sys.platform.startswith("linux") or not profile_dir:
        return
    import signal
    norm_dir = os.path.normpath(profile_dir)
    my_pid = os.getpid()
    found_pids: List[int] = []
    try:
        for pid_str in os.listdir("/proc"):
            if not pid_str.isdigit():
                continue
            pid = int(pid_str)
            if pid == my_pid:
                continue
            try:
                raw = open(f"/proc/{pid}/cmdline", "rb").read()
                parts = [x.decode("utf-8", "ignore") for x in raw.split(b"\x00") if x]
                if not parts:
                    continue
                exe_name = os.path.basename(parts[0]).lower()
                if "chrome" not in exe_name and "chromium" not in exe_name:
                    continue
                joined = " ".join(parts)
                if f"--user-data-dir={norm_dir}" in joined or norm_dir in joined:
                    found_pids.append(pid)
            except Exception:
                continue
    except Exception:
        return

    for pid in found_pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    if found_pids:
        time.sleep(0.8)
        for pid in found_pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
        time.sleep(0.2)

    for fname in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        fp = os.path.join(norm_dir, fname)
        if os.path.islink(fp) or os.path.exists(fp):
            try:
                os.unlink(fp)
            except Exception:
                pass


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except Exception:
        return False


class LiveBrowserSessionManager:
    """Quản lý duy nhất 1 phiên trình duyệt Live tương tác (stream qua noVNC trên VPS)."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.active_account_id: str = ""
        self.playwright: Any = None
        self.context: Any = None
        self.page: Any = None
        self.started_at: float = 0.0
        self.last_activity: float = 0.0
        self.mobile_mode: bool = False
        self._current_screen_geom: str = ""
        self._procs: List[subprocess.Popen] = []
        self._watchdog_task: Optional[asyncio.Task] = None
        self._nav_task: Optional[asyncio.Task] = None
        self._auto_saved_key: Optional[tuple] = None

    def _persist_extracted_cookies(
        self,
        acc_id: str,
        all_cookies: List[dict],
        note: str = "live_browser_login",
    ) -> Optional[Dict[str, Any]]:
        """Lưu cookie c_user + xs đã trích xuất vào session_cache & cập nhật accounts_config."""
        fb_cookies = filter_session_cookies(all_cookies or [])
        c_user = next(
            (
                str(c.get("value", "")).strip()
                for c in fb_cookies
                if c.get("name") == "c_user" and str(c.get("value", "")).isdigit()
            ),
            "",
        )
        xs_val = next(
            (str(c.get("value", "")).strip() for c in fb_cookies if c.get("name") == "xs" and c.get("value")),
            "",
        )
        if not c_user or not xs_val:
            return None

        ok = save_session(
            acc_id,
            fb_cookies,
            c_user=c_user,
        )
        if not ok:
            return None
        reset_login_guard(acc_id)

        def _mark_ready(accounts: List[dict]):
            for a in accounts:
                if a.get("id") == acc_id:
                    a["status"] = "ready"
                    a["is_logged_in"] = True
                    a["c_user"] = c_user
                    a["status_label"] = "🟢 Đã đồng bộ (Live Browser)"
            return accounts

        modify_accounts_config(_mark_ready)
        try:
            from telegram_notifier import mark_account_logged_in
            mark_account_logged_in(acc_id)
        except Exception:
            pass
        try:
            import threading
            from multi_account_manager import fetch_and_cache_fb_profile
            threading.Thread(target=fetch_and_cache_fb_profile, args=(acc_id,), daemon=True).start()
        except Exception:
            pass

        self._auto_saved_key = (acc_id, c_user, xs_val)
        return {
            "account_id": acc_id,
            "c_user": c_user,
            "cookie_count": len(fb_cookies),
        }

    def _stop_display_processes_sync(self) -> None:
        """Dừng sạch Xvfb/fluxbox/x11vnc khi cần đổi kích thước màn hình (Mobile <-> PC)."""
        if not sys.platform.startswith("linux"):
            return
        import signal
        for p in self._procs:
            try:
                p.terminate()
                p.wait(timeout=1.2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._procs.clear()
        my_pid = os.getpid()
        for pid_str in os.listdir("/proc"):
            if not pid_str.isdigit() or int(pid_str) == my_pid:
                continue
            try:
                raw = open(f"/proc/{pid_str}/cmdline", "rb").read()
                parts = [x.decode("utf-8", "ignore") for x in raw.split(b"\x00") if x]
                if not parts:
                    continue
                exe = os.path.basename(parts[0]).lower()
                joined = " ".join(parts)
                if (exe == "xvfb" and VNC_DISPLAY in joined) or (exe == "x11vnc" and str(VNC_PORT) in joined) or exe == "fluxbox":
                    os.kill(int(pid_str), signal.SIGTERM)
            except Exception:
                continue
        time.sleep(0.3)
        for xp in ("/tmp/.X99-lock", "/tmp/.X11-unix/X99"):
            try:
                if os.path.exists(xp):
                    os.unlink(xp)
            except Exception:
                pass
        self._current_screen_geom = ""

    def _start_display_stack_sync(self, screen_geom: str = DESKTOP_SCREEN_GEOM) -> None:
        """Khởi động Xvfb + fluxbox + x11vnc (chỉ lắng nghe localhost) theo kích thước PC hoặc ĐT."""
        if not sys.platform.startswith("linux"):
            return

        if self._current_screen_geom and self._current_screen_geom != screen_geom:
            self._stop_display_processes_sync()

        env = dict(os.environ)
        env["DISPLAY"] = VNC_DISPLAY

        if os.path.exists("/tmp/.X99-lock"):
            try:
                lock_pid = int(open("/tmp/.X99-lock", "r").read().strip())
                os.kill(lock_pid, 0)
                if not self._current_screen_geom:
                    # Nếu Xvfb chạy từ phiên cũ với kích thước khác -> khởi tạo lại theo đúng screen_geom mới
                    cmd_str = open(f"/proc/{lock_pid}/cmdline", "rb").read().decode("utf-8", "ignore").replace("\x00", " ")
                    if screen_geom not in cmd_str:
                        self._stop_display_processes_sync()
            except Exception:
                for xp in ("/tmp/.X99-lock", "/tmp/.X11-unix/X99"):
                    try:
                        if os.path.exists(xp):
                            os.unlink(xp)
                    except Exception:
                        pass

        if not os.path.exists("/tmp/.X99-lock"):
            xvfb_bin = shutil.which("Xvfb") or "/usr/bin/Xvfb"
            p = subprocess.Popen(
                [xvfb_bin, VNC_DISPLAY, "-screen", "0", screen_geom, "-ac", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._procs.append(p)
            for _ in range(20):
                if os.path.exists("/tmp/.X11-unix/X99"):
                    break
                time.sleep(0.1)

        self._current_screen_geom = screen_geom

        flux_bin = shutil.which("fluxbox")
        if flux_bin:
            try:
                chk = subprocess.run(["pgrep", "-x", "fluxbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if chk.returncode != 0:
                    p_wm = subprocess.Popen(
                        [flux_bin],
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self._procs.append(p_wm)
                    time.sleep(0.3)
            except Exception:
                pass

        if not _is_port_open("127.0.0.1", VNC_PORT):
            x11vnc_bin = shutil.which("x11vnc") or "/usr/bin/x11vnc"
            p_vnc = subprocess.Popen(
                [
                    x11vnc_bin,
                    "-display",
                    VNC_DISPLAY,
                    "-rfbport",
                    str(VNC_PORT),
                    "-forever",
                    "-shared",
                    "-nopw",
                    "-localhost",
                    "-noxdamage",
                    "-quiet",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._procs.append(p_vnc)
            for _ in range(15):
                if _is_port_open("127.0.0.1", VNC_PORT):
                    break
                time.sleep(0.2)

    async def _watchdog_loop(self) -> None:
        try:
            while self.context is not None:
                await asyncio.sleep(15)
                if time.time() - self.last_activity > SESSION_IDLE_TIMEOUT_SEC:
                    await self.stop_session()
                    break
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def start_session(
        self,
        account_id: str,
        target_url: str = "",
        mobile_mode: bool = False,
    ) -> Dict[str, Any]:
        clean_id = (account_id or "nick1").lower().strip()
        is_mobile = bool(mobile_mode)

        from multi_account_manager import load_accounts_config
        acc_cfg = next((a for a in load_accounts_config() if a.get("id") == clean_id), None)
        is_logged_in = bool(
            acc_cfg
            and acc_cfg.get("status") == "ready"
            and acc_cfg.get("is_logged_in") is not False
            and acc_cfg.get("c_user")
        )
        if not is_logged_in and not get_proxy_options(clean_id):
            return {
                "status": "error",
                "code": "PROXY_REQUIRED",
                "message": f"Tài khoản {clean_id.upper()} chưa có Proxy. Vui lòng dán & lưu Proxy trước khi đăng nhập.",
            }

        desired_geom = MOBILE_SCREEN_GEOM if is_mobile else DESKTOP_SCREEN_GEOM
        resolved_url = (target_url or "").strip() or (
            "https://m.facebook.com/" if is_mobile else "https://www.facebook.com/"
        )

        async with self._lock:
            await self._stop_unlocked()

            if sys.platform.startswith("linux"):
                if not shutil.which("x11vnc") or not os.path.exists("/usr/share/novnc/vnc.html"):
                    return {
                        "status": "error",
                        "message": "VPS chưa cài xong x11vnc/novnc. Vui lòng thử lại sau vài giây.",
                    }
                await asyncio.to_thread(self._start_display_stack_sync, desired_geom)

            p_dir = get_live_profile_path(clean_id)
            os.makedirs(p_dir, exist_ok=True)
            await asyncio.to_thread(_kill_stale_profile_browsers_sync, p_dir)
            lock_ok, _, lock_msg = clean_singleton_lock_for_dir(p_dir)
            if not lock_ok:
                return {"status": "error", "message": f"Profile Live {clean_id} đang bận: {lock_msg}"}

            win_w, win_h = (520, 895) if is_mobile else (1280, 800)
            vp_w, vp_h = (504, 815) if is_mobile else (1260, 740)

            args = [
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--window-position=0,0",
                f"--window-size={win_w},{win_h}",
            ]
            if sys.platform.startswith("linux"):
                args.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])

            launch_kw: Dict[str, Any] = {
                "user_data_dir": p_dir,
                "headless": False,
                "ignore_default_args": ["--enable-automation"],
                "args": args,
                "timeout": 20000,
            }
            ctx_opts = get_context_options(clean_id)
            launch_kw.update(ctx_opts)
            if is_mobile:
                # Chỉ dùng giao diện mobile cho cửa sổ đăng nhập trên ĐT;
                # khi bot chạy đăng bài vẫn lấy fingerprint PC từ anti_detect.py
                launch_kw["user_agent"] = MOBILE_CHROME_UA
                launch_kw["viewport"] = {"width": vp_w, "height": vp_h}
                launch_kw["screen"] = {"width": vp_w, "height": vp_h}
                launch_kw["device_scale_factor"] = 1
                launch_kw["is_mobile"] = True
                launch_kw["has_touch"] = True
            else:
                launch_kw["viewport"] = {"width": vp_w, "height": vp_h}

            if sys.platform.startswith("linux"):
                launch_kw["env"] = {
                    **os.environ,
                    "DISPLAY": VNC_DISPLAY,
                    "HOME": os.environ.get("HOME") or "/root",
                    "DBUS_SESSION_BUS_ADDRESS": "disabled:",
                }
            else:
                chrome_bin = find_local_chrome()
                if chrome_bin:
                    launch_kw["executable_path"] = chrome_bin

            proxy_opts = get_proxy_options(clean_id)
            if proxy_opts:
                launch_kw["proxy"] = proxy_opts

            try:
                self.playwright = await async_playwright().start()
                self.context = await self.playwright.chromium.launch_persistent_context(**launch_kw)

                if not is_mobile:
                    await apply_anti_detect(self.context, clean_id)

                # Chặn popup Passkey / Security Key ("Use your security key with accounts.meta.com")
                # khi chạm vào ô Email/SĐT trên m.facebook.com
                try:
                    await self.context.add_init_script(r"""
(() => {
  try {
    if (window.PublicKeyCredential) {
      PublicKeyCredential.isConditionalMediationAvailable = async () => false;
      PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable = async () => false;
    }
    if (navigator.credentials && navigator.credentials.get) {
      const _origGet = navigator.credentials.get.bind(navigator.credentials);
      navigator.credentials.get = function(options) {
        if (options && options.publicKey) {
          return Promise.reject(new DOMException("NotAllowedError", "NotAllowedError"));
        }
        return _origGet(options);
      };
    }
  } catch (e) {}
})();
""")
                except Exception:
                    pass

                # Nạp sẵn cookie hiện có (nếu chỉ cần vượt checkpoint 2FA tiếp thay vì gõ lại từ đầu)
                saved_cookies = load_session_cookies(clean_id)
                if saved_cookies:
                    try:
                        await self.context.add_cookies(saved_cookies)
                    except Exception:
                        pass

                # Chỉ giữ 1 tab active trên màn hình (đóng các tab cũ khôi phục từ phiên trước để không che mất m.facebook.com)
                pages = list(self.context.pages)
                if len(pages) > 1:
                    self.page = pages[-1]
                    for old_p in pages[:-1]:
                        try:
                            await old_p.close()
                        except Exception:
                            pass
                elif pages:
                    self.page = pages[0]
                else:
                    self.page = await self.context.new_page()

                try:
                    await self.page.bring_to_front()
                except Exception:
                    pass

                async def _nav_target(pg: Any, url: str) -> None:
                    try:
                        await pg.bring_to_front()
                        if sys.platform.startswith("linux") and shutil.which("xdotool"):
                            try:
                                env_x = {**os.environ, "DISPLAY": VNC_DISPLAY}
                                subprocess.run(
                                    ["xdotool", "search", "--onlyvisible", "--class", "chrome", "windowmove", "0", "0", "windowsize", str(win_w), str(win_h)],
                                    env=env_x,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    timeout=2,
                                )
                            except Exception:
                                pass
                        await pg.goto(url, wait_until="domcontentloaded", timeout=25000)
                        await pg.bring_to_front()
                    except Exception:
                        pass

                self._nav_task = asyncio.create_task(_nav_target(self.page, resolved_url))

                self.active_account_id = clean_id
                self.mobile_mode = is_mobile
                now = time.time()
                self.started_at = now
                self.last_activity = now
                self._watchdog_task = asyncio.create_task(self._watchdog_loop())

                return {
                    "status": "ok",
                    "account_id": clean_id,
                    "mobile_mode": is_mobile,
                    "target_url": resolved_url,
                    "has_proxy": bool(proxy_opts),
                    "proxy_server": (proxy_opts or {}).get("server", ""),
                    "novnc_url": "/novnc/vnc_lite.html?scale=true&path=novnc/websockify",
                }
            except Exception as err:
                await self._stop_unlocked()
                short_err = str(err).splitlines()[0][:180]
                return {"status": "error", "message": f"Không thể mở trình duyệt Live: {short_err}"}

    async def get_status(self) -> Dict[str, Any]:
        if not self.context or not self.active_account_id:
            return {"active": False, "account_id": "", "logged_in": False, "c_user": ""}

        self.last_activity = time.time()
        c_user = ""
        xs_val = ""
        has_xs = False
        url = ""
        cookies: List[dict] = []
        try:
            if self.page and not self.page.is_closed():
                url = self.page.url or ""
            cookies = await self.context.cookies(["https://www.facebook.com", "https://m.facebook.com"])
            for c in cookies:
                if c.get("name") == "c_user" and str(c.get("value", "")).isdigit():
                    c_user = str(c["value"]).strip()
                elif c.get("name") == "xs" and c.get("value"):
                    xs_val = str(c["value"]).strip()
                    has_xs = True
        except Exception:
            pass

        is_login_or_cp = any(
            k in url.lower()
            for k in ("login", "checkpoint", "two_step", "two_factor", "recover")
        )
        logged_in = bool(c_user and has_xs and not is_login_or_cp)
        auto_saved = False
        if logged_in and self._auto_saved_key != (self.active_account_id, c_user, xs_val):
            saved_info = self._persist_extracted_cookies(
                self.active_account_id,
                cookies,
                note="live_browser_auto",
            )
            auto_saved = bool(saved_info)
        elif logged_in and self._auto_saved_key == (self.active_account_id, c_user, xs_val):
            auto_saved = True

        return {
            "active": True,
            "account_id": self.active_account_id,
            "url": url,
            "c_user": c_user,
            "logged_in": logged_in,
            "auto_saved": auto_saved,
            "uptime_sec": int(time.time() - self.started_at) if self.started_at else 0,
        }

    async def auto_fill_credentials(self) -> Dict[str, Any]:
        """Điền hộ tài khoản/mật khẩu hoặc mã OTP 6 số đang lưu vào màn hình Chrome Live."""
        if not self.context or not self.page or self.page.is_closed():
            return {"status": "error", "message": "Chưa có cửa sổ trình duyệt Live nào đang mở."}

        self.last_activity = time.time()
        creds = get_account_credentials(self.active_account_id)
        fb_acc = (creds.get("fb_account") or "").strip()
        fb_pwd = (creds.get("fb_password") or "").strip()
        secret = (creds.get("two_factor_secret") or "").strip()

        page = self.page
        try:
            # 1. Kiểm tra nếu đang ở ô nhập mã 2FA (approvals_code / numeric input)
            otp_loc = page.locator(
                "input[name='approvals_code'], input[id='approvals_code'], "
                "input[inputmode='numeric'], input[autocomplete='one-time-code']"
            ).first
            if await otp_loc.count() > 0 and await otp_loc.is_visible(timeout=600):
                if not secret:
                    return {"status": "warning", "message": "Đang ở bước 2FA nhưng nick chưa cài Mã khóa 2FA Secret Key."}
                code = get_totp_code(secret)
                if not code:
                    return {"status": "warning", "message": "Không sinh được mã OTP từ 2FA Secret Key."}
                await otp_loc.click()
                await otp_loc.fill("")
                await otp_loc.type(code, delay=65)
                for sel in ("button[type='submit']", "button:has-text('Tiếp tục')", "div[role='button']:has-text('Tiếp tục')"):
                    btn = page.locator(sel).first
                    if await btn.count() > 0 and await btn.is_visible(timeout=500):
                        await btn.click()
                        break
                return {"status": "ok", "message": f"✅ Đã điền mã 2FA ({code}) vào trình duyệt Live!"}

            # 2. Kiểm tra form Email / Password
            email_loc = page.locator("input[name='email'], input[id='email']").first
            pwd_loc = page.locator("input[name='pass'], input[id='pass'], input[type='password']").first
            filled_any = False
            if fb_acc and await email_loc.count() > 0 and await email_loc.is_visible(timeout=600):
                await email_loc.click()
                await email_loc.fill("")
                await email_loc.type(fb_acc, delay=45)
                filled_any = True
            if fb_pwd and await pwd_loc.count() > 0 and await pwd_loc.is_visible(timeout=600):
                await pwd_loc.click()
                await pwd_loc.fill("")
                await pwd_loc.type(fb_pwd, delay=50)
                filled_any = True

            if filled_any:
                login_btn = page.locator("button[name='login'], button[type='submit']").first
                if await login_btn.count() > 0 and await login_btn.is_visible(timeout=600):
                    await login_btn.click()
                return {"status": "ok", "message": "✅ Đã điền Email/SĐT & Mật khẩu vào trình duyệt Live!"}

            return {
                "status": "warning",
                "message": "Không thấy ô nhập tài khoản hay mã 2FA trên màn hình hiện tại (bạn có thể bấm trực tiếp trên khung hình).",
            }
        except Exception as err:
            return {"status": "error", "message": f"Lỗi điền tự động: {err}"}

    async def send_text_or_key(self, text: str = "", press_enter: bool = False, backspace_count: int = 0) -> Dict[str, Any]:
        """Gửi trực tiếp văn bản/mã OTP/Enter từ bàn phím điện thoại vào ô nhập liệu trên Chrome Live."""
        if not self.context or not self.page or self.page.is_closed():
            return {"status": "error", "message": "Chưa có cửa sổ trình duyệt Live nào đang mở."}

        self.last_activity = time.time()
        try:
            await self.page.bring_to_front()

            # Kiểm tra xem Chrome Live có đang focus vào đúng ô nhập liệu chưa;
            # nếu lỡ bấm hụt ra ngoài (focus ở BODY), tự động tìm và chọn đúng ô đang trống (OTP / Email / Mật khẩu)
            has_input_focus = False
            try:
                has_input_focus = bool(await self.page.evaluate("""() => {
                    const el = document.activeElement;
                    if (!el) return false;
                    const tag = (el.tagName || '').toUpperCase();
                    return tag === 'INPUT' || tag === 'TEXTAREA' || !!el.isContentEditable;
                }"""))
            except Exception:
                has_input_focus = False

            if not has_input_focus and (text or backspace_count):
                smart_selectors = [
                    "input[name='approvals_code']",
                    "input[id='approvals_code']",
                    "input[inputmode='numeric']",
                    "input[autocomplete='one-time-code']",
                ]
                # Nếu chưa điền email/SĐT -> ưu tiên email; nếu email đã có chữ -> ưu tiên ô Mật khẩu
                try:
                    email_val = await self.page.evaluate("""() => {
                        const e = document.querySelector("input[name='email'], input[id='email'], input[id='m_login_email']");
                        return e ? (e.value || '').trim() : '';
                    }""")
                except Exception:
                    email_val = ""
                if not email_val:
                    smart_selectors.extend([
                        "input[name='email']",
                        "input[id='m_login_email']",
                        "input[name='pass']",
                        "input[type='password']",
                    ])
                else:
                    smart_selectors.extend([
                        "input[name='pass']",
                        "input[id='m_login_password']",
                        "input[type='password']",
                        "input[name='email']",
                    ])

                for sel in smart_selectors:
                    try:
                        loc = self.page.locator(sel).first
                        if await loc.count() > 0 and await loc.is_visible(timeout=400):
                            await loc.click()
                            has_input_focus = True
                            break
                    except Exception:
                        continue

                if not has_input_focus:
                    return {
                        "status": "warning",
                        "message": "⚠️ Chưa thấy ô nhập liệu nào được chọn trên Facebook. Hãy chạm vào ô cần gõ rồi bấm Gửi lại.",
                    }

            for _ in range(max(0, min(50, int(backspace_count or 0)))):
                await self.page.keyboard.press("Backspace")
            if text:
                if any(ord(ch) > 127 for ch in text):
                    await self.page.keyboard.insert_text(text)
                else:
                    await self.page.keyboard.type(text, delay=35)
            if press_enter:
                await asyncio.sleep(0.12)
                await self.page.keyboard.press("Enter")
            return {"status": "ok", "message": "Đã gửi nội dung tới trình duyệt Live."}
        except Exception as err:
            return {"status": "error", "message": f"Lỗi gửi phím: {err}"}

    async def scroll_page(self, direction: str = "down", amount: int = 460) -> Dict[str, Any]:
        """Cuộn trang trình duyệt Live lên/xuống (hữu ích trên điện thoại khi vuốt noVNC không cuộn được)."""
        if not self.context or not self.page or self.page.is_closed():
            return {"status": "error", "message": "Chưa có cửa sổ trình duyệt Live nào đang mở."}

        self.last_activity = time.time()
        clean_dir = (direction or "down").lower().strip()
        step = max(120, min(1500, int(amount or 460)))
        delta_y = -step if clean_dir == "up" else step

        try:
            vp = self.page.viewport_size or ({"width": 504, "height": 815} if self.mobile_mode else {"width": 1260, "height": 740})
            cx = max(40, int(vp.get("width", 500) // 2))
            cy = max(80, int(vp.get("height", 700) // 2))
            await self.page.mouse.move(cx, cy)
            await self.page.mouse.wheel(0, delta_y)
            return {"status": "ok", "direction": clean_dir, "delta_y": delta_y}
        except Exception as err:
            return {"status": "error", "message": f"Lỗi cuộn trang: {err}"}

    async def save_and_finish(self) -> Dict[str, Any]:
        """Trích xuất cookie phiên vừa đăng nhập thành công, lưu vào hệ thống và đóng Live Browser."""
        if not self.context or not self.active_account_id:
            return {"status": "error", "message": "Không có phiên trình duyệt Live nào đang mở."}

        acc_id = self.active_account_id
        try:
            all_cookies = await self.context.cookies(["https://www.facebook.com", "https://m.facebook.com"])
            saved = self._persist_extracted_cookies(acc_id, all_cookies, note="live_browser_login")
            if not saved:
                return {
                    "status": "warning",
                    "message": "Chưa phát hiện cookie đăng nhập (c_user / xs). Hãy hoàn tất đăng nhập Facebook trên màn hình Live rồi bấm lại nút Lưu Phiên.",
                }

            await self.stop_session()
            return {
                "status": "ok",
                "account_id": acc_id,
                "c_user": saved["c_user"],
                "cookie_count": saved["cookie_count"],
                "message": f"🎉 Đã lưu phiên {acc_id.upper()} (UID: {saved['c_user']}, {saved['cookie_count']} cookies) thành công!",
            }
        except Exception as err:
            return {"status": "error", "message": f"Lỗi lưu phiên: {err}"}

    async def stop_session(self) -> Dict[str, Any]:
        async with self._lock:
            saved_info = await self._stop_unlocked()
            return {
                "status": "ok",
                "auto_saved": bool(saved_info),
                "c_user": (saved_info or {}).get("c_user", ""),
                "message": (
                    f"Đã tự lưu phiên (UID: {saved_info['c_user']}) & đóng trình duyệt Live."
                    if saved_info
                    else "Đã đóng trình duyệt Live."
                ),
            }

    async def _stop_unlocked(self) -> Optional[Dict[str, Any]]:
        if self._nav_task and not self._nav_task.done():
            self._nav_task.cancel()
            self._nav_task = None
        if self._watchdog_task and not self._watchdog_task.done():
            self._watchdog_task.cancel()
            self._watchdog_task = None

        acc_id = self.active_account_id
        saved_info: Optional[Dict[str, Any]] = None
        if self.context:
            if acc_id:
                try:
                    url = self.page.url if (self.page and not self.page.is_closed()) else ""
                    is_login_or_cp = any(
                        k in (url or "").lower()
                        for k in ("login", "checkpoint", "two_step", "two_factor", "recover")
                    )
                    all_cookies = await self.context.cookies(["https://www.facebook.com", "https://m.facebook.com"])
                    c_user_cur = next(
                        (str(c.get("value", "")).strip() for c in all_cookies if c.get("name") == "c_user" and str(c.get("value", "")).isdigit()),
                        "",
                    )
                    xs_cur = next(
                        (str(c.get("value", "")).strip() for c in all_cookies if c.get("name") == "xs" and c.get("value")),
                        "",
                    )
                    if not is_login_or_cp and self._auto_saved_key != (acc_id, c_user_cur, xs_cur):
                        saved_info = self._persist_extracted_cookies(acc_id, all_cookies, note="live_browser_stop_autosave")
                except Exception:
                    pass
            try:
                await self.context.close()
            except Exception:
                pass
            self.context = None
        self.page = None

        if self.playwright:
            try:
                await self.playwright.stop()
            except Exception:
                pass
            self.playwright = None

        for p in self._procs:
            try:
                p.terminate()
                p.wait(timeout=1.5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._procs.clear()

        if acc_id:
            try:
                clean_singleton_lock_for_dir(get_live_profile_path(acc_id))
                clean_singleton_lock_for_dir(get_account_profile_path(acc_id))
            except Exception:
                pass
        self.active_account_id = ""
        self.started_at = 0.0
        self.last_activity = 0.0
        self._auto_saved_key = None
        return saved_info


live_session_manager = LiveBrowserSessionManager()


async def sync_live_profile_session(account_id: str) -> Optional[Dict[str, Any]]:
    """
    Đồng bộ cookie từ .live_profiles/<account_id> vào session_cache nếu Live Profile
    đang giữ phiên c_user + xs hợp lệ mà session_cache chưa được cập nhật.
    """
    clean_id = (account_id or "nick1").lower().strip()
    mgr = live_session_manager

    # Trường hợp 1: trình duyệt Live của đúng nick này đang mở
    if mgr.context and mgr.active_account_id == clean_id:
        try:
            url = mgr.page.url if (mgr.page and not mgr.page.is_closed()) else ""
            is_login_or_cp = any(
                k in (url or "").lower()
                for k in ("login", "checkpoint", "two_step", "two_factor", "recover")
            )
            if not is_login_or_cp:
                cks = await mgr.context.cookies(["https://www.facebook.com", "https://m.facebook.com"])
                return mgr._persist_extracted_cookies(clean_id, cks, note="live_profile_sync")
        except Exception:
            return None
        return None

    # Trường hợp 2: trình duyệt Live đã đóng, kiểm tra nhanh SQLite Cookies của .live_profiles/<nick>
    p_dir = get_live_profile_path(clean_id)
    if not os.path.isdir(p_dir):
        return None

    try:
        from profile_session import find_cookie_db, read_cookie_rows
        db_path = find_cookie_db(p_dir)
        if not db_path:
            return None
        rows = read_cookie_rows(p_dir)
        has_c = "c_user" in rows and not rows["c_user"].get("expired")
        has_x = "xs" in rows and not rows["xs"].get("expired")
        if not (has_c and has_x):
            return None
    except Exception:
        return None

    async with mgr._lock:
        # Không mở đè nếu trong lúc chờ lock có phiên Live khác mở đúng nick này
        if mgr.context and mgr.active_account_id == clean_id:
            try:
                cks = await mgr.context.cookies(["https://www.facebook.com", "https://m.facebook.com"])
                return mgr._persist_extracted_cookies(clean_id, cks, note="live_profile_sync")
            except Exception:
                return None

        await asyncio.to_thread(_kill_stale_profile_browsers_sync, p_dir)
        lock_ok, _, _ = clean_singleton_lock_for_dir(p_dir)
        if not lock_ok:
            return None

        pw = None
        ctx = None
        try:
            launch_kw: Dict[str, Any] = {
                "user_data_dir": p_dir,
                "headless": True,
                "args": ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
                if sys.platform.startswith("linux")
                else ["--no-first-run"],
                "timeout": 15000,
            }
            if sys.platform.startswith("linux"):
                launch_kw["env"] = {
                    **os.environ,
                    "HOME": os.environ.get("HOME") or "/root",
                    "DBUS_SESSION_BUS_ADDRESS": "disabled:",
                }
            else:
                chrome_bin = find_local_chrome()
                if chrome_bin:
                    launch_kw["executable_path"] = chrome_bin

            pw = await async_playwright().start()
            ctx = await pw.chromium.launch_persistent_context(**launch_kw)
            cks = await ctx.cookies(["https://www.facebook.com", "https://m.facebook.com"])
            return mgr._persist_extracted_cookies(clean_id, cks, note="live_profile_sync")
        except Exception:
            return None
        finally:
            if ctx:
                try:
                    await ctx.close()
                except Exception:
                    pass
            if pw:
                try:
                    await pw.stop()
                except Exception:
                    pass
            try:
                clean_singleton_lock_for_dir(p_dir)
            except Exception:
                pass


def should_sync_live_profile(account_id: str, probe_alive: bool = False) -> bool:
    """Kiểm tra nhanh xem có nên trích xuất lại cookie từ .live_profiles/<nick> không."""
    clean_id = (account_id or "nick1").lower().strip()
    if live_session_manager.context and live_session_manager.active_account_id == clean_id:
        return True
    p_dir = get_live_profile_path(clean_id)
    if not os.path.isdir(p_dir):
        return False
    try:
        from profile_session import find_cookie_db, read_cookie_rows
        from session_manager import get_session_file
        db_path = find_cookie_db(p_dir)
        if not db_path:
            return False
        rows = read_cookie_rows(p_dir)
        if not ("c_user" in rows and not rows["c_user"].get("expired") and "xs" in rows and not rows["xs"].get("expired")):
            return False
        if not probe_alive:
            return True
        sess_file = get_session_file(clean_id)
        if not os.path.exists(sess_file):
            return True
        return os.path.getmtime(db_path) > os.path.getmtime(sess_file)
    except Exception:
        return False
