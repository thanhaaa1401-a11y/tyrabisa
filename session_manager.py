"""
Session Keeper - Lớp quản lý phiên đăng nhập Facebook bền vững cho máy ảo (VPS/Linux)

Mục tiêu:
1. LƯU & KHÔI PHỤC cookie phiên ngay sau mỗi lần đăng nhập thành công (không phụ thuộc Safari).
2. PHÁT HIỆN sớm phiên chết (cookie bị Facebook thu hồi) để login lại ngay, không bỏ lượt.
3. GIỚI HẠN số lần đăng nhập lại trong 24h để không chạm ngưỡng checkpoint của Meta.
4. BACKOFF thông minh giữa các lần thử (tránh spam login liên tục gây checkpoint).
5. Ghi nhận "cần người kiểm tra" (NEEDS_CHECK) khi phát hiện khoá/CAPTCHA.

Khác biệt so với máy Mac:
- Mac có Safari làm đường dự phòng copy cookie -> VM KHÔNG có, nên Session Keeper là đường dự phòng DUY NHẤT.
"""

from __future__ import annotations

import datetime
from enum import Enum
import json
import os
import shutil
import threading
import time
from typing import Dict, List, Optional, Tuple

class SessionIdentityStatus(str, Enum):
    """Trạng thái xác minh danh tính phiên đăng nhập"""
    UNVERIFIED = "UNVERIFIED"        # Chưa có UID hoặc chưa thể xác minh
    MATCHED = "MATCHED"              # UID phiên trùng khớp với UID tài khoản khai báo
    MISMATCHED = "MISMATCHED"        # UID phiên KHÔNG khớp với UID khai báo (nguy hiểm)
    CANNOT_VERIFY = "CANNOT_VERIFY"  # Không có dữ liệu cấu hình để đối chiếu

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_CACHE_DIR = os.path.join(BASE_DIR, "session_cache")
LEGACY_COOKIE_DIR = BASE_DIR

# Thư mục chứa cache phiên
os.makedirs(SESSION_CACHE_DIR, exist_ok=True)

# ===== Cấu hình bảo vệ tài khoản =====
MAX_LOGIN_ATTEMPTS_24H = 8      # Tối đa số lần thử login lại trong 24 giờ cho 1 nick
LOGIN_BLOCK_MINUTES = 60        # Nếu chạm trần, tạm khoá hoàn toàn trong N phút
SESSION_STALE_MINUTES = 45      # Cookie cache cũ hơn N phút -> coi như cần xác minh lại
SESSION_MAX_AGE_MINUTES = 30 * 24 * 60  # Cookie FB sống ~30 ngày; probe thật mới là trọng tâm
BACKOFF_SCHEDULE = [30, 60, 120]  # Giây chờ giữa các lần thử login (lần 1, 2, 3)
PROBE_INTERVAL_SEC = 120        # Chu kỳ kiểm tra sức khỏe phiên (giây)

# Domain được phép giữ lại trong cache phiên (chỉ Facebook, bỏ cookie Tyrahome/khác)
SESSION_ALLOWED_DOMAINS = ("facebook",)

# Cookie RÀNG BUỘC THIẾT BỊ: `wd`, `datr`, `sb`, `fr`... được Facebook gắn vào
# đúng 1 fingerprint + đúng 1 IP. Nếu ta nạp cookie này từ máy A sang máy B
# (hoặc từ IP nhà sang IP VPS) thì Facebook coi đó là "phiên bị đánh cắp /
# dùng trên nhiều thiết bị" và sẽ THU HỒI xs trong vòng vài ngày.
# Đây là nguyên nhân chính khiến tài khoản bị "đá" dù đã đăng nhập thành công.
DEVICE_BOUND_COOKIES = ("wd", "datr", "sb", "fr", "dpr", "ps_l", "ps_n", "locale")

# Cookie mang ý nghĩa "phiên đã đăng nhập" - bắt buộc phải có đủ 2 cái này
SESSION_IDENTITY_COOKIES = ("c_user", "xs")

