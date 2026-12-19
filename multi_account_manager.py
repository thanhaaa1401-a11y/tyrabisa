"""
Module Quản Lý Đa Tài Khoản Facebook (3 Nicks)
Cung cấp các chức năng:
1. Quản lý hồ sơ Chrome độc lập (.chrome_user_data, .chrome_nick2, .chrome_nick3).
2. Kiểm tra trạng thái đăng nhập Facebook của từng nick (Active / Chưa đăng nhập).
3. Mở trình duyệt đăng nhập trực tiếp trên máy Mac cho từng nick 1 lần duy nhất.
4. Quản lý và cung cấp BrowserContext riêng biệt cho Playwright bot.
"""

import asyncio
import datetime
import errno
import fcntl
import json
import logging
import os

logger = logging.getLogger("multi_account_manager")
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from playwright.async_api import BrowserContext, Playwright, async_playwright

from profile_session import (
    find_cookie_db,
    read_cookie_rows,
    read_profile_session,
    describe_session,
    profile_has_live_session,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_CONFIG_FILE = os.path.join(BASE_DIR, "accounts_config.json")

DEFAULT_ACCOUNTS = [
    {
        "id": "nick1",
        "name": "Nick 1 (Chính)",
        "profile_dir": ".chrome_user_data",
        "fb_account": "",
        "fb_password": "",
        "two_factor_secret": "",
        "auto_login_enabled": True,
        "status": "ready",
        "status_label": "Chưa kiểm tra",
        "user_name": ""
    },
    {
        "id": "nick2",
        "name": "Nick 2 (Vệ tinh 1)",
        "profile_dir": ".chrome_nick2",
        "fb_account": "",
        "fb_password": "",
        "two_factor_secret": "",
        "auto_login_enabled": True,
        "status": "not_logged_in",
        "status_label": "Chưa đăng nhập",
        "user_name": ""
    },
    {
        "id": "nick3",
        "name": "Nick 3 (Vệ tinh 2)",
        "profile_dir": ".chrome_nick3",
        "fb_account": "",
        "fb_password": "",
        "two_factor_secret": "",
        "auto_login_enabled": True,
        "status": "not_logged_in",
        "status_label": "Chưa đăng nhập",
        "user_name": ""
    }
]


def get_totp_code(secret: str) -> str:
    """
    Tạo mã xác thực 2 bước (TOTP 6 số - RFC 6238) từ Base32 Secret Key.
    Không yêu cầu thư viện bên ngoài (dùng chuẩn Python: hmac, hashlib, struct, base64).
    """
    if not secret:
        return ""
    try:
        import base64
        import hashlib
        import hmac
        import struct
        import time

        clean_secret = secret.replace(" ", "").replace("-", "").strip().upper()
        missing_padding = len(clean_secret) % 8
        if missing_padding:
            clean_secret += "=" * (8 - missing_padding)

        key = base64.b32decode(clean_secret, casefold=True)
        counter = int(time.time() // 30)
        counter_bytes = struct.pack(">Q", counter)
        mac = hmac.new(key, counter_bytes, hashlib.sha1).digest()
        offset = mac[-1] & 0x0F
        code_int = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
        return str(code_int % 1000000).zfill(6)
    except Exception as e:
        print(f"Lỗi khi tạo mã TOTP: {e}")
        return ""


def get_account_credentials(account_id: str) -> dict:
    """Lấy thông tin tài khoản đăng nhập tự động"""
    accounts = load_accounts_config()
    for a in accounts:
        if a.get("id") == account_id:
            return {
                "fb_account": a.get("fb_account", "") or "",
                "fb_password": a.get("fb_password", "") or "",
                "two_factor_secret": a.get("two_factor_secret", "") or "",
                "auto_login_enabled": a.get("auto_login_enabled", True),
                "proxy": a.get("proxy", "") or "",
                "user_agent": a.get("user_agent", "") or "",
            }
    return {"fb_account": "", "fb_password": "", "two_factor_secret": "", "auto_login_enabled": True,
            "proxy": "", "user_agent": ""}


def get_account_proxy(account_id: str) -> dict:
    """
    Lấy cấu hình proxy cho 1 nick (dùng để né Arkose trên IP datacenter).

    Ưu tiên:
      1. Proxy riêng của nick trong accounts_config.json
      2. Proxy chung trong file proxy_config.json
      3. Biến môi trường HTTP_PROXY / HTTPS_PROXY

    Format proxy chuẩn: "http://user:pass@host:port" hoặc "socks5://host:port"
    Trả về dict {"server":..., "username":..., "password":...} hoặc {} nếu không có.
    """
    proxy_url = ""
    accounts = load_accounts_config()
    for a in accounts:
        if a.get("id") == account_id:
            proxy_url = (a.get("proxy") or "").strip()
            break

    if not proxy_url:
        try:
            pf = os.path.join(BASE_DIR, "proxy_config.json")
            if os.path.exists(pf):
                with open(pf, "r", encoding="utf-8") as f:
                    pcfg = json.load(f)
                if isinstance(pcfg, dict):
                    proxy_url = (pcfg.get(account_id) or pcfg.get("default") or "").strip()
                elif isinstance(pcfg, list) and pcfg:
                    proxy_url = str(pcfg[0]).strip()
        except Exception:
            pass

    if not proxy_url:
        # CHỈ dùng biến môi trường khi KHÔNG có file cấu hình proxy.
        # (Nếu proxy_config.json tồn tại nhưng để trống -> cố ý không dùng proxy.)
        has_cfg_file = False
        try:
            has_cfg_file = os.path.exists(os.path.join(BASE_DIR, "proxy_config.json"))
        except Exception:
            pass
        if not has_cfg_file:
            proxy_url = (os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or "").strip()

    if not proxy_url:
        return {}

    return parse_proxy_url(proxy_url)


def normalize_proxy_url(proxy_url: str) -> str:
    """
    Chuẩn hóa chuỗi Proxy về dạng URI chuẩn ``scheme://user:pass@host:port`` hoặc ``scheme://host:port``.
    Hỗ trợ các định dạng phổ biến từ nhà cung cấp VN (Home Proxy, TinProxy, KiotProxy...):
      - ``14.187.141.217:30568:user:pass``
      - ``proxy07009.jproxy.id.vn:30568:user:pass``
      - ``http://14.187.141.217:30568:user:pass``
      - ``http://user:pass@14.187.141.217:30568``
      - ``14.187.141.217:30568``
    """
    raw = (proxy_url or "").strip()
    if not raw:
        return ""

    from urllib.parse import quote
    if "://" in raw:
        scheme, body = raw.split("://", 1)
        scheme = scheme.lower().strip() or "http"
    else:
        scheme, body = "http", raw

    body = body.strip().rstrip("/")
    if not body:
        return ""

    # Dạng host:port:user:pass (cả khi password chứa ký tự '@')
    if body.count(":") >= 3:
        parts = body.split(":", 3)
        host, port_s, user, pwd = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip()
        if host and "@" not in host and port_s.isdigit() and 1 <= int(port_s) <= 65535:
            return f"{scheme}://{quote(user, safe='')}:{quote(pwd, safe='')}@{host}:{port_s}"

    return f"{scheme}://{body}"


def parse_proxy_url(proxy_url: str) -> dict:
    """Chuyển URL proxy thành dict mà Playwright mong đợi."""
    if not proxy_url:
        return {}
    try:
        from urllib.parse import unquote, urlparse
        raw = normalize_proxy_url(proxy_url)
        if not raw:
            return {}
        p = urlparse(raw)
        if not p.hostname:
            return {}
        server = f"{p.scheme}://{p.hostname}"
        if p.port:
            server += f":{p.port}"
        out = {"server": server}
        if p.username is not None:
            out["username"] = unquote(p.username)
        if p.password is not None:
            out["password"] = unquote(p.password)
        return out
    except Exception:
        return {}


_ACCOUNTS_CONFIG_THREAD_LOCK = threading.RLock()
ACCOUNTS_CONFIG_LOCK_FILE = os.path.join(BASE_DIR, "accounts_config.json.lock")
_ACCOUNTS_CONFIG_LOCAL = threading.local()


class AccountsConfigLock:
    """
    Khóa đồng bộ đa tiến trình (Inter-Process) và đa luồng (Thread-safe, Reentrant) cho accounts_config.json.
    - Kết hợp fcntl.flock (bảo vệ giữa các tiến trình Linux/macOS độc lập) và threading.RLock.
    - Hỗ trợ reentrant lock qua threading.local để không bị deadlock khi hàm lồng nhau.
    - Chống lost update và race condition giữa FastAPI server, bot engine, và watchdog.
    """
    def __init__(self, exclusive: bool = True, timeout: float = 5.0):
        self.exclusive = exclusive
        self.timeout = timeout
        self.fd = None
        self.is_nested = False

    def __enter__(self):
        _ACCOUNTS_CONFIG_THREAD_LOCK.acquire()
        if getattr(_ACCOUNTS_CONFIG_LOCAL, "locked", False):
            self.is_nested = True
            return self

        try:
            self.fd = os.open(ACCOUNTS_CONFIG_LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                os.chmod(ACCOUNTS_CONFIG_LOCK_FILE, 0o600)
            except Exception:
                pass
            flag = fcntl.LOCK_EX if self.exclusive else fcntl.LOCK_SH
            deadline = time.time() + self.timeout
            while True:
                try:
                    fcntl.flock(self.fd, flag | fcntl.LOCK_NB)
                    break
                except (BlockingIOError, OSError):
                    if time.time() >= deadline:
                        raise TimeoutError(f"Không thể lấy lock accounts_config.json sau {self.timeout}s")
                    time.sleep(0.05)
            _ACCOUNTS_CONFIG_LOCAL.locked = True
            return self
        except Exception:
            if getattr(self, "fd", None) is not None:
                try:
                    os.close(self.fd)
                except Exception:
                    pass
                self.fd = None
            _ACCOUNTS_CONFIG_THREAD_LOCK.release()
            raise

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if self.is_nested:
                return
            _ACCOUNTS_CONFIG_LOCAL.locked = False
            if getattr(self, "fd", None) is not None:
                try:
                    fcntl.flock(self.fd, fcntl.LOCK_UN)
                except Exception:
                    pass
                try:
                    os.close(self.fd)
                except Exception:
                    pass
                self.fd = None
        finally:
            _ACCOUNTS_CONFIG_THREAD_LOCK.release()


def modify_accounts_config(updater_fn: Callable[[List[dict]], Optional[Any]]) -> bool:
    """
    Thực hiện transaction Read-Modify-Write nguyên tử dưới một exclusive lock duy nhất.
    - Giữ AccountsConfigLock(exclusive=True) xuyên suốt từ lúc đọc, gọi updater_fn, đến lúc ghi.
    - Chống hoàn toàn lost update khi nhiều tiến trình / thread cùng cập nhật accounts_config.json.
    - updater_fn nhận vào danh sách accounts hiện tại, sửa đổi trực tiếp (in-place) hoặc trả về danh sách mới.
    - Nếu updater_fn trả về False, transaction bị hủy và không ghi đè.
    """
    with AccountsConfigLock(exclusive=True, timeout=10.0):
        # 1. Đọc dữ liệu mới nhất trực tiếp dưới exclusive lock
        accounts = []
        if os.path.exists(ACCOUNTS_CONFIG_FILE):
            try:
                with open(ACCOUNTS_CONFIG_FILE, "r", encoding="utf-8") as f:
                    accounts = json.load(f)
            except Exception as e:
                print(f"❌ Lỗi đọc accounts_config.json trong transaction: {e}")
                return False
        else:
            accounts = list(DEFAULT_ACCOUNTS)

        acc_ids = {a.get("id") for a in accounts}
        for def_acc in DEFAULT_ACCOUNTS:
            if def_acc["id"] not in acc_ids:
                accounts.append(def_acc)

        # 2. Thực thi hàm sửa đổi nghiệp vụ
        try:
            res = updater_fn(accounts)
            if res is False:
                return False
            final_accounts = res if (isinstance(res, list)) else accounts
        except Exception as fn_err:
            print(f"❌ Lỗi trong updater_fn của modify_accounts_config: {fn_err}")
            return False

        # 3. Ghi dữ liệu nguyên tử trong cùng exclusive lock
        return save_accounts_config(final_accounts)


def mask_proxy_url(proxy_url: str) -> str:
    """Che mật khẩu trong URL proxy để hiển thị an toàn trên UI (giữ nguyên host:port)."""
    raw = normalize_proxy_url(proxy_url)
    if not raw:
        return ""
    if "@" in raw and "://" in raw:
        scheme, rest = raw.split("://", 1)
        auth, host = rest.rsplit("@", 1)
        if ":" in auth:
            from urllib.parse import unquote
            user = unquote(auth.split(":", 1)[0])
            return f"{scheme}://{user}:***@{host}"
    return raw


def fetch_and_cache_fb_profile(account_id: str) -> dict:
    """
    Lấy tên hiển thị và ảnh đại diện Facebook thật từ phiên đang đăng nhập,
    tải ảnh về static/avatars/<account_id>.jpg và lưu user_name/avatar_url vào accounts_config.
    """
    import re
    import requests
    from session_manager import load_session
    from anti_detect import load_fingerprint

    clean_id = (account_id or "nick1").lower().strip()
    data = load_session(clean_id)
    if not data or not data.get("cookies"):
        return {}

    cookies_dict = {
        c["name"]: c["value"]
        for c in data.get("cookies", [])
        if c.get("name") and c.get("value")
    }
    if not cookies_dict.get("c_user") or not cookies_dict.get("xs"):
        return {}

    proxies = None
    try:
        px = get_account_proxy(clean_id)
        if px and px.get("server"):
            srv = px["server"]
            if px.get("username") and px.get("password") and "://" in srv:
                from urllib.parse import quote
                scheme, rest = srv.split("://", 1)
                srv = f"{scheme}://{quote(px['username'], safe='')}:{quote(px['password'], safe='')}@{rest}"
            proxies = {"http": srv, "https": srv}
    except Exception:
        proxies = None

    fp = load_fingerprint(clean_id)
    ua = fp.get("user_agent") or (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    headers = {
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
    }

    user_name = ""
    avatar_url = ""
    try:
        resp = requests.get(
            "https://www.facebook.com/me",
            cookies=cookies_dict,
            headers=headers,
            proxies=proxies,
            allow_redirects=True,
            timeout=9,
        )
        if resp.status_code != 200 or "login" in str(resp.url).lower():
            return {}

        m_name = re.search(r'"NAME":"([^"]+)"', resp.text) or re.search(
            r'"actor":\{"__typename":"User"[^}]*"name":"([^"]+)"', resp.text
        )
        if m_name:
            try:
                cand = json.loads('"' + m_name.group(1) + '"').strip()
                if cand and cand.lower() != "facebook":
                    user_name = cand
            except Exception:
                pass

        m_pic = (
            re.search(r'"profilePicLarge":\{"uri":"([^"]+)"', resp.text)
            or re.search(r'"profilePhoto":\{[^}]*"uri":"([^"]+)"', resp.text)
            or re.search(r'"profile_pic":\{"uri":"([^"]+)"', resp.text)
        )
        pic_remote = ""
        if m_pic:
            try:
                pic_remote = json.loads('"' + m_pic.group(1) + '"').strip()
            except Exception:
                pic_remote = ""

        if pic_remote.startswith("http"):
            try:
                img_resp = requests.get(pic_remote, proxies=proxies, timeout=9)
                ctype = (img_resp.headers.get("Content-Type") or "").lower()
                if img_resp.status_code == 200 and ctype.startswith("image/") and len(img_resp.content) > 500:
                    avatar_dir = os.path.join(BASE_DIR, "static", "avatars")
                    os.makedirs(avatar_dir, exist_ok=True)
                    avatar_file = os.path.join(avatar_dir, f"{clean_id}.jpg")
                    tmp_file = avatar_file + f".tmp.{os.getpid()}"
                    with open(tmp_file, "wb") as f:
                        f.write(img_resp.content)
                    os.replace(tmp_file, avatar_file)
                    avatar_url = f"/static/avatars/{clean_id}.jpg?v={int(time.time())}"
            except Exception:
                pass
    except Exception:
        return {}

    if user_name or avatar_url:
        def _upd(accs: List[dict]):
            for a in accs:
                if a.get("id") == clean_id:
                    if user_name:
                        a["user_name"] = user_name
                    if avatar_url:
                        a["avatar_url"] = avatar_url
            return accs
        modify_accounts_config(_upd)

    return {"user_name": user_name, "avatar_url": avatar_url}


def update_account_credentials(
    account_id: str,
    fb_account: Optional[str] = None,
    fb_password: Optional[str] = None,
    two_factor_secret: Optional[str] = None,
    auto_login_enabled: Optional[bool] = None,
    c_user: Optional[str] = None,
    status: Optional[str] = None,
    proxy: Optional[str] = None,
) -> bool:
    """Cập nhật thông tin tài khoản/mật khẩu/2FA/Proxy/UID trong một atomic transaction"""
    def _updater(accounts: List[dict]):
        target = None
        for a in accounts:
            if a.get("id") == account_id:
                target = a
                break

        if not target:
            return False

        if fb_account is not None:
            target["fb_account"] = fb_account.strip()
        if fb_password is not None and fb_password != "":
            target["fb_password"] = fb_password.strip()
        if two_factor_secret is not None:
            target["two_factor_secret"] = two_factor_secret.replace(" ", "").replace("-", "").strip().upper()
        if auto_login_enabled is not None:
            target["auto_login_enabled"] = bool(auto_login_enabled)
        if proxy is not None and "***" not in proxy:
            cleaned_proxy = proxy.strip()
            target["proxy"] = normalize_proxy_url(cleaned_proxy) if cleaned_proxy else ""
        if c_user is not None:
            target["c_user"] = str(c_user).strip()
            # Khi người dùng sửa UID: KHÔNG tự động chuyển sang READY
            # Bắt buộc chuyển sang unverified để re-probe browser context thực tế
            target["status"] = "unverified"
            target["status_label"] = f"Đã cập nhật UID ({target['c_user']}) - Chờ xác minh phiên thực tế"
            target["is_logged_in"] = False
        if status is not None:
            target["status"] = status
        return accounts

    return modify_accounts_config(_updater)


def load_accounts_config() -> List[dict]:
    """Tải danh sách tài khoản từ accounts_config.json với shared lock an toàn"""
    if os.path.exists(ACCOUNTS_CONFIG_FILE):
        try:
            with AccountsConfigLock(exclusive=False, timeout=3.0):
                with open(ACCOUNTS_CONFIG_FILE, "r", encoding="utf-8") as f:
                    accounts = json.load(f)
                acc_ids = {a.get("id") for a in accounts}
                for def_acc in DEFAULT_ACCOUNTS:
                    if def_acc["id"] not in acc_ids:
                        accounts.append(def_acc)
                return accounts
        except Exception:
            # Fallback đọc trực tiếp an toàn nếu có lỗi lock
            try:
                with open(ACCOUNTS_CONFIG_FILE, "r", encoding="utf-8") as f:
                    accounts = json.load(f)
                return accounts
            except Exception:
                pass

    save_accounts_config(DEFAULT_ACCOUNTS)
    return list(DEFAULT_ACCOUNTS)


def save_accounts_config(accounts: List[dict]) -> bool:
    """
    Lưu danh sách tài khoản vào accounts_config.json an toàn (Atomic write + Inter-process file locking).
    1. Serialize JSON trước khi ghi.
    2. Tạo file tạm trong cùng thư mục với accounts_config.json.
    3. Ghi dữ liệu vào file tạm.
    4. Flush và fsync để đảm bảo ghi vật lý xuống đĩa.
    5. Dùng os.replace() để thay thế file chính nguyên tử.
    6. Đảm bảo quyền truy cập file chặt chẽ (0o600: chỉ owner đọc/ghi vì chứa credentials).
    7. Cleanup file tạm nếu xảy ra lỗi.
    8. Không bao giờ để file chính bị truncate khi ghi thất bại.
    """
    if not isinstance(accounts, list):
        print("❌ Lỗi save_accounts_config: Dữ liệu accounts phải là một danh sách (list).")
        return False

    # 1. Serialize trước để đảm bảo không lỗi format trước khi chạm vào filesystem
    try:
        data_str = json.dumps(accounts, ensure_ascii=False, indent=2)
    except Exception as ser_err:
        print(f"❌ Lỗi serialize accounts_config.json: {ser_err}")
        return False

    temp_path = None
    try:
        with AccountsConfigLock(exclusive=True, timeout=5.0):
            # 2. Tạo file tạm trong cùng thư mục
            dir_name = os.path.dirname(ACCOUNTS_CONFIG_FILE) or "."
            # Kiểm tra quyền thư mục cha (Read-only check): cảnh báo nếu thư mục world-writable
            try:
                d_stat = os.stat(dir_name)
                if d_stat.st_mode & 0o002:
                    logger.warning(
                        f"⚠️ [SECURITY WARNING] Thư mục chứa cấu hình '{dir_name}' đang có quyền ghi công khai (world-writable). "
                        "Đề nghị quản trị viên thu hồi quyền ghi của others (chmod o-w)."
                    )
            except OSError as d_err:
                logger.warning(f"⚠️ Không thể kiểm tra quyền thư mục '{dir_name}': {d_err}")

            fd, temp_path = tempfile.mkstemp(
                prefix="accounts_config_",
                suffix=".tmp",
                dir=dir_name
            )
            # 3. Ghi dữ liệu vào file tạm
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data_str)
                f.flush()
                # 4. Flush và fsync
                os.fsync(f.fileno())

            # 6. Đảm bảo quyền truy cập file tạm là 0o600
            try:
                os.chmod(temp_path, 0o600)
            except Exception:
                pass

            # 5. os.replace nguyên tử
            os.replace(temp_path, ACCOUNTS_CONFIG_FILE)
            temp_path = None

            # Đảm bảo file đích sau replace luôn có quyền 0o600
            try:
                os.chmod(ACCOUNTS_CONFIG_FILE, 0o600)
            except Exception:
                pass

            return True

    except Exception as e:
        print(f"❌ Lỗi khi lưu accounts_config.json: {e}")
        return False
    finally:
        # 7. Cleanup file tạm nếu có lỗi trước khi replace
        if temp_path and os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except Exception:
                pass


def get_account_profile_path(account_id: str) -> str:
    """Lấy đường dẫn thư mục profile Chrome riêng biệt cho nick cụ thể"""
    clean_id = (account_id or "nick1").lower().strip()
    accounts = load_accounts_config()
    for a in accounts:
        if (a.get("id") or "").lower().strip() == clean_id:
            raw_dir = a.get("profile_dir")
            if not raw_dir:
                raw_dir = ".chrome_user_data" if clean_id == "nick1" else f".chrome_{clean_id}"
            if os.path.isabs(raw_dir):
                return raw_dir
            return os.path.join(BASE_DIR, raw_dir)
    raw_dir = ".chrome_user_data" if clean_id == "nick1" else f".chrome_{clean_id}"
    return os.path.join(BASE_DIR, raw_dir)


def validate_account_profiles() -> Tuple[bool, List[str]]:
    """Kiểm tra không để hai tài khoản sử dụng chung một profile directory."""
    accounts = load_accounts_config()
    seen: Dict[str, str] = {}
    conflicts: List[str] = []
    for a in accounts:
        acc_id = (a.get("id") or "").lower().strip()
        p_path = os.path.normpath(get_account_profile_path(acc_id))
        if p_path in seen:
            conflicts.append(f"Xung đột profile: '{acc_id}' và '{seen[p_path]}' đang dùng chung thư mục '{p_path}'")
        else:
            seen[p_path] = acc_id
    return len(conflicts) == 0, conflicts


def add_new_account(
    name: str = "",
    fb_account: str = "",
    fb_password: str = "",
    two_factor_secret: str = ""
) -> dict:
    """Tạo thêm nick mới vào accounts_config.json với profile Chrome riêng biệt (Atomic Transaction)"""
    created_acc = {}

    def _updater(accounts: List[dict]):
        nonlocal created_acc
        existing_ids = {a.get("id") for a in accounts}

        # Tìm ID tiếp theo: nick4, nick5, ...
        idx = len(accounts) + 1
        new_id = f"nick{idx}"
        while new_id in existing_ids:
            idx += 1
            new_id = f"nick{idx}"

        display_name = name.strip() if name and name.strip() else f"Nick {idx} (Vệ tinh {idx - 1})"
        profile_dir = f".chrome_{new_id}"

        # Tạo thư mục profile nếu chưa có
        p_path = os.path.join(BASE_DIR, profile_dir)
        os.makedirs(p_path, exist_ok=True)

        new_acc = {
            "id": new_id,
            "name": display_name,
            "profile_dir": profile_dir,
            "fb_account": fb_account.strip(),
            "fb_password": fb_password.strip(),
            "two_factor_secret": two_factor_secret.replace(" ", "").replace("-", "").strip().upper(),
            "auto_login_enabled": True,
            "status": "not_logged_in",
            "status_label": "Chưa đăng nhập",
            "user_name": "",
            "c_user": ""
        }
        accounts.append(new_acc)
        created_acc = new_acc
        return accounts

    ok = modify_accounts_config(_updater)
    if not ok:
        logger.error("❌ Không thể tạo tài khoản mới qua modify_accounts_config.")
        return {}
    return created_acc


def delete_custom_account(account_id: str) -> bool:
    """Xóa tài khoản nick an toàn qua atomic transaction (bảo vệ nick1 không cho xóa)"""
    if account_id == "nick1":
        return False

    deleted = False

    def _updater(accounts: List[dict]):
        nonlocal deleted
        initial_len = len(accounts)
        new_accs = [a for a in accounts if a.get("id") != account_id]
        if len(new_accs) < initial_len:
            deleted = True
            return new_accs
        return False

    modify_accounts_config(_updater)
    return deleted


_IN_PROCESS_PROFILE_LOCKS: Dict[str, asyncio.Lock] = {}
_IN_PROCESS_PROFILE_LOCKS_GUARD = threading.Lock()


def get_profile_async_lock(profile_dir: str) -> asyncio.Lock:
    """Lấy asyncio.Lock độc quyền cho một thư mục profile trong tiến trình."""
    norm = os.path.abspath(profile_dir)
    with _IN_PROCESS_PROFILE_LOCKS_GUARD:
        if norm not in _IN_PROCESS_PROFILE_LOCKS:
            _IN_PROCESS_PROFILE_LOCKS[norm] = asyncio.Lock()
        return _IN_PROCESS_PROFILE_LOCKS[norm]


def is_profile_locked(profile_dir: str) -> Tuple[bool, Optional[int], str]:
    """
    Kiểm tra xem thư mục profile Chrome có đang bị một tiến trình khác chiếm giữ hay không.
    Trả về (is_locked, pid, reason).
    """
    if not os.path.exists(profile_dir):
        return False, None, "Thư mục profile không tồn tại"

    lock_path = os.path.join(profile_dir, "SingletonLock")
    if not (os.path.islink(lock_path) or os.path.exists(lock_path)):
        return False, None, "Không có file SingletonLock"

    if os.path.islink(lock_path):
        try:
            target = os.readlink(lock_path)
            m = re.search(r'-(\d+)$', target)
            if m:
                pid = int(m.group(1))
                try:
                    os.kill(pid, 0)
                    return True, pid, f"Tiến trình Chrome PID {pid} đang hoạt động và chiếm giữ profile"
                except OSError as err:
                    if err.errno == errno.ESRCH:  # No such process
                        return False, pid, f"Tiến trình cũ PID {pid} đã kết thúc (stale lock)"
                    elif err.errno == errno.EPERM:  # Operation not permitted
                        # Trên macOS hoặc môi trường sandbox, EPERM thường xảy ra khi PID đã kết thúc hoặc thuộc system daemon khác
                        return False, pid, f"Tiến trình cũ PID {pid} không hợp lệ (stale lock)"
        except Exception as e:
            return False, None, f"Lỗi đọc symlink SingletonLock: {e}"

    return False, None, "SingletonLock tồn tại nhưng không xác định được PID"


def clean_singleton_lock_for_dir(profile_dir: str) -> Tuple[bool, Optional[int], str]:
    """
    Dọn dẹp lock an toàn:
    - NẾU tiến trình Chrome đang chạy -> TUYỆT ĐỐI KHÔNG XÓA LOCK, trả về (False, pid, reason).
    - NẾU tiến trình cũ đã chết (stale lock) -> Dọn dẹp an toàn các file lock mồ côi.
    """
    is_locked, pid, reason = is_profile_locked(profile_dir)
    if is_locked:
        return False, pid, f"KHÔNG THỂ DỌN LOCK: {reason}. Không được phép xoá khi tiến trình đang chạy."

    # Tiến trình đã chết -> an toàn dọn dẹp stale lock
    cleaned = []
    for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
        fpath = os.path.join(profile_dir, fname)
        if os.path.islink(fpath) or os.path.exists(fpath):
            try:
                os.unlink(fpath)
                cleaned.append(fname)
            except Exception:
                pass

    # Xóa các file journal 0 byte
    for root, dirs, files in os.walk(profile_dir):
        for f in files:
            if f.endswith("-journal") or f.endswith(".db-journal"):
                fpath = os.path.join(root, f)
                try:
                    if os.path.getsize(fpath) == 0:
                        os.remove(fpath)
                except Exception:
                    pass

    # Đặt exit_type = Normal và cấu hình giữ cookies vĩnh viễn trong Preferences
    pref_file = os.path.join(profile_dir, "Default", "Preferences")
    os.makedirs(os.path.join(profile_dir, "Default"), exist_ok=True)
    try:
        data = {}
        if os.path.exists(pref_file):
            try:
                with open(pref_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}

        if "profile" not in data:
            data["profile"] = {}
        data["profile"]["exit_type"] = "Normal"
        data["profile"]["exited_cleanly"] = True

        if "session" not in data:
            data["session"] = {}
        data["session"]["restore_on_startup"] = 1

        with open(pref_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    return True, pid, f"Đã dọn dẹp an toàn {len(cleaned)} stale lock (PID cũ: {pid})"


def check_account_facebook_status_sync(account_id: str) -> dict:
    """
    Kiểm tra trạng thái đăng nhập Facebook của một tài khoản an toàn 100% không xâm lấn (phiên bản đồng bộ):
    1. Đọc SQLite Cookies qua bản sao tạm (tránh lock và không xóa cookie của Chrome).
    2. Đọc SQLite History để phát hiện phiên duyệt Facebook thực tế (2FA, checkpoint, login).
    3. Quét UID (c_user / userID) trong bộ nhớ phiên.
    """
    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)

    # 0. Kiểm tra nếu tài khoản đang bị Circuit Breaker đánh dấu NEEDS_CHECK hoặc PENDING_ENROLLMENT
    existing_acc = next((a for a in load_accounts_config() if a.get("id") == account_id), None)
    expected_uid = str(existing_acc.get("c_user", "") or "").strip() if existing_acc else ""
    existing_status = existing_acc.get("status", "not_logged_in") if existing_acc else "not_logged_in"

    if existing_acc and existing_status in ("needs_check", "NEEDS_CHECK"):
        return {
            "id": account_id,
            "is_logged_in": False,
            "status": "needs_check",
            "status_label": existing_acc.get("status_label") or "⚠️ Cần kiểm tra: Phiên bị nghi ngờ hoặc không khớp danh tính",
            "c_user": expected_uid or None,
            "profile_dir": profile_dir
        }

    if existing_acc and existing_status in ("pending_enrollment", "PENDING_ENROLLMENT"):
        return {
            "id": account_id,
            "is_logged_in": False,
            "status": "pending_enrollment",
            "status_label": existing_acc.get("status_label") or "Chờ xác nhận danh tính lần đầu",
            "c_user": expected_uid or None,
            "profile_dir": profile_dir
        }

    result = {
        "id": account_id,
        "is_logged_in": False,
        "status": "not_logged_in",
        "status_label": "Chưa đăng nhập",
        "c_user": None,
        "profile_dir": profile_dir
    }

    has_c_user = False
    has_xs = False
    session_expired = False

    # 1. Kiểm tra SQLite Cookies (tiêu chuẩn xác thực bắt buộc của Facebook: phải có c_user)
    # Dùng profile_session để đọc hạn sửa thật của cookie (expires_utc) chứ không chỉ tồn tại.
    cookie_rows = read_cookie_rows(profile_dir)
    has_c_user = "c_user" in cookie_rows
    has_xs = "xs" in cookie_rows
    has_checkpoint = "checkpoint" in cookie_rows

    # Cookie đã hết hạn trong DB (Chrome vẫn giữ dòng nhưng giá trực đã chết)
    for nm in ("c_user", "xs"):
        if nm in cookie_rows and cookie_rows[nm].get("expired"):
            if nm == "c_user":
                has_c_user = False
            else:
                has_xs = False

    # Kiểm tra xem có đang ở bước xác thực 2FA hay không
    is_2fa_waiting = False
    hpath = os.path.join(profile_dir, "Default", "History")
    if os.path.exists(hpath):
        try:
            temp_hdb = f"/tmp/check_history_{account_id}.sqlite"
            shutil.copy2(hpath, temp_hdb)
            conn = sqlite3.connect(temp_hdb)
            cur = conn.cursor()
            cur.execute("SELECT url FROM urls ORDER BY last_visit_time DESC LIMIT 3")
            recent_urls = [r[0] for r in cur.fetchall()]
            conn.close()
            try:
                os.remove(temp_hdb)
            except Exception:
                pass
            for u in recent_urls:
                if "two_step_verification" in u or "checkpoint" in u:
                    is_2fa_waiting = True
                    break
        except Exception:
            pass

    # 2. Nếu chưa tìm thấy trong SQLite profile, kiểm tra trong cache phiên bền vững & file backup cookie JSON
    if not has_c_user:
        try:
            from session_manager import load_session
            cached = load_session(account_id)
            if cached:
                c_val = next((c.get("value") for c in cached.get("cookies", []) if c.get("name") == "c_user"), None)
                x_val = next((c.get("value") for c in cached.get("cookies", []) if c.get("name") == "xs"), None)
                # Cần đủ CẢ c_user và xs mới coi là phiên dùng được
                if c_val and x_val:
                    has_c_user = True
                    has_xs = True
                    result["c_user"] = str(c_val).strip()
        except Exception:
            pass

    ck_json_file = os.path.join(BASE_DIR, f"{account_id}_cookies.json")
    if not has_c_user and os.path.exists(ck_json_file):
        try:
            with open(ck_json_file, "r", encoding="utf-8") as f:
                saved_cks = json.load(f)
            c_val = next((c.get("value") for c in saved_cks if c.get("name") == "c_user"), None)
            x_val = next((c.get("value") for c in saved_cks if c.get("name") == "xs"), None)
            if c_val and x_val:
                # Kiểm tra hạn: cookie JSON đã hết hạn = phiên chết
                expired_any = False
                for c in saved_cks:
                    if c.get("name") not in ("c_user", "xs"):
                        continue
                    exp = c.get("expires", -1)
                    try:
                        if exp and float(exp) > 0 and float(exp) < time.time():
                            expired_any = True
                    except Exception:
                        pass
                if expired_any:
                    session_expired = True
                    result["status"] = "session_expired"
                    result["status_label"] = "⚠️ Phiên đã hết hạn (cần đăng nhập lại)"
                else:
                    has_c_user = True
                    has_xs = True
                    result["c_user"] = str(c_val).strip()
        except Exception:
            pass

    # Chỉ công nhận ĐÃ ĐĂNG NHẬP khi có BẰNG CHỨNG phiên thật (c_user + xs),
    # và PHẢI phân biệt rõ: "Phát hiện session không đồng nghĩa với xác nhận danh tính tài khoản".
    if has_c_user and has_xs:
        # Tìm UID thực tế phát hiện được trong phiên
        detected_uid = str(result.get("c_user") or "").strip()
        if not detected_uid and "c_user" in cookie_rows:
            c_val = cookie_rows["c_user"].get("value")
            if c_val:
                detected_uid = str(c_val).strip()

        if not detected_uid:
            try:
                from session_manager import load_session
                cached = load_session(account_id)
                if cached and cached.get("c_user"):
                    detected_uid = str(cached.get("c_user")).strip()
            except Exception:
                pass

        # Kiểm tra tính khớp UID và trạng thái enrollment
        if not expected_uid:
            # Tài khoản CHƯA có expected UID -> Chưa qua xác nhận Two-Phase Enrollment
            # Tuyệt đối không tự cấp ready, không tự ghi c_user vào cấu hình
            result["is_logged_in"] = False
            result["status"] = "pending_enrollment"
            result["status_label"] = "Phát hiện phiên Facebook - Chờ xác nhận danh tính lần đầu"
            result["c_user"] = None
        elif detected_uid and detected_uid != expected_uid:
            # Session UID Mismatch: UID trong phiên khác với UID đã xác nhận
            result["is_logged_in"] = False
            result["status"] = "needs_check"
            result["status_label"] = f"Cần kiểm tra: UID không khớp cấu hình ({detected_uid} != {expected_uid})"
            result["c_user"] = expected_uid
        else:
            # UID khớp hoàn toàn và session hợp lệ
            result["is_logged_in"] = True
            result["status"] = "ready"
            result["status_label"] = f"Đã đăng nhập (UID: {expected_uid})"
            result["c_user"] = expected_uid
    else:
        # KHÔNG còn coi "có cấu hình auto-login" là "đã đăng nhập".
        result["is_logged_in"] = False
        result["c_user"] = expected_uid or None
        if is_2fa_waiting:
            result["status"] = "waiting_2fa"
            result["status_label"] = "Chờ nhập mã 2FA"
        elif has_checkpoint:
            result["status"] = "needs_check"
            result["status_label"] = "⚠️ Bị Facebook yêu cầu xác minh (checkpoint)"
        elif session_expired:
            result["status"] = "session_expired"
            result["status_label"] = "⚠️ Phiên đã hết hạn (cần đăng nhập lại)"
        else:
            creds = get_account_credentials(account_id)
            if creds.get("auto_login_enabled") and creds.get("two_factor_secret") and creds.get("fb_password"):
                result["status"] = "auto_login_ready"
                result["status_label"] = "Chưa đăng nhập (sẽ tự đăng nhập khi chạy)"
            else:
                result["status"] = "not_logged_in"
                result["status_label"] = "Chưa đăng nhập"

    # check_account_facebook_status_sync là hàm kiểm tra trạng thái READ-ONLY,
    # không tự ý ghi/đột biến file cấu hình accounts_config.json.
    return result


async def check_account_facebook_status(account_id: str) -> dict:
    """
    Kiểm tra trạng thái đăng nhập Facebook của một tài khoản (hỗ trợ async).
    """
    result = check_account_facebook_status_sync(account_id)

    # Cập nhật vào config cache an toàn qua atomic transaction
    def _update_bg_status(accounts):
        for a in accounts:
            if a.get("id") == account_id:
                curr_st = a.get("status")
                # 1. Tuyệt đối không ghi đè nếu tài khoản đang bị needs_check hoặc pending_enrollment
                if curr_st in ("needs_check", "NEEDS_CHECK", "pending_enrollment", "PENDING_ENROLLMENT"):
                    return False

                # 2. Nếu kết quả là needs_check (phát hiện UID mismatch), chuyển sang needs_check
                if result.get("status") == "needs_check":
                    a["status"] = "needs_check"
                    a["status_label"] = result.get("status_label", "Cần kiểm tra")
                    a["is_logged_in"] = False
                    return accounts

                # 3. Nếu kết quả là pending_enrollment, cập nhật trạng thái nhưng TUYỆT ĐỐI không ghi c_user
                if result.get("status") == "pending_enrollment":
                    a["status"] = "pending_enrollment"
                    a["status_label"] = result.get("status_label", "Chờ xác nhận danh tính lần đầu")
                    a["is_logged_in"] = False
                    return accounts

                # 4. Chỉ cấp "ready" nếu tài khoản đã có expected_uid và UID khớp hoàn toàn
                expected_uid = str(a.get("c_user", "") or "").strip()
                if result.get("status") == "ready":
                    if not expected_uid or expected_uid != result.get("c_user"):
                        a["status"] = "pending_enrollment" if not expected_uid else "needs_check"
                        a["is_logged_in"] = False
                        return accounts
                    a["status"] = "ready"
                    a["status_label"] = result.get("status_label", f"Đã đăng nhập (UID: {expected_uid})")
                    a["is_logged_in"] = True
                    return accounts

                # 5. Các trạng thái mất phiên (not_logged_in, session_expired, waiting_2fa)
                if curr_st == "ready":
                    a["status"] = result.get("status", "not_logged_in")
                    a["status_label"] = result.get("status_label", "Chưa đăng nhập")
                    a["is_logged_in"] = False
                    return accounts
                break
        return accounts

    modify_accounts_config(_update_bg_status)
    return result


async def swap_accounts(id1: str = "nick1", id2: str = "nick2") -> list:
    """
    Hoán đổi dữ liệu hồ sơ trình duyệt giữa 2 tài khoản (ví dụ Nick 1 ⇄ Nick 2):
    Giúp sửa ngay việc đăng nhập nhầm nick mà không cần phải đăng nhập lại từ đầu.
    """
    p1 = get_account_profile_path(id1)
    p2 = get_account_profile_path(id2)

    clean_singleton_lock_for_dir(p1)
    clean_singleton_lock_for_dir(p2)

    tmp = os.path.join(BASE_DIR, f".chrome_swap_tmp_{int(time.time())}")
    if os.path.exists(p1) and os.path.exists(p2):
        os.rename(p1, tmp)
        os.rename(p2, p1)
        os.rename(tmp, p2)
        print(f"✅ Đã hoán đổi thư mục hồ sơ giữa {id1} và {id2}")

    # Cập nhật lại trạng thái đăng nhập cho cả 2 nick
    await check_account_facebook_status(id1)
    await check_account_facebook_status(id2)

    return load_accounts_config()


def get_chrome_app() -> str:
    candidates = [
        "/Applications/Google Chrome.app",
        os.path.expanduser("~/Applications/Google Chrome.app"),
        "/Applications/Chromium.app",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return "/Applications/Google Chrome.app"


def get_chrome_binary() -> str:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def launch_native_chrome_for_account(account_id: str, target_url: str = "https://www.facebook.com/login") -> bool:
    """
    Mở Google Chrome thật nguyên bản cho tài khoản cụ thể trên macOS:
    Ưu tiên 1: /usr/bin/open native macOS (KHÔNG dùng Playwright / KHÔNG có cờ --no-sandbox),
               vẫn gắn sẵn Extension Tyrabisa và tách riêng từng thư mục Profile.
               Giúp tránh bị Facebook cảnh báo "đăng nhập bất thường" và không khóa phiên.
    Ưu tiên 2: Fallback qua launch_chrome_login.py nếu /usr/bin/open thất bại.
    """
    if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
        return False
    profile_dir = get_account_profile_path(account_id)
    os.makedirs(profile_dir, exist_ok=True)
    clean_singleton_lock_for_dir(profile_dir)

    # Ưu tiên 1: /usr/bin/open native macOS (Chrome sạch 100%, không dính dấu vết Playwright;
    # không truyền --disable-extensions-except/--load-extension vì Chrome 137+ bỏ qua --load-extension
    # nhưng --disable-extensions-except lại chặn luôn nạp extension thủ công trong chrome://extensions)
    app_path = get_chrome_app()
    try:
        cmd = [
            "/usr/bin/open", "-n", "-a", app_path,
            "--args",
            f"--user-data-dir={profile_dir}",
            "--profile-directory=Default",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=ProfilePicker",
            target_url
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode == 0:
            print(f"✅ Đã mở Google Chrome sạch qua /usr/bin/open cho {account_id}")
            try:
                subprocess.run(["osascript", "-e", 'tell application "Google Chrome" to activate'], capture_output=True, timeout=2)
            except Exception:
                pass
            return True
        print(f"⚠️ /usr/bin/open trả về {res.returncode}: {res.stderr}")
    except Exception as e:
        print(f"⚠️ Lỗi /usr/bin/open: {e}")

    # Ưu tiên 2: Fallback qua launch_chrome_login.py
    script_path = os.path.join(BASE_DIR, "launch_chrome_login.py")
    python_bin = sys.executable
    try:
        proc = subprocess.Popen([python_bin, script_path, account_id, target_url])
        print(f"✅ Đã khởi chạy launch_chrome_login.py cho {account_id} (PID: {proc.pid})")
        return True
    except Exception as e:
        print(f"⚠️ Lỗi khởi chạy launch_chrome_login.py: {e}")

    return False


def get_account_joined_groups_file(account_id: str = "nick1") -> str:
    """Lấy đường dẫn file json lưu các nhóm đã tham gia của nick chỉ định"""
    clean_id = (account_id or "nick1").lower().strip()
    return os.path.join(BASE_DIR, f"{clean_id}_joined_groups.json")


NICK1_JOINED_GROUPS_FILE = get_account_joined_groups_file("nick1")


def load_account_joined_groups(account_id: str = "nick1") -> dict:
    """Tải danh sách các nhóm Facebook mà một nick đã tham gia thực tế"""
    fpath = get_account_joined_groups_file(account_id)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "groups" in data:
                    return data
        except Exception:
            pass
    return {
        "updated_at": "",
        "account_id": account_id,
        "total_groups": 0,
        "groups": []
    }


def save_account_joined_groups(groups: List[dict], account_id: str = "nick1") -> dict:
    """Lưu và chuẩn hóa danh sách các nhóm mà một nick đã tham gia"""
    cleaned = []
    seen = set()
    for g in groups:
        raw_url = (g.get("url") or "").strip()
        if "facebook.com/groups/" in raw_url:
            m = re.match(r"(https?://(?:www\.)?facebook\.com/groups/[^/?#]+)", raw_url)
            if m:
                base_url = m.group(1).replace("http://", "https://").replace("www.", "")
                slug = base_url.split("/groups/")[-1].strip("/")
                if slug in ["feed", "joins", "discover", "create", "categories", "notifications", "search"]:
                    continue
                if base_url not in seen:
                    seen.add(base_url)
                    name = (g.get("name") or "").strip()
                    if not name:
                        name = f"Nhóm {slug}"
                    cleaned.append({
                        "name": name,
                        "url": base_url,
                        "group_id": slug
                    })

    data = {
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "account_id": account_id,
        "total_groups": len(cleaned),
        "groups": cleaned
    }
    fpath = get_account_joined_groups_file(account_id)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def add_account_joined_group(account_id: str, group_url: str, group_name: str = "") -> dict:
    """Bổ sung một nhóm vừa tham gia thành công vào danh sách nhóm của nick"""
    curr = load_account_joined_groups(account_id)
    groups = curr.get("groups", [])
    raw_u = group_url.strip()
    m = re.match(r"(https?://(?:www\.)?facebook\.com/groups/[^/?#]+)", raw_u)
    if m:
        base_u = m.group(1).replace("http://", "https://").replace("www.", "")
        if not any(g.get("url", "").rstrip("/") == base_u.rstrip("/") for g in groups):
            slug = base_u.split("/groups/")[-1].strip("/")
            groups.append({
                "name": group_name or f"Nhóm {slug}",
                "url": base_u,
                "group_id": slug
            })
            return save_account_joined_groups(groups, account_id=account_id)
    return curr


def load_nick1_joined_groups() -> dict:
    """Tương thích ngược: Tải danh sách nhóm của Nick 1"""
    return load_account_joined_groups("nick1")


def save_nick1_joined_groups(groups: List[dict], account_id: str = "nick1") -> dict:
    """Tương thích ngược: Lưu danh sách nhóm cho Nick 1 hoặc account_id truyền vào"""
    return save_account_joined_groups(groups, account_id=account_id)


def check_duplicate_accounts() -> dict:
    """
    Kiểm tra 3 nick có đang chạy trùng tài khoản Facebook hay không:
    1. UID khai báo trong accounts_config.json (c_user)
    2. Cache phiên Session Keeper (session_cache/<nick>_session.json)
    3. Thông tin tài khoản đăng nhập (fb_account / sdt / email)
    4. 2FA Secret Key (two_factor_secret)

    Nếu phát hiện trùng lặp -> trả has_duplicates=True để cảnh báo rõ ràng cho quản trị viên,
    KHÔNG tự ý sửa đổi dữ liệu credentials của người dùng.
    """
    accounts = load_accounts_config()
    uid_map = {}      # uid -> list[(acc_id, source)]
    login_map = {}    # fb_account -> list[acc_id]
    secret_map = {}   # 2fa_secret -> list[acc_id]

    def _add_uid(uid, acc_id, source):
        uid = str(uid or "").strip()
        if not uid:
            return
        uid_map.setdefault(uid, []).append((acc_id, source))

    for a in accounts:
        acc_id = a.get("id", "")
        if not acc_id:
            continue
        _add_uid(a.get("c_user", ""), acc_id, "config")

        fb_acc = (a.get("fb_account") or a.get("fb_login") or "").strip().lower()
        if fb_acc:
            login_map.setdefault(fb_acc, []).append(acc_id)

        sec = (a.get("two_factor_secret") or "").strip().upper()
        if sec:
            secret_map.setdefault(sec, []).append(acc_id)

    # Cache phiên Session Keeper
    try:
        import json as _json
        cache_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "session_cache")
        for a in accounts:
            acc_id = a.get("id", "")
            if not acc_id:
                continue
            fpath = os.path.join(cache_dir, f"{acc_id.lower()}_session.json")
            if not os.path.exists(fpath):
                continue
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = _json.load(f)
                uid = data.get("c_user", "") if isinstance(data, dict) else ""
                _add_uid(uid, acc_id, "session_cache")
            except Exception:
                pass
    except Exception:
        pass

    duplicates = []

    # 1. Trùng UID
    for uid, entries in uid_map.items():
        acc_ids = sorted({e[0] for e in entries})
        if len(acc_ids) > 1:
            srcs = ", ".join(sorted({e[1] for e in entries}))
            duplicates.append(f"UID {uid} đang dùng chung giữa: {', '.join(a.upper() for a in acc_ids)} (nguồn: {srcs})")

    # 2. Trùng tài khoản đăng nhập (SĐT/Email)
    for login_val, acc_ids in login_map.items():
        unique_accs = sorted(set(acc_ids))
        if len(unique_accs) > 1:
            masked = login_val[:3] + "***" + login_val[-3:] if len(login_val) > 6 else "***"
            duplicates.append(f"Tài khoản đăng nhập '{masked}' đang dùng chung giữa: {', '.join(a.upper() for a in unique_accs)}")

    # 3. Trùng 2FA Secret Key
    for sec_val, acc_ids in secret_map.items():
        unique_accs = sorted(set(acc_ids))
        if len(unique_accs) > 1:
            masked_sec = sec_val[:3] + "***" + sec_val[-2:]
            duplicates.append(f"2FA Secret Key '{masked_sec}' đang dùng chung giữa: {', '.join(a.upper() for a in unique_accs)}")

    if duplicates:
        return {
            "has_duplicates": True,
            "duplicates": duplicates,
            "message": "❌ Phát hiện trùng lặp thông tin định danh giữa các nick: " + "; ".join(duplicates),
        }

    return {
        "has_duplicates": False,
        "duplicates": [],
        "message": "✅ Các tài khoản hoạt động độc lập theo từng hồ sơ trình duyệt riêng biệt.",
    }


def audit_slot_groups_membership(slot_id: str) -> dict:
    """
    Kiểm tra độ phủ nhóm của từng Nick trong một khung giờ ma trận cụ thể:
    Đối chiếu nhóm mục tiêu từng Quận (được đồng bộ từ Tyrahome) với nhóm nick đã tham gia.
    """
    from matrix_manager import get_slot_by_id, load_matrix_config
    from district_helper import load_groups_cache, is_group_in_district

    slot = get_slot_by_id(slot_id)
    if not slot:
        cfg = load_matrix_config()
        slots = cfg.get("slots", [])
        if slots:
            slot = slots[0]
            slot_id = slot.get("id")

    if not slot:
        return {"status": "error", "message": f"Không tìm thấy cấu hình khung giờ '{slot_id}'"}

    all_groups = load_groups_cache()
    rotations = slot.get("rotations", [])
    accounts_audit = []
    all_ready = True
    total_missing = 0
    total_target = 0
    not_logged_in_count = 0

    acc_configs = load_accounts_config()
    acc_names = {a.get("id"): a.get("name", a.get("id", "").upper()) for a in acc_configs}

    for rot in rotations:
        nick_id = rot.get("nick_id", "nick1")
        dist = rot.get("district", "Quận 1")
        max_g = int(rot.get("max_groups", 10))

        # Kiểm tra phiên đăng nhập Facebook thực tế
        acc_status = check_account_facebook_status_sync(nick_id)
        is_logged_in = acc_status.get("is_logged_in", False)
        c_user = acc_status.get("c_user")
        if not is_logged_in:
            not_logged_in_count += 1

        # 1. Tìm các nhóm thuộc quận này được setup trên Tyrahome (xếp theo thành viên đông nhất)
        matched_target = [g for g in all_groups if is_group_in_district(g.get("name", ""), dist)]
        matched_target.sort(key=lambda x: x.get("members_count", 0), reverse=True)
        target_list = matched_target[:max_g]
        total_target += len(target_list)

        # 2. Đọc danh sách nhóm nick này đã tham gia
        joined_data = load_account_joined_groups(nick_id)
        joined_groups = joined_data.get("groups", [])
        
        # Tạo tập hợp URL / slug chuẩn để so khớp nhanh
        joined_keys = set()
        for jg in joined_groups:
            u = (jg.get("url") or "").rstrip("/").lower()
            slug = u.split("/groups/")[-1].strip("/")
            if u:
                joined_keys.add(u)
            if slug:
                joined_keys.add(slug)

        missing = []
        joined_target = []
        for tg in target_list:
            tg_url = (tg.get("url") or "").rstrip("/").lower()
            tg_slug = tg_url.split("/groups/")[-1].strip("/")
            
            is_joined = False
            if tg_url in joined_keys or (tg_slug and tg_slug in joined_keys):
                is_joined = True
            
            if is_joined:
                joined_target.append(tg)
            else:
                missing.append(tg)

        has_scanned = bool(joined_data.get("updated_at") or len(joined_groups) > 0)
        
        creds = get_account_credentials(nick_id)
        has_auto_login = bool(creds.get("fb_account") and creds.get("fb_password"))

        if not is_logged_in:
            if has_auto_login:
                status = "auto_login_ready"
                status_text = "Sẽ tự động đăng nhập khi bắt đầu"
                status_color = "#3b82f6"  # Blue
                # Auto-login will handle logging in when campaign starts
            else:
                status = "not_logged_in"
                status_text = "Chưa đăng nhập FB"
                status_color = "#ef4444"  # Red
                all_ready = False
            total_missing += len(missing)
        elif not has_scanned:
            status = "not_scanned"
            status_text = "Chưa quét nhóm FB"
            status_color = "#f59e0b"  # Amber
            all_ready = False
            total_missing += len(missing)
        elif len(missing) > 0:
            status = "missing"
            status_text = f"Thiếu {len(missing)} nhóm"
            status_color = "#ef4444"  # Red
            all_ready = False
            total_missing += len(missing)
        else:
            status = "ready"
            status_text = f"Đủ {len(joined_target)}/{len(target_list)} nhóm"
            status_color = "#10b981"  # Emerald

        accounts_audit.append({
            "nick_id": nick_id,
            "nick_name": acc_names.get(nick_id, nick_id.upper()),
            "district": dist,
            "is_logged_in": is_logged_in,
            "has_auto_login": has_auto_login,
            "c_user": c_user,
            "target_count": len(target_list),
            "joined_count": len(joined_target),
            "missing_count": len(missing),
            "has_scanned": has_scanned,
            "status": status,
            "status_text": status_text,
            "status_color": status_color,
            "target_groups": [
                {
                    "name": g.get("name", ""),
                    "url": g.get("url", ""),
                    "members_text": g.get("members_text", "")
                } for g in target_list
            ],
            "missing_groups": [
                {
                    "name": g.get("name", ""),
                    "url": g.get("url", ""),
                    "members_text": g.get("members_text", "")
                } for g in missing
            ]
        })

    dup_info = check_duplicate_accounts()
    if dup_info.get("has_duplicates"):
        all_ready = False

    return {
        "status": "ok",
        "slot_id": slot_id,
        "slot_label": slot.get("label", slot_id),
        "all_ready": all_ready,
        "total_target": total_target,
        "total_missing": total_missing,
        "not_logged_in_count": not_logged_in_count,
        "duplicates": dup_info,
        "accounts": accounts_audit
    }

