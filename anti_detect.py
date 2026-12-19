"""
Anti-Detect & Proxy cho bot Facebook.

Mục tiêu:
1. Né phát hiện automation của Meta (navigator.webdriver, cdp runtime, fingerprint lệch).
2. Hỗ trợ proxy (ưu tiên proxy dân cưng) để né Arkose MatchKey trên IP datacenter.

Nguyên tắc:
- Fingerprint PHẢI NHẤT QUÁN giữa các lần chạy (cùng 1 nick -> cùng 1 fingerprint),
  nếu đổi UA/ngôn ngữ mỗi lần thì Facebook coi là hành vi bất thường.
- Vì vậy: sinh fingerprint 1 lần, lưu vào session_cache/<nick>_fingerprint.json.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from typing import Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FINGERPRINT_DIR = os.path.join(BASE_DIR, "session_cache")

# User-Agent Chrome thật (không phải HeadlessChrome) - đồng bộ theo OS & phiên bản Chrome cài trên máy
CHROME_VERSIONS = ["131.0.0.0", "132.0.0.0", "133.0.0.0", "134.0.0.0"]
_CACHED_CHROME_MAJOR: Optional[str] = None


def _detect_chrome_major_version() -> str:
    """Đọc major version thực tế của Google Chrome/Chromium trên máy (ví dụ: '158')."""
    global _CACHED_CHROME_MAJOR
    if _CACHED_CHROME_MAJOR:
        return _CACHED_CHROME_MAJOR

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for bin_path in candidates:
        if os.path.exists(bin_path):
            try:
                out = subprocess.check_output([bin_path, "--version"], text=True, timeout=3)
                m = re.search(r"(\d+)\.\d+\.\d+\.\d+", out)
                if m:
                    _CACHED_CHROME_MAJOR = m.group(1)
                    return _CACHED_CHROME_MAJOR
            except Exception:
                pass
    _CACHED_CHROME_MAJOR = "134"
    return _CACHED_CHROME_MAJOR


def _runtime_os_profile() -> tuple[str, str, int]:
    """Trả về (ua_os_token, navigator_platform, device_scale_factor) khớp OS đang chạy."""
    if sys.platform.startswith("linux"):
        return ("X11; Linux x86_64", "Linux x86_64", 1)
    if sys.platform == "win32":
        return ("Windows NT 10.0; Win64; x64", "Win32", 1)
    return ("Macintosh; Intel Mac OS X 10_15_7", "MacIntel", 2)

# Ngôn ngữ theo khu vực nick
LOCALE_BY_NICK = {
    "nick1": ("vi-VN", "vi"),
    "nick2": ("vi-VN", "vi"),
    "nick3": ("vi-VN", "vi"),
}

# Timezone theo khu vực nick (khớp locale để tránh mâu thuẫn fingerprint)
TZ_BY_NICK = {
    "nick1": "Asia/Ho_Chi_Minh",
    "nick2": "Asia/Ho_Chi_Minh",
    "nick3": "Asia/Ho_Chi_Minh",
}

# Kích thước màn hình desktop phổ biến tại VN
SCREENS = [(1920, 1080), (1536, 864), (1600, 900), (1366, 768)]

# Extra headers an toàn cho browser thật (tuyệt đối không override Sec-Fetch-* vì sẽ làm hỏng tải subresource .js)
BASE_HEADERS = {
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _fp_file(account_id: str) -> str:
    clean = (account_id or "nick1").lower().strip()
    return os.path.join(FINGERPRINT_DIR, f"{clean}_fingerprint.json")


def load_fingerprint(account_id: str = "nick1") -> dict:
    """
    Lấy fingerprint ổn định của nick, tự đồng bộ theo OS & version Chrome thật của máy đang chạy
    (tránh lỗi đầu Mac/Chrome 134 nhưng ruột Linux/Chrome 158 trên VPS).
    """
    clean = (account_id or "nick1").lower().strip()
    path = _fp_file(clean)
    ua_os, expected_platform, expected_dsf = _runtime_os_profile()
    chrome_major = _detect_chrome_major_version()
    expected_ua_ver = f"{chrome_major}.0.0.0"

    existing_screen = None
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("user_agent"):
                existing_screen = data.get("viewport")
                same_platform = (data.get("platform") == expected_platform)
                same_ua_ver = (f"Chrome/{chrome_major}." in data.get("user_agent", ""))
                if same_platform and same_ua_ver:
                    return data
        except Exception:
            pass

    locale, lang = LOCALE_BY_NICK.get(clean, ("vi-VN", "vi"))
    if isinstance(existing_screen, dict) and existing_screen.get("width") and existing_screen.get("height"):
        w, h = int(existing_screen["width"]), int(existing_screen["height"])
    else:
        w, h = random.choice(SCREENS)
    fp = {
        "user_agent": (
            f"Mozilla/5.0 ({ua_os}) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{expected_ua_ver} Safari/537.36"
        ),
        "locale": locale,
        "language": lang,
        "timezone": TZ_BY_NICK.get(clean, "Asia/Ho_Chi_Minh"),
        "viewport": {"width": w, "height": h},
        "screen": {"width": w, "height": h},
        "device_scale_factor": expected_dsf,
        "is_mobile": False,
        "has_touch": False,
        "platform": expected_platform,
        "canvas_seed": random.randint(1, 97),
    }
    try:
        os.makedirs(FINGERPRINT_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fp, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return fp


def build_anti_detect_js(fp: Optional[dict] = None) -> str:
    """Sinh script anti-detect đồng bộ platform, WebGL, outer dimensions & canvas seed theo nick."""
    platform_val = (fp or {}).get("platform") or _runtime_os_profile()[1]
    if platform_val.startswith("Linux"):
        gl_vendor = "Intel"
        gl_renderer = "Mesa Intel(R) UHD Graphics"
    elif platform_val.startswith("Win"):
        gl_vendor = "Google Inc. (Intel)"
        gl_renderer = "ANGLE (Intel, Intel(R) UHD Graphics Direct3D11 vs_5_0 ps_5_0)"
    else:
        gl_vendor = "Intel Inc."
        gl_renderer = "Intel Iris OpenGL Engine"

    canvas_seed = str(int((fp or {}).get("canvas_seed") or 17))
    return (
        ANTI_DETECT_JS
        .replace("__PLATFORM__", platform_val)
        .replace("__GL_VENDOR__", gl_vendor)
        .replace("__GL_RENDERER__", gl_renderer)
        .replace("__CANVAS_SEED__", canvas_seed)
    )


# Script chống phát hiện automation, chạy TRƯỚC mọi script của trang.
ANTI_DETECT_JS = r"""
(() => {
  try {
    // Ẩn navigator.webdriver
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  } catch (e) {}

  try {
    const targetPlatform = '__PLATFORM__';
    if (targetPlatform && !targetPlatform.startsWith('__')) {
      Object.defineProperty(navigator, 'platform', { get: () => targetPlatform });
    }
  } catch (e) {}

  try {
    // Chrome runtime của Playwright -> trông như browser thật
    if (window.cdc && window.cdc_adoQevents) {
      delete window.cdc;
      delete window.cdc_adoQevents;
    }
  } catch (e) {}

  try {
    // Ẩn các dấu hiệu Playwright/automation khác
    const _origQuery = window.navigator.permissions && window.navigator.permissions.query;
    if (_origQuery) {
      window.navigator.permissions.query = (params) =>
        params && params.name === 'notifications'
          ? Promise.resolve({ state: Notification.permission })
          : _origQuery(params);
    }
  } catch (e) {}

  try {
    // WebGL vendor/renderer đồng bộ theo OS (tránh SwiftShader và tránh giả Mac trên Linux)
    const vendor = '__GL_VENDOR__'.startsWith('__') ? 'Intel Inc.' : '__GL_VENDOR__';
    const renderer = '__GL_RENDERER__'.startsWith('__') ? 'Intel Iris OpenGL Engine' : '__GL_RENDERER__';
    const getParam = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function (p) {
      if (p === 37445) return vendor;
      if (p === 37446) return renderer;
      return getParam.apply(this, [p]);
    };
  } catch (e) {}

  try {
    // Đảm bảo window.chrome tồn tại giống trình duyệt Chrome thật khi chạy headless
    if (!window.chrome) {
      Object.defineProperty(window, 'chrome', { value: {}, writable: true });
    }
    if (!window.chrome.runtime) {
      window.chrome.runtime = {};
    }
    if (!window.chrome.app) {
      window.chrome.app = { isInstalled: false };
    }
  } catch (e) {}

  try {
    // Khắc phục dấu hiệu headless (outerHeight === innerHeight và screenX === 0)
    if (window.outerHeight && window.innerHeight && window.outerHeight <= window.innerHeight) {
      Object.defineProperty(window, 'outerHeight', { get: () => window.innerHeight + 84 });
    }
    if (window.outerWidth && window.innerWidth && window.outerWidth <= window.innerWidth) {
      Object.defineProperty(window, 'outerWidth', { get: () => window.innerWidth + 16 });
    }
  } catch (e) {}

  try {
    // plugins thực tế hơn thay vì mảng rỗng ở headless
    if (!navigator.plugins || navigator.plugins.length === 0) {
      const fakePlugins = [
        { name: 'PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chrome PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
        { name: 'Chromium PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format' }
      ];
      Object.defineProperty(navigator, 'plugins', { get: () => fakePlugins });
    }
    Object.defineProperty(navigator, 'languages', { get: () => ['vi-VN', 'vi', 'en-US', 'en'] });
  } catch (e) {}

  try {
    // Nhiễu nhẹ cố định theo từng nick ở Canvas (nhất quán qua mọi phiên của cùng 1 nick)
    const seed = parseInt('__CANVAS_SEED__', 10);
    if (!isNaN(seed) && seed > 0 && CanvasRenderingContext2D && CanvasRenderingContext2D.prototype.getImageData) {
      const _origGetImageData = CanvasRenderingContext2D.prototype.getImageData;
      CanvasRenderingContext2D.prototype.getImageData = function (sx, sy, sw, sh) {
        const img = _origGetImageData.apply(this, arguments);
        if (img && img.data && img.data.length >= 4 && sw >= 16 && sh >= 16) {
          const idx = (seed * 13) % (img.data.length - (img.data.length % 4));
          img.data[idx] = img.data[idx] ^ 1;
        }
        return img;
      };
    }
  } catch (e) {}

  try {
    if (navigator.hardwareConcurrency === undefined) {
      Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
    }
    if (navigator.deviceMemory === undefined) {
      Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
    }
  } catch (e) {}
})();
"""


def get_context_options(account_id: str = "nick1") -> dict:
    """
    Tạo dict options cho playwright.chromium.launch_persistent_context,
    gồm: user_agent, viewport, locale, timezone, extra_http_headers.
    """
    fp = load_fingerprint(account_id)
    headers = dict(BASE_HEADERS)
    headers["Accept-Language"] = f"{fp.get('locale', 'vi-VN')},{fp.get('language', 'vi')};q=0.9,en-US;q=0.8,en;q=0.7"
    return {
        "user_agent": fp.get("user_agent", ""),
        "viewport": fp.get("viewport", {"width": 1920, "height": 1080}),
        "screen": fp.get("screen", {"width": 1920, "height": 1080}),
        "device_scale_factor": fp.get("device_scale_factor", 2),
        "is_mobile": fp.get("is_mobile", False),
        "has_touch": fp.get("has_touch", False),
        "locale": fp.get("locale", "vi-VN"),
        "timezone_id": fp.get("timezone", "Asia/Ho_Chi_Minh"),
        "extra_http_headers": headers,
        "color_scheme": "light",
        "reduced_motion": "no-preference",
        "forced_colors": "none",
    }


def get_proxy_options(account_id: str = "nick1") -> dict:
    """
    Lấy cấu hình proxy của nick (nếu có) để truyền vào launch_persistent_context.
    Proxy dân cưng là chìa khóa để auto-login từ VPS không bị Arkose chặn.
    """
    try:
        from multi_account_manager import get_account_proxy
        return get_account_proxy(account_id)
    except Exception:
        return {}


async def apply_anti_detect(ctx, account_id: str = "nick1") -> None:
    """
    Gắn script chống phát hiện automation vào context đồng bộ theo OS của profile.
    """
    try:
        fp = load_fingerprint(account_id)
        await ctx.add_init_script(build_anti_detect_js(fp))
    except Exception:
        pass


# Đường dẫn Chrome thật trên macOS (dùng để tránh fingerprint của Chromium Playwright)
CHROME_MAC_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]


def find_local_chrome() -> str:
    """Tìm Chrome thật trên máy (trả về "" nếu không có)."""
    for p in CHROME_MAC_PATHS:
        if os.path.exists(p):
            return p
    return ""


# Nút "Tiếp tục" / "Continue" xuất hiện khi Facebook đã nhận diện profile
# và đang hỏi "đăng nhập với hồ sơ này?" -> không cần mật khẩu.
CONTINUE_PROFILE_SELECTORS = [
    "button:has-text('Tiếp tục')",
    "div[role='button']:has-text('Tiếp tục')",
    "button:has-text('Continue')",
    "div[role='button']:has-text('Continue')",
]

# Dấu hiệu màn hình "đăng nhập với hồ sơ đã lưu" (không có form email/password)
SAVED_PROFILE_MARKERS = [
    "dùng trang cá nhân khác",
    "use another profile",
    "tiếp tục với",
    "continue as",
]


async def try_continue_saved_profile(page) -> bool:
    """
    Nếu Facebook hiển thị màn hình 'đăng nhập với hồ sơ đã lưu' (đã nhận diện user
    nhưng hỏi xác nhận), bấm 'Tiếp tục' để vào thẳng - KHÔNG cần mật khẩu/2FA.

    Trả về True nếu đã bấm thành công.
    """
    try:
        body = ""
        try:
            body = (await page.inner_text("body")).lower()
        except Exception:
            pass

        # Chỉ làm khi thực sự là màn hình hồ sơ đã lưu
        if not any(m in body for m in SAVED_PROFILE_MARKERS):
            return False

        for sel in CONTINUE_PROFILE_SELECTORS:
            try:
                loc = page.locator(sel).first
                if await loc.is_visible(timeout=2000):
                    await loc.click(force=True)
                    try:
                        await page.wait_for_timeout(3000)
                    except Exception:
                        pass
                    return True
            except Exception:
                continue
        return False
    except Exception:
        return False


def build_launch_kwargs(
    user_data_dir: str,
    account_id: str = "nick1",
    headless: bool = True,
    use_local_chrome: bool = True,
    extra_args: Optional[List[str]] = None,
) -> dict:
    """
    Tạo kwargs cho launch_persistent_context với đầy đủ anti-detect + proxy.

    - use_local_chrome=True: dùng Chrome thật trên macOS (fingerprint tốt hơn nhiều,
      và là điều kiện cần để đăng nhập từ IP nhà vượt qua Arkose).
    - Tự thêm proxy nếu nick có cấu hình proxy.
    """
    kwargs = {
        "user_data_dir": user_data_dir,
        "headless": headless,
        "ignore_default_args": ["--enable-automation"],
        "args": list(extra_args or []),
    }
    kwargs.update(get_context_options(account_id))

    proxy = get_proxy_options(account_id)
    if proxy:
        kwargs["proxy"] = proxy

    if use_local_chrome:
        chrome_path = find_local_chrome()
        if chrome_path:
            kwargs["executable_path"] = chrome_path
        else:
            kwargs["channel"] = "chrome"

    return kwargs