_LOCK = threading.Lock()
_GUARD_FILE = os.path.join(SESSION_CACHE_DIR, "login_guard.json")


# =========================================================================
# Tiện ích đường dẫn
# =========================================================================
def get_session_file(account_id: str) -> str:
    """Đường dẫn file cache phiên của 1 nick"""
    clean_id = (account_id or "nick1").lower().strip()
    return os.path.join(SESSION_CACHE_DIR, f"{clean_id}_session.json")


def get_legacy_cookie_file(account_id: str) -> str:
    """Đường dẫn file cookie kiểu cũ (nick1_cookies.json) - giữ để tương thích ngược"""
    clean_id = (account_id or "nick1").lower().strip()
    return os.path.join(LEGACY_COOKIE_DIR, f"{clean_id}_cookies.json")


# =========================================================================
# Lưu / đọc cache phiên
# =========================================================================
def is_device_bound(cookie: dict) -> bool:
    """Cookie này có gắn với fingerprint/IP cụ thể không?"""
    return str(cookie.get("name", "") or "").lower() in DEVICE_BOUND_COOKIES


def normalize_cookie_expiry(cookies: List[dict], default_ttl_days: int = 30) -> List[dict]:
    """
    Chuẩn hoá hạn sửa cookie.

    VÌ SAO CẦN:
      Cookie lấy từ Chrome/Playwright thường có `expires = -1` (session cookie),
      tức là chết NGAY khi browser đóng. Khi ta lưu vào session_cache rồi
      nạp lại ở phiên sau, phiên đó chết lập tức -> tài khoản bị coi là
      "đã đăng nhập rồi mất phiên" liên tục -> Facebook rất dễ thu hồi xs.

      Hàm này gán cho cookie session một hạn sửa hợp lý (mặc định 30 ngày,
      đúng với vòng đời thực tế của cookie FB) để phiên sống dai hơn.
    """
    out: List[dict] = []
    default_exp = time.time() + (default_ttl_days * 86400)
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        item = dict(c)
        try:
            exp = float(item.get("expires", -1) or -1)
        except (TypeError, ValueError):
            exp = -1
        if exp <= 0:
            item["expires"] = default_exp
        else:
            item["expires"] = exp
        out.append(item)
    return out


def filter_session_cookies(cookies: List[dict]) -> List[dict]:
    """
    Lọc cookie chỉ giữ domain Facebook + chuẩn hoá hạn sửa.
    - Bỏ cookie của Tyrahome / domain khác (tránh nạp nhầm vào context)
    - Bỏ cookie rỗng giá trị
    - Cookie session (expires <= 0) được gán hạn mặc định 30 ngày
    """
    out: List[dict] = []
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        dom = str(c.get("domain", "") or "").lower().lstrip(".")
        if not dom:
            continue
        if not any(d in dom for d in SESSION_ALLOWED_DOMAINS):
            continue
        if not c.get("name"):
            continue
        if c.get("value") in (None, ""):
            continue
        out.append(c)
    return normalize_cookie_expiry(out)


def split_session_cookies(cookies: List[dict]) -> Tuple[List[dict], List[dict]]:
    """
    Tách bộ cookie thành 2 nhóm:
      - identity : cookie mang ý nghĩa phiên đăng nhập (c_user, xs, ...) -> AN TOÀN để nạp chéo máy
      - device   : cookie ràng buộc thiết bị (wd, datr, sb, fr, ...) -> KHÔNG BAO GIỜ nạp chéo máy

    Nguyên tắc bất di bất dịch:
      Cookie `device` sinh ra trên máy/IP A nạp vào máy/IP B sẽ khiến Facebook
      phát hiện phiên bị "nhân bản" -> thu hồi `xs` sau vài ngày.
      Vì vậy khi phục hồi phiên ta CHỈ nạp nhóm identity.
    """
    identity: List[dict] = []
    device: List[dict] = []
    for c in filter_session_cookies(cookies):
        if is_device_bound(c):
            device.append(c)
        else:
            identity.append(c)
    return identity, device


def portable_session_cookies(cookies: List[dict]) -> List[dict]:
    """
    Bộ cookie AN TOÀN để nạp vào một profile/máy khác.
    Chỉ giữ nhóm identity.

    Đây là hàm DUY NHẤT nên được dùng khi add_cookies() từ session_cache.
    """
    identity, _device = split_session_cookies(cookies)
    return identity


def migrate_session_cache(default_ttl_days: int = 30) -> List[str]:
    """
    Chuẩn hoá toàn bộ cache phiên đã lưu (migrate dữ liệu cũ).

    VÌ SAO CẦN:
      Các cache được tạo bởi phiên bản cũ lưu cookie với `expires = -1` hoặc
      `None` (session cookie). Những cookie đó chết ngay khi browser đóng,
      nên lần chạy sau bot phải đăng nhập lại từ đầu -> tài khoản bị "out"
      liên tục. Hàm này gán hạn sửa hợp lý (30 ngày) cho các cookie đó
      mà không cần đăng nhập lại.

    Trả về danh sách account_id đã được migrate.
    """
    migrated: List[str] = []
    try:
        files = [f for f in os.listdir(SESSION_CACHE_DIR)
                 if f.endswith("_session.json") and not f.startswith(".")]
    except Exception:
        return migrated

    for fname in files:
        path = os.path.join(SESSION_CACHE_DIR, fname)
        acc_id = fname[: -len("_session.json")]
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        cookies = data.get("cookies")
        if not isinstance(cookies, list) or not cookies:
            continue
        changed = False
        norm: List[dict] = []
        for c in cookies:
            if not isinstance(c, dict):
                continue
            item = dict(c)
            try:
                exp = float(item.get("expires", -1) or -1)
            except (TypeError, ValueError):
                exp = -1
            if exp <= 0:
                item["expires"] = time.time() + (default_ttl_days * 86400)
                changed = True
            norm.append(item)
        if not changed:
            continue
        data["cookies"] = norm
        try:
            # Ghi atomically để không mất cache nếu process chết giữa chừng
            tmp_path = path + ".migrating"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, path)
            migrated.append(acc_id)
        except Exception:
            try:
                if os.path.exists(path + ".migrating"):
                    os.remove(path + ".migrating")
            except Exception:
                pass
    return migrated


def verify_session_identity(account_id: str, c_user: str, expected_uid: Optional[str] = None) -> Tuple[SessionIdentityStatus, str]:
    """
    Xác minh danh tính phiên đăng nhập theo 4 trạng thái độc lập.
    Không tiết lộ thông tin bí mật ra chuỗi thông báo.
    """
    clean_id = (account_id or "").lower().strip()
    if not clean_id:
        return SessionIdentityStatus.CANNOT_VERIFY, "Không thể xác minh: Thiếu account_id."

    # Nếu chưa truyền expected_uid, tra cứu từ accounts_config.json qua load_accounts_config
    if expected_uid is None:
        try:
            from multi_account_manager import load_accounts_config
            accs = load_accounts_config()
            for a in accs:
                if a.get("id") == clean_id:
                    expected_uid = str(a.get("c_user", "") or "").strip()
                    break
        except Exception as e:
            return SessionIdentityStatus.CANNOT_VERIFY, f"Lỗi đọc cấu hình tài khoản {clean_id}: {e}"

    clean_expected = str(expected_uid or "").strip()
    if not clean_expected:
        return SessionIdentityStatus.CANNOT_VERIFY, f"Tài khoản {clean_id} chưa khai báo UID trong cấu hình."

    clean_c_user = str(c_user or "").strip()
    if not clean_c_user:
        return SessionIdentityStatus.UNVERIFIED, f"Chưa có UID trong phiên để xác minh cho tài khoản {clean_id}."

    if clean_c_user == clean_expected:
        return SessionIdentityStatus.MATCHED, f"Danh tính khớp: UID {clean_c_user} đúng với cấu hình tài khoản {clean_id}."
    else:
        return SessionIdentityStatus.MISMATCHED, f"Danh tính KHÔNG khớp: UID phiên ({clean_c_user}) khác với cấu hình ({clean_expected}) của {clean_id}."


def save_session(account_id: str, cookies: List[dict], c_user: str = "") -> bool:
    """
    Lưu cookie phiên an toàn (Atomic write & Thread-safe).
    - Ghi đồng thời file cache mới (session_cache) và file kiểu cũ (nickX_cookies.json).
    - CHỈ lưu cookie domain Facebook.
    - Chống ghi đè khi dữ liệu không hoàn chỉnh.
    """
    if not isinstance(account_id, str):
        print(f"[SessionKeeper] ❌ Lỗi: account_id phải là kiểu str, nhận được {type(account_id).__name__}. Không lưu session.")
        return False
    if not isinstance(cookies, list):
        print(f"[SessionKeeper] ❌ Lỗi: cookies phải là kiểu list, nhận được {type(cookies).__name__}. Không lưu session.")
        return False

    clean_id = (account_id or "nick1").lower().strip()
    cookies = filter_session_cookies(cookies)
    if not cookies:
        print(f"[SessionKeeper] ⚠️ Không có cookie Facebook hợp lệ để lưu cho {clean_id}.")
        return False

    # Tự động trích xuất c_user từ cookie nếu chưa truyền vào
    if not c_user:
        for c in cookies:
            if c.get("name") == "c_user" and c.get("value"):
                c_user = str(c.get("value", "")).strip()
                break

    # Chỉ cập nhật session cache khi có dữ liệu hợp lệ (phải có cả c_user và xs)
    has_xs = any(c.get("name") == "xs" and c.get("value") for c in cookies)
    if not c_user or not has_xs:
        print(f"[SessionKeeper] ⚠️ Bỏ qua lưu phiên {clean_id}: Thiếu cookie xác thực c_user={bool(c_user)} hoặc xs={bool(has_xs)}.")
        return False

    # BẢO VỆ CHỐNG HẠ CẤP PHIÊN (Session Downgrade Guard):
    # Nếu trên đĩa ĐÃ CÓ phiên đăng nhập hợp lệ (có c_user và xs),
    # nhưng bộ cookie mới thiếu c_user hoặc xs, thì TUYỆT ĐỐI KHÔNG ghi đè.
    existing = load_session(clean_id)
    if existing and existing.get("c_user"):
        if not c_user or not has_xs:
            print(f"[SessionKeeper] 🛑 Bỏ qua lưu phiên {clean_id}: Cookie mới thiếu c_user/xs, giữ nguyên phiên hiện tại ({existing.get('c_user')}).")
            return False

    now = time.time()
    payload = {
        "account_id": clean_id,
        "c_user": str(c_user or "").strip(),
        "saved_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "saved_at_ts": now,
        "cookie_count": len(cookies),
        "cookies": cookies
    }

    session_path = get_session_file(clean_id)
    tmp_path = session_path + f".tmp.{os.getpid()}.{now}"
    legacy_path = get_legacy_cookie_file(clean_id)
    legacy_tmp = legacy_path + f".tmp.{os.getpid()}.{now}"

    with _LOCK:
        ok = False
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, session_path)
            ok = True
        except Exception as e:
            print(f"[SessionKeeper] ❌ Lỗi ghi session {clean_id}: {e}")
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
            return False

        # Ghi bản tương thích ngược an toàn (atomic write)
        try:
            with open(legacy_tmp, "w", encoding="utf-8") as f:
                json.dump(cookies, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(legacy_tmp, legacy_path)
        except Exception as e:
            print(f"[SessionKeeper] ⚠️ Lỗi ghi legacy cookies {clean_id}: {e}")
            if os.path.exists(legacy_tmp):
                try:
                    os.remove(legacy_tmp)
                except Exception:
                    pass

        return ok


async def save_session_from_context(ctx, account_id: str, c_user: str = "") -> bool:
    """
    Trích xuất cookies từ Playwright BrowserContext và lưu cache an toàn (Asynchronous).
    Nhận đúng thứ tự tham số: (ctx, account_id, c_user).
    """
    if ctx is None:
        print(f"[SessionKeeper] ❌ Lỗi: BrowserContext là None cho {account_id}")
        return False
    try:
        all_cookies = await ctx.cookies("https://www.facebook.com")
        return save_session(account_id, all_cookies, c_user=c_user)
    except Exception as e:
        print(f"[SessionKeeper] ❌ Lỗi trích xuất cookies từ BrowserContext ({account_id}): {e}")
        return False


def load_session(account_id: str, max_age_minutes: Optional[int] = None) -> Optional[dict]:
    """
    Đọc cache phiên của 1 nick một cách an toàn.
    - Xử lý file hỏng/thiếu/không hợp lệ mà không crash.
    - Chống nạp chéo session giữa các nick (kiểm tra account_id bên trong file).
    - Nếu max_age_minutes được truyền và cache quá cũ -> trả về None.
    """
    clean_id = (account_id or "nick1").lower().strip()
    path = get_session_file(clean_id)
    if not os.path.exists(path):
        return None

    with _LOCK:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError) as err:
            # File bị hỏng -> sao lưu file hỏng để điều tra, không tự ý xoá mất dấu vết
            corrupted_backup = path + f".corrupted.{int(time.time())}"
            try:
                shutil.copy2(path, corrupted_backup)
            except Exception:
                pass
            print(f"[SessionKeeper] Lỗi file session {clean_id} bị hỏng ({err}). Đã sao lưu thành {os.path.basename(corrupted_backup)}")
            return None
        except Exception as e:
            print(f"[SessionKeeper] Lỗi đọc file session {clean_id}: {e}")
            return None

    if not isinstance(data, dict) or not data.get("cookies"):
        return None

    # Kiểm tra tính độc lập: File của nick A không được chứa session của nick B
    payload_acc = str(data.get("account_id", "") or "").lower().strip()
    if payload_acc and payload_acc != clean_id:
        print(f"🚨 [SessionKeeper] File session tại '{path}' chứa account_id '{payload_acc}' khác với yêu cầu '{clean_id}'! Từ chối nạp chéo.")
        return None

    if max_age_minutes is not None:
        age_min = (time.time() - float(data.get("saved_at_ts", 0))) / 60.0
        if age_min > max_age_minutes:
            return None

    return data


def load_session_cookies(account_id: str, max_age_minutes: Optional[int] = None) -> List[dict]:
    """Lấy danh sách cookie từ cache (rỗng nếu không có hoặc quá cũ)"""
    data = load_session(account_id, max_age_minutes=max_age_minutes)
    if not data:
        return []
    return filter_session_cookies(data.get("cookies", []))


def validate_session_cookies(cookies: List[dict], require_device_cookies: bool = False) -> dict:
    """
    Kiểm tra một bộ cookie phiên có đúng không và còn hạn không.

    Trả về dict:
      valid         : bool
      has_c_user    : bool
      has_xs        : bool
      has_wd        : bool
      expired_names : list tên cookie đã hết hạn
      reason        : str
    """
    result = {
        "valid": False,
        "has_c_user": False,
        "has_xs": False,
        "has_wd": False,
        "expired_names": [],
        "reason": "",
    }
    if not cookies:
        result["reason"] = "không có cookie"
        return result

    now = time.time()
    for c in cookies:
        name = c.get("name")
        if name == "c_user":
            result["has_c_user"] = True
        elif name == "xs":
            result["has_xs"] = True
        elif name == "wd":
            result["has_wd"] = True

        exp = c.get("expires", -1)
        try:
            if exp and float(exp) > 0 and float(exp) < now:
                result["expired_names"].append(name)
        except Exception:
            pass

    if not result["has_c_user"]:
        result["reason"] = "thiếu cookie c_user"
        return result
    if not result["has_xs"]:
        result["reason"] = "thiếu cookie xs (phiên đã chết)"
        return result

    critical_expired = [n for n in result["expired_names"] if n in ("c_user", "xs")]
    if critical_expired:
        result["reason"] = "cookie đã hết hạn: " + ", ".join(critical_expired)
        return result

    if require_device_cookies and not result["has_wd"]:
        result["reason"] = "thiếu cookie wd (phiên không gắn đúng thiết bị)"
        return result

    result["valid"] = True
    result["reason"] = "OK"
    return result


def is_session_valid(account_id: str, require_device_cookies: bool = False) -> bool:
    """Kiểm tra nhanh cache phiên của 1 nick có còn dùng được không."""
    data = load_session(account_id)
    if not data:
        return False
    cookies = filter_session_cookies(data.get("cookies", []))
    return validate_session_cookies(cookies, require_device_cookies).get("valid", False)


def get_session_info(account_id: str) -> dict:
    """Thông tin tóm tắt phiên để hiển thị trên giao diện"""
    data = load_session(account_id)
    if not data:
        return {
            "has_session": False,
            "c_user": "",
            "saved_at": "",
            "age_minutes": None,
            "cookie_count": 0
        }
    age_min = (time.time() - float(data.get("saved_at_ts", 0))) / 60.0
    return {
        "has_session": True,
        "c_user": data.get("c_user", ""),
        "saved_at": data.get("saved_at", ""),
        "age_minutes": round(age_min, 1),
        "cookie_count": data.get("cookie_count", len(data.get("cookies", []))),
        "is_stale": age_min > SESSION_STALE_MINUTES
    }


def clear_session(account_id: str, archive_backup: bool = True) -> Optional[str]:
    """
    Xoá cache phiên an toàn (có sao lưu dự phòng vào archive).
    Không bao giờ xoá vĩnh viễn mà không giữ lại bản backup để phục vụ điều tra.
    """
    clean_id = (account_id or "nick1").lower().strip()
    archived_file = None
    with _LOCK:
        for p in [get_session_file(clean_id), get_legacy_cookie_file(clean_id)]:
            if os.path.exists(p):
                if archive_backup:
                    archive_dir = os.path.join(SESSION_CACHE_DIR, "archive")
                    os.makedirs(archive_dir, exist_ok=True)
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                    archived_file = os.path.join(archive_dir, f"{os.path.basename(p)}.bak_{ts}")
                    try:
                        shutil.copy2(p, archived_file)
                    except Exception:
                        pass
                try:
                    os.remove(p)
                except Exception:
                    pass
    return archived_file


# =========================================================================
# Login Guard - chống spam đăng nhập lại
# =========================================================================
def _load_guard() -> dict:
    """Đọc file bộ đếm thử đăng nhập"""
    if not os.path.exists(_GUARD_FILE):
        return {}
    try:
        with open(_GUARD_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_guard(guard: dict):
    """Ghi file bộ đếm thử đăng nhập"""
    try:
        with open(_GUARD_FILE, "w", encoding="utf-8") as f:
            json.dump(guard, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _prune_attempts(attempts: List[float]) -> List[float]:
    """Loại bỏ các lần thử cũ hơn 24h"""
    cutoff = time.time() - 86400
    return [a for a in attempts if a > cutoff]


def record_login_attempt(account_id: str) -> int:
    """
    Ghi nhận 1 lần thử đăng nhập. Trả về tổng số lần thử trong 24h.
    """
    clean_id = (account_id or "nick1").lower().strip()
    with _LOCK:
        guard = _load_guard()
        entry = guard.get(clean_id, {}) or {}
        attempts = _prune_attempts(list(entry.get("attempts", [])))
        attempts.append(time.time())
        entry["attempts"] = attempts
        entry["last_attempt_ts"] = time.time()
        guard[clean_id] = entry
        _save_guard(guard)
        return len(attempts)


def get_login_attempts(account_id: str) -> int:
    """Số lần thử đăng nhập trong 24h gần nhất"""
    clean_id = (account_id or "nick1").lower().strip()
    guard = _load_guard()
    entry = guard.get(clean_id, {}) or {}
    return len(_prune_attempts(list(entry.get("attempts", []))))


def can_attempt_login(account_id: str) -> Tuple[bool, str]:
    """
    Kiểm tra có được phép thử đăng nhập lại không.
    Trả về (allowed, reason)

    LOGIC ĐÚNG (đã sửa lỗi kẹt vĩnh viễn):
      - Khoá tạm thời (blocked_until) chỉ có hiệu lực TRONG thời gian khoá.
      - Khi hết thời gian khoá, các lần thử đã tính vào "khối chặn" phải được
        XOÁ để không tạo vòng lặp khoá 60' -> khoá 60' -> khoá 60'... mãi mãi.
      - Bộ đếm 24h chỉ tính các lần thử thực sự (không tính lần bị khoá).
    """
    clean_id = (account_id or "nick1").lower().strip()
    with _LOCK:
        guard = _load_guard()
        entry = guard.get(clean_id, {}) or {}

        # Đang bị khoá tạm thời
        blocked_until = float(entry.get("blocked_until", 0) or 0)
        now = time.time()
        if blocked_until > now:
            remaining_min = int((blocked_until - now) // 60) + 1
            return False, (
                f"Đã chạm trần {MAX_LOGIN_ATTEMPTS_24H} lần đăng nhập/24h. "
                f"Tạm khoá thêm {remaining_min} phút để tránh checkpoint. "
                f"Hãy kiểm tra tài khoản thủ công."
            )

        attempts = _prune_attempts(list(entry.get("attempts", [])))
        if len(attempts) >= MAX_LOGIN_ATTEMPTS_24H:
            # Chạm trần -> khoá tạm thời VÀ xoá bộ đếm (tránh kẹt vĩnh viễn).
            # Các lần thử mới sau khi khoá hết sẽ được đếm lại từ đầu.
            entry["attempts"] = []
            entry["blocked_until"] = now + LOGIN_BLOCK_MINUTES * 60
            entry["blocked_at"] = now
            entry["blocked_reason"] = f"Chạm trần {MAX_LOGIN_ATTEMPTS_24H} lần đăng nhập/24h"
            guard[clean_id] = entry
            _save_guard(guard)
            return False, (
                f"Đã chạm trần {MAX_LOGIN_ATTEMPTS_24H} lần đăng nhập/24h. "
                f"Tạm khoá {LOGIN_BLOCK_MINUTES} phút để bảo vệ tài khoản khỏi checkpoint."
            )

        return True, f"Được phép thử đăng nhập (đã thử {len(attempts)}/{MAX_LOGIN_ATTEMPTS_24H} lần trong 24h)."


def reset_login_guard(account_id: str):
    """Xoá bộ đếm thử đăng nhập (dùng khi người dùng vừa đăng nhập tay thành công)"""
    with _LOCK:
        guard = _load_guard()
        if account_id:
            guard.pop((account_id or "nick1").lower().strip(), None)
        else:
            guard = {}
        _save_guard(guard)


def get_backoff_delay(attempt_index: int) -> int:
    """Thời gian chờ (giây) trước lần thử thứ attempt_index (0-based)"""
    if attempt_index < len(BACKOFF_SCHEDULE):
        return BACKOFF_SCHEDULE[attempt_index]
    return BACKOFF_SCHEDULE[-1]


def export_sessions_backup(dest_dir: str) -> str:
    """Sao lưu toàn bộ cache phiên ra thư mục khác (dùng khi chuyển máy)"""
    try:
        os.makedirs(dest_dir, exist_ok=True)
        shutil.copytree(SESSION_CACHE_DIR, dest_dir, dirs_exist_ok=True)
        return dest_dir
    except Exception as e:
        print(f"[SessionKeeper] Lỗi backup: {e}")
        return ""
