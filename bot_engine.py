"""
Engine tự động hóa Đăng bài & Báo bài KPI Tyra Performance + Facebook
Cơ chế kép thông minh:
1. Tự động nhận diện màn hình đăng nhập Tyrahome và tự động điền Email + Mật khẩu!
2. Bộ lọc Quận/Khu vực cho Sales CHDV.
3. Hỗ trợ chọn mẫu có sẵn trên Tyrahome hoặc tạo mẫu mới & spin AI.
4. Tự động báo bài ghi nhận KPI.
"""

from __future__ import annotations

import asyncio
from enum import Enum
import json
import os
import random
import re
import signal
import sys
import time
from urllib.parse import urlparse
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
from playwright.async_api import async_playwright, BrowserContext, Page, Locator


class FacebookLoginStatus(str, Enum):
    """Trạng thái phiên đăng nhập Facebook phân cấp"""
    LOGGED_IN = "LOGGED_IN"                    # Chắc chắn đã đăng nhập (có Avatar, navigation, composer)
    LOGGED_OUT = "LOGGED_OUT"                  # Chắc chắn chưa đăng nhập (ở trang /login thông thường, form login sạch)
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"  # Facebook hiển thị checkpoint, 2FA, security verification hoặc yêu cầu xác minh danh tính
    ACCOUNT_MISMATCH = "ACCOUNT_MISMATCH"      # UID thực tế trong browser profile không khớp với UID cấu hình của tài khoản
    UNKNOWN = "UNKNOWN"                        # Chưa thể xác định (trang đang tải dở, không đủ bằng chứng)


def is_facebook_checkpoint_or_verification_url(url: str) -> bool:
    """
    Xác định URL có phải là trang checkpoint / 2FA / verification của Facebook hay không.
    Dùng urllib.parse.urlparse để phân tích path thực tế.
    TUYỆT ĐỐI không phân loại checkpoint chỉ vì query parameter chứa chữ 'checkpoint'
    (ví dụ: '?checkpoint_src=any' khi người dùng đã chuyển hướng về News Feed '/').
    """
    if not url:
        return False
    try:
        parsed = urlparse(url)
        path = (parsed.path or "").lower().rstrip("/")
        checkpoint_paths = (
            "/checkpoint",
            "/login/checkpoint",
            "/two_step_verification",
            "/two_step",
            "/two_factor",
            "/two_factor_verification",
            "/security/2fa",
        )
        return any(path == cp or path.startswith(cp + "/") for cp in checkpoint_paths)
    except Exception:
        return False


def is_facebook_login_url(url: str) -> bool:
    """
    Xác định URL có phải là trang đăng nhập thông thường (/login) của Facebook hay không.
    """
    if not url:
        return False
    try:
        parsed = urlparse(url)
        path = (parsed.path or "").lower().rstrip("/")
        if path in ("/login", "/login.php") or path.startswith("/login/"):
            return True
        if path in ("", "/") and "stype=lo" in (parsed.query or "").lower():
            return True
        return False
    except Exception:
        return False


from district_helper import (
    find_canonical_template,
    get_template_clean_content,
    identify_districts,
    is_group_in_district,
    is_group_suitable,
    list_template_photos,
    load_app_config,
    load_groups_cache,
    parse_member_count,
    save_groups_cache,
)
from image_mutator import (
    prepare_anti_fingerprint_batch,
    cleanup_session_mutated_images,
    cleanup_old_mutated_images,
)
from tracker import (
    add_tracker_log,
    add_tracker_result,
    get_pending_tracker_results,
    reset_tracker,
    stop_tracker,
    update_tracker,
    update_tracker_result_to_approved,
    update_tracker_result_status,
)
from multi_account_manager import (
    get_account_profile_path,
    is_profile_locked,
    clean_singleton_lock_for_dir,
    save_nick1_joined_groups,
    load_nick1_joined_groups,
    check_account_facebook_status,
    load_accounts_config,
    save_accounts_config,
    modify_accounts_config,
    add_account_joined_group,
)
from session_manager import (
    save_session,
    load_session_cookies,
    get_session_info,
    clear_session,
    record_login_attempt,
    can_attempt_login,
    get_login_attempts,
    get_backoff_delay,
    reset_login_guard,
    filter_session_cookies,
    MAX_LOGIN_ATTEMPTS_24H,
    SESSION_MAX_AGE_MINUTES,
)
from anti_detect import (
    apply_anti_detect,
    get_context_options,
    get_proxy_options,
)
from human_agent import (
    HumanAgentSession,
    compute_human_cooldown,
    generate_agent_post_text,
    get_account_persona,
    load_agent_settings,
)

CHROME_USER_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".chrome_user_data")
os.makedirs(CHROME_USER_DATA_DIR, exist_ok=True)

COMMON_CHROME_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-blink-features=AutomationControlled",
    "--disable-gpu",
]


def clean_singleton_lock(user_data_dir: str = CHROME_USER_DATA_DIR):
    """Xóa các file lock bị kẹt của Chromium một cách an toàn (chỉ xóa khi tiến trình cũ đã chết)"""
    from multi_account_manager import clean_singleton_lock_for_dir
    ok, pid, msg = clean_singleton_lock_for_dir(user_data_dir)
    if not ok:
        print(f"⚠️ [ProfileLock] {msg}")


def get_safari_facebook_cookies() -> List[dict]:
    """Tự động trích xuất cookie Facebook từ trình duyệt Safari của macOS"""
    p = os.path.expanduser('~/Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies')
    if not os.path.exists(p):
        return []
    try:
        import struct
        with open(p, 'rb') as f:
            data = f.read()
        if data[:4] != b'cook':
            return []
        num_pages = struct.unpack('>I', data[4:8])[0]
        page_sizes = struct.unpack(f'>{num_pages}I', data[8:8 + 4 * num_pages])
        pos = 8 + 4 * num_pages
        cookies = []
        for size in page_sizes:
            page_data = data[pos:pos + size]
            pos += size
            if len(page_data) < 8:
                continue
            num_cookies = struct.unpack('<I', page_data[4:8])[0]
            cookie_offsets = struct.unpack(f'<{num_cookies}I', page_data[8:8 + 4 * num_cookies])
            for c_offset in cookie_offsets:
                c_data = page_data[c_offset:]
                url_offset = struct.unpack('<I', c_data[16:20])[0]
                name_offset = struct.unpack('<I', c_data[20:24])[0]
                path_offset = struct.unpack('<I', c_data[24:28])[0]
                value_offset = struct.unpack('<I', c_data[28:32])[0]
                def get_str(offset):
                    end = c_data.find(b'\x00', offset)
                    if end != -1:
                        return c_data[offset:end].decode('utf-8', errors='ignore')
                    return ''
                domain = get_str(url_offset)
                if 'facebook' in domain.lower() or 'tyra' in domain.lower():
                    cookies.append({
                        'domain': domain if domain.startswith('.') else '.' + domain,
                        'name': get_str(name_offset),
                        'path': get_str(path_offset) or '/',
                        'value': get_str(value_offset)
                    })
        return cookies
    except Exception:
        return []



def extract_distinctive_template_keywords(template_name: str) -> List[str]:
    """Trích xuất từ khóa độc nhất (tên đường/tên riêng) của mẫu căn phòng, loại bỏ hoàn toàn các từ phổ thông"""
    if not template_name:
        return []
    raw = re.sub(r'\(.*?\)', '', template_name).strip()
    mapping = {
        "đỗ quang đẩu": ["đỗ quang đẩu", "quang đẩu"],
        "tô hiến thành": ["tô hiến thành", "hiến thành"],
        "nguyễn bỉnh khiêm": ["nguyễn bỉnh khiêm", "bỉnh khiêm"],
        "trương quyền": ["trương quyền"],
        "phạm ngọc thạch": ["phạm ngọc thạch", "ngọc thạch"],
        "lê văn sỹ": ["lê văn sỹ", "văn sỹ"],
        "nguyễn trãi": ["nguyễn trãi"],
        "trần hưng đạo": ["trần hưng đạo", "hưng đạo"],
        "3/2": ["3/2", "3 tháng 2", "đường 3/2"],
    }
    raw_lower = raw.lower()
    for key, kw_list in mapping.items():
        if key in raw_lower:
            return kw_list

    stop_words = {"đường", "quận", "phường", "của", "tôi", "phòng", "nhà", "biến", "thể", "căn", "hộ", "chdv", "studio", "giá", "rẻ", "ngay", "trung", "tâm", "cho", "thuê"}
    parts = [w for w in re.split(r'[, -]+', raw_lower) if len(w) >= 3 and w not in stop_words]
    if len(parts) >= 2:
        return [" ".join(parts)]
    return parts or [raw_lower]

class TyraFacebookBot:
    def __init__(self, cdp_url: str = "http://127.0.0.1:9222"):
        self.cdp_url = cdp_url
        self.account_id: str = "nick1"
        self.playwright = None
        self.browser = None
        self.context: Optional[BrowserContext] = None
        self.tyra_page: Optional[Page] = None
        self.is_running = False
        self.should_stop = False
        self.account_login_statuses: Dict[str, FacebookLoginStatus] = {}
        self.human_agent = HumanAgentSession()

    async def connect(
        self,
        log_callback: Optional[Callable[[str], None]] = None,
        headless: bool = True,
        account_id: str = "nick1"
    ) -> bool:
        """Kết nối tự động vào Google Chrome cho một tài khoản cụ thể (mặc định chạy ngầm headless=True)"""
        # Bắt buộc headless=True trên môi trường máy chủ Linux không có X Server / DISPLAY
        if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            headless = True

        clean_acc_id = (account_id or "nick1").lower().strip()
        self.account_id = clean_acc_id

        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        try:
            self.playwright = await async_playwright().start()

            # Thử kết nối qua cổng 9222 trước (nếu người dùng có bật sẵn)
            try:
                self.browser = await self.playwright.chromium.connect_over_cdp(self.cdp_url, timeout=2000)
                self.context = self.browser.contexts[0]
                log(f"✅ Đã kết nối vào phiên Chrome có sẵn cho {clean_acc_id.upper()}!")
                return True
            except Exception:
                pass

            profile_dir = get_account_profile_path(clean_acc_id)
            os.makedirs(profile_dir, exist_ok=True)

            # Kiểm tra lock profile trước khi mở
            is_locked, pid, lock_msg = is_profile_locked(profile_dir)
            if is_locked:
                log(f"🛑 [PROFILE LOCKED] {clean_acc_id.upper()}: Profile '{os.path.basename(profile_dir)}' đang bị chiếm giữ bởi PID {pid}. Không thể mở.")
                return False

            clean_singleton_lock_for_dir(profile_dir)

            # Tự động chạy Chrome ngầm bên dưới với cờ chống phát hiện tự động
            log(f"🚀 Đang khởi động trình duyệt chạy ngầm ({clean_acc_id.upper()})..." if headless else f"🚀 Đang mở cửa sổ trình duyệt ({clean_acc_id.upper()})...")
            launch_kwargs = {
                "user_data_dir": profile_dir,
                "headless": headless,
                "permissions": ["clipboard-read", "clipboard-write"],
                "ignore_default_args": ["--enable-automation"],
                "args": COMMON_CHROME_ARGS,
                "timeout": 30000
            }
            # Anti-detect: fingerprint ổn định + proxy (né Arkose trên IP datacenter)
            launch_kwargs.update(get_context_options(clean_acc_id))
            _acc_proxy = get_proxy_options(clean_acc_id)
            if _acc_proxy:
                launch_kwargs["proxy"] = _acc_proxy
                log(f"🌐 {clean_acc_id.upper()} sẽ đi qua proxy: {_acc_proxy.get('server', '')}")
            for retry_lock in range(3):
                try:
                    self.context = await self.playwright.chromium.launch_persistent_context(**launch_kwargs)
                    break
                except Exception as ex:
                    if "SingletonLock" in str(ex) or "Timeout" in str(ex) or "database is locked" in str(ex):
                        clean_singleton_lock_for_dir(profile_dir)
                        if retry_lock < 2:
                            await asyncio.sleep(1)
                            continue
                        raise ex
                    elif "distribution 'chrome' is not found" in str(ex) or "Executable doesn't exist" in str(ex):
                        log("ℹ️ Kênh Chrome không khả dụng, tự động chuyển sang Chromium mặc định...")
                        launch_kwargs.pop("channel", None)
                        self.context = await self.playwright.chromium.launch_persistent_context(**launch_kwargs)
                        break
                    else:
                        raise ex

            await apply_anti_detect(self.context, clean_acc_id)

            # PERSISTENT CONTEXT: Giữ nguyên vẹn 100% token phần cứng, IndexedDB và Cookie trong profile.
            log(f"🛡️ [Persistent Profile] Đã khởi động trình duyệt {clean_acc_id.upper()} từ thư mục hồ sơ {os.path.basename(profile_dir)}.")

            # Khôi phục session nếu cần (đặc biệt hữu ích khi nạp cache trên VPS)
            await self._restore_session(self.context, clean_acc_id, log)

            log("✅ Trình duyệt chạy ngầm đã sẵn sàng!" if headless else "✅ Đã mở trình duyệt!")
            return True

        except Exception as e:
            log(f"❌ LỖI KHỞI ĐỘNG TRÌNH DUYỆT ({clean_acc_id.upper()}): {e}")
            return False

    # ==========================================================
    # SESSION KEEPER - Các helper quản lý phiên bền vững (VM)
    # ==========================================================
    async def _persist_session(self, ctx: BrowserContext, account_id: str, log: Callable[[str], None]) -> bool:
        """
        Lưu cookie phiên vừa đăng nhập thành công vào cache bền vững.
        Đây là đường dự phòng DUY NHẤT trên VPS (không có Safari).
        """
        try:
            all_cookies = await ctx.cookies()
            if not all_cookies:
                return False
            # CHỈ lưu cookie domain Facebook (bỏ cookie Tyrahome/domain khác)
            all_cookies = filter_session_cookies(all_cookies)
            if not all_cookies:
                return False
            c_user = ""
            for c in all_cookies:
                if c.get("name") == "c_user":
                    c_user = str(c.get("value", ""))
                    break
            # Phiên Facebook hợp lệ BẮT BUỘC phải có c_user và xs
            has_xs = any(c.get("name") == "xs" and c.get("value") for c in all_cookies)
            if not c_user or not has_xs:
                return False
            ok = save_session(account_id, all_cookies, c_user=c_user)
            if ok:
                log(f"💾 Đã lưu phiên đăng nhập vĩnh viễn cho {account_id.upper()} ({len(all_cookies)} cookie, UID: {c_user}).")
            return ok
        except Exception as e:
            log(f"⚠️ Không lưu được cache phiên {account_id.upper()}: {e}")
            return False

    def _check_session_identity(self, account_id: str, c_user: str, log: Callable[[str], None]) -> bool:
        """
        Xác minh danh tính phiên Facebook theo 4 trạng thái độc lập (Production Reliability):
        - UNVERIFIED: Chưa có UID trong phiên để kiểm tra.
        - MATCHED: UID phiên khớp với UID cấu hình tài khoản.
        - MISMATCHED: UID phiên KHÔNG khớp với UID cấu hình:
            + DỪNG NGAY MỌI THAO TÁC trên tài khoản này để bảo vệ phiên.
            + TUYỆT ĐỐI KHÔNG xóa cookie và KHÔNG xóa file session (giữ nguyên để điều tra).
            + KHÔNG tự động đăng nhập lại hoặc thử vượt checkpoint.
            + Đánh dấu trạng thái NEEDS_CHECK trong cấu hình.
        - CANNOT_VERIFY: Không tìm thấy tài khoản hoặc tài khoản chưa có UID trong cấu hình.
        """
        from session_manager import SessionIdentityStatus, verify_session_identity

        status, reason = verify_session_identity(account_id, c_user)

        if status == SessionIdentityStatus.MATCHED:
            # Nếu tài khoản trước đó bị needs_check trong cấu hình, giải phóng về ready khi UID đã khớp
            try:
                def _updater_matched(accs):
                    updated = False
                    for a in accs:
                        if a.get("id") == account_id and a.get("status") in ("needs_check", "NEEDS_CHECK"):
                            a["status"] = "ready"
                            a["status_label"] = f"Đã đăng nhập (UID: {c_user})"
                            a["is_logged_in"] = True
                            updated = True
                            break
                    return accs if updated else False

                ok = modify_accounts_config(_updater_matched)
                if ok:
                    log(f"🎉 [{account_id.upper()}] Đã xác minh UID thành công! Đã giải tỏa trạng thái needs_check.")
            except Exception as ex:
                log(f"⚠️ [{account_id.upper()}] Lỗi khi khôi phục trạng thái cấu hình: {ex}")
            try:
                from telegram_notifier import mark_account_logged_in
                mark_account_logged_in(account_id)
            except Exception:
                pass
            return True

        elif status == SessionIdentityStatus.MISMATCHED:
            self.account_login_statuses[account_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
            log(f"🚨 [SESSION MISMATCH] {reason}")
            log(f"   🛑 ĐÃ DỪNG TÁC VỤ của {account_id.upper()} để bảo vệ tài khoản.")
            log(f"   ℹ️ GIỮ NGUYÊN dữ liệu session và cookie hiện tại để phục vụ điều tra.")
            log(f"   ⚠️ KHÔNG xoá cookie và KHÔNG thử đăng nhập lại nhằm tránh bị Meta checkpoint.")
            try:
                from telegram_notifier import notify_account_logged_out
                notify_account_logged_out(account_id, f"Lệch UID phiên đăng nhập ({reason})")
            except Exception:
                pass

            # Đánh dấu trạng thái NEEDS_CHECK trong accounts_config.json qua atomic transaction
            save_ok = False
            try:
                def _updater_mismatch(accs):
                    found = False
                    for a in accs:
                        if a.get("id") == account_id:
                            a["status"] = "needs_check"
                            a["status_label"] = "Cần kiểm tra: UID không khớp phiên"
                            a["is_logged_in"] = False
                            found = True
                            break
                    return accs if found else False

                save_ok = modify_accounts_config(_updater_mismatch)
                if not save_ok:
                    log(f"⚠️ [WARNING] Không thể lưu trạng thái needs_check vào accounts_config.json cho {account_id.upper()}.")
                else:
                    log(f"📝 Đã ghi nhận trạng thái 'needs_check' an toàn vào cấu hình.")
            except Exception as ex:
                log(f"⚠️ [WARNING] Lỗi khi cập nhật trạng thái needs_check cho {account_id.upper()}: {ex}")

            # DÙ LƯU CẤU HÌNH THÀNH CÔNG HAY THẤT BẠI: TUYỆT ĐỐI KHÔNG ĐƯỢC CHO PHÉP ĐĂNG BÀI
            return False

        elif status == SessionIdentityStatus.CANNOT_VERIFY:
            log(f"ℹ️ [SESSION IDENTITY] {account_id.upper()}: {reason}")
            return True

        elif status == SessionIdentityStatus.UNVERIFIED:
            log(f"ℹ️ [SESSION IDENTITY] {account_id.upper()}: {reason}")
            return True

        return True

    async def _restore_session(self, ctx: BrowserContext, account_id: str, log: Callable[[str], None]) -> bool:
        """
        Kiểm tra phiên Persistent Context hiện tại của tài khoản.
        - Nếu profile đã có cookie hợp lệ -> Dùng trực đếp, không nạp đè.
        - Nếu trên môi trường Linux VPS mà profile chưa có cookie -> Nạp từ session_cache sạch.

        BẤT BIẾN BẢO VỆ (sửa lỗi làm Facebook thu hồi phiên):
          Chỉ nạp nhóm cookie ĐỊNH DANH PHIÊN (c_user, xs, ...).
          TUYỆT ĐỐI không nạp cookie ràng buộc thiết bị (wd/datr/sb/fr/ps_l/...)
          từ session_cache, vì chúng gắn với đúng 1 fingerprint + 1 IP.
          Nạp chéo máy => Facebook thấy "phiên bị nhân bản" => thu hồi xs.
        """
        try:
            cookies = await ctx.cookies("https://www.facebook.com")
            c_user_val = next((str(c.get("value", "")).strip() for c in cookies if c.get("name") == "c_user" and c.get("value")), "")
            xs_val = next((str(c.get("value", "")).strip() for c in cookies if c.get("name") == "xs" and c.get("value")), "")
            has_auth = bool(c_user_val and xs_val)

            from session_manager import load_session_cookies, portable_session_cookies
            cached = load_session_cookies(account_id)
            cached_cuser = next((str(c.get("value", "")).strip() for c in (cached or []) if c.get("name") == "c_user" and c.get("value")), "")
            cached_xs = next((str(c.get("value", "")).strip() for c in (cached or []) if c.get("name") == "xs" and c.get("value")), "")

            if has_auth:
                id_ok = self._check_session_identity(account_id, c_user_val, log)
                if not id_ok:
                    return False
                # Nếu session_cache có phiên MỚI HƠN (xs khác với xs cũ trong profile và khớp c_user) -> nạp đè portable cookie
                if cached and cached_xs and cached_xs != xs_val and (not cached_cuser or cached_cuser == c_user_val):
                    portable = portable_session_cookies(cached)
                    if portable:
                        await ctx.add_cookies(portable)
                        log(f"♻️ [Sync Refresh] Đã cập nhật {len(portable)} cookie phiên mới nhất từ session_cache cho {account_id.upper()}.")
                        return True
                log(f"🛡️ [{account_id.upper()}] Phiên hợp lệ trực tiếp từ profile.")
                return True

            # Tuyến dự phòng: Nạp từ session_cache khi profile chưa có session (đặc biệt hữu ích trên VPS)
            if cached:
                portable = portable_session_cookies(cached)
                if not portable:
                    log(f"⚠️ [{account_id.upper()}] session_cache chỉ có cookie thiết bị, không nạp được (an toàn).")
                    return False
                await ctx.add_cookies(portable)
                log(f"♻️ [Restore] Đã nạp {len(portable)}/{len(cached)} cookie ĐỊNH DANH PHIÊN cho {account_id.upper()} "
                    f"(bỏ qua cookie thiết bị wd/datr/sb/fr để tránh bị Facebook thu hồi phiên).")
                return True
            return False
        except Exception:
            return False

    async def _probe_session_alive(self, ctx: BrowserContext, account_id: str) -> Tuple[bool, str]:
        """
        Kiểm tra nhanh phiên còn sống hay không (KHÔNG mở trang - chỉ đọc cookie).
        Cookie 'c_user' tồn tại KHÔNG đồng nghĩa phiên còn hợp lệ (Facebook có thể thu hồi
        phiên nhưng vẫn giữ cookie), nên cần probe thực tế khi nghi ngờ.

        Sửa lỗi: cache phiên hỏng/đọc lỗi sẽ khiến mọi lần probe trả về
        "phiên chết" -> hệ thống spam login. Nay nếu cache hỏng thìxoá sạch
        (có archive) để lần sau nạp lại từ đầu.
        """
        try:
            cookies = await ctx.cookies("https://www.facebook.com")
            names = {c.get("name") for c in cookies}
            if "c_user" not in names:
                return False, "Không còn cookie c_user"
            if "xs" not in names:
                return False, "Không còn cookie xs (phiên đã mất hiệu lực)"
            return True, "Cookie phiên vẫn đầy đủ"
        except Exception as e:
            # Cache hỏng -> dọn dẹp để tránh vòng lặp login vô hạn
            try:
                from session_manager import clear_session
                clear_session(account_id)
            except Exception:
                pass
            return False, f"Lỗi đọc cookie: {e}"

    async def _probe_session_really_alive(self, ctx: BrowserContext, account_id: str,
                                          page: Optional[Page] = None) -> Tuple[bool, str, FacebookLoginStatus]:
        """
        Probe THỰC TẾ phiên: mở trang Facebook và kiểm tra bằng chứng UI.

        `really_alive = True` chỉ khi:
          - URL không phải trang login/checkpoint, VÀ
          - có bằng chứng UI đã đăng nhập (avatar/feed/search).

        Cookie `c_user` tồn tại KHÔNG đủ để kết luận phiên còn sống, vì
        Facebook thu hồi `xs` nhưng vẫn giữ `c_user` trong một thời gian.

        Trả về (alive, reason, login_status).
        """
        own_page = False
        try:
            if page is None:
                page = await ctx.new_page()
                own_page = True
            try:
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_timeout(2000)
                try:
                    await self.dismiss_scraping_warning(page)
                except Exception:
                    pass
            except Exception as nav_err:
                # Không tải được = không phải bằng chứng phiên chết
                return True, f"Không tải được Facebook ({str(nav_err)[:50]}) - coi như còn phiên", FacebookLoginStatus.UNKNOWN
            status = await self.get_login_status(page, ctx=ctx, timeout_ms=5000)
            if status == FacebookLoginStatus.LOGGED_IN:
                return True, "Bằng chứng UI xác nhận đã đăng nhập", status
            if status == FacebookLoginStatus.NEEDS_VERIFICATION:
                return False, "Facebook yêu cầu xác minh bảo mật (checkpoint/2FA)", status
            return False, f"Facebook UI không xác nhận đăng nhập ({status.name})", status
        except Exception as e:
            return True, f"Lỗi probe ({str(e)[:50]}) - coi như còn phiên", FacebookLoginStatus.UNKNOWN
        finally:
            if own_page and page is not None:
                try:
                    await page.close()
                except Exception:
                    pass

    async def dismiss_scraping_warning(self, page: Page, log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """
        Tự động bấm 'Bỏ qua' (Dismiss) khi Meta hiện popup cảnh báo scraping hoặc popup thông báo.
        KHÔNG bấm các nút đăng nhập / Tiếp tục ở đây để tránh bấm nhầm nút Tiếp tục trên màn hình 2FA.
        """
        try:
            dismiss_btn = page.locator(
                "div[role='dialog'] button:has-text('Lúc khác'), "
                "div[role='dialog'] div[role='button']:has-text('Lúc khác'), "
                "div[role='dialog'] button:has-text('OK'), "
                "div[role='dialog'] div[role='button']:has-text('OK'), "
                "div[role='dialog'] div[aria-label*='Đóng'], "
                "div[role='dialog'] div[aria-label*='Close'], "
                "div[role='button']:has-text('Bỏ qua'), "
                "button:has-text('Bỏ qua'), "
                "span:has-text('Bỏ qua'), "
                "div[role='button']:has-text('Lúc khác'), "
                "button:has-text('Lúc khác'), "
                "span:has-text('Lúc khác'), "
                "div[role='button']:has-text('Dismiss'), "
                "button:has-text('Dismiss'), "
                "div[role='button']:has-text('OK'), "
                "button:has-text('OK')"
            ).first
            if await dismiss_btn.is_visible(timeout=1000):
                if log_callback:
                    log_callback("🛡️ [Anti-Block] Đã tự động đóng dialog thông báo/nhớ mật khẩu của Meta!")
                await dismiss_btn.click(force=True)
                await page.wait_for_timeout(1000)
                return True
        except Exception:
            pass
        return False

    async def get_login_status(self, page: Page, ctx: Optional[BrowserContext] = None, timeout_ms: int = 4000) -> FacebookLoginStatus:
        """
        Xác minh trạng thái đăng nhập Facebook phân cấp:
        - LOGGED_IN: Có bằng chứng UI rõ ràng rằng Facebook đã đăng nhập (Avatar, Menu người dùng, Navigation, Composer).
                     Không coi sự tồn tại của cookie c_user hoặc xs là bằng chứng đủ để LOGGED_IN.
        - LOGGED_OUT: Đang ở trang đăng nhập thông thường và không có bằng chứng xác minh bổ sung.
        - NEEDS_VERIFICATION: Facebook hiển thị checkpoint, 2FA, security verification hoặc yêu cầu xác minh danh tính.
        - UNKNOWN: Không đủ bằng chứng để xác định (Trang đang tải dở, hoặc DOM chưa hoàn tất render).
        """
        active_ctx = ctx or getattr(page, "context", None) or self.context

        logged_in_selectors = [
            "svg[aria-label*='Trang cá nhân của bạn']",
            "svg[aria-label*='Your profile']",
            "svg[aria-label*='Trang cá nhân']",
            "div[aria-label*='Trang cá nhân của bạn']",
            "div[aria-label*='Your profile']",
            "div[aria-label*='Trang cá nhân']",
            "div[aria-label*='Tài khoản']",
            "div[aria-label*='Account']",
            "div[aria-label*='Menu Facebook']",
            "input[aria-label*='Tìm kiếm trên Facebook']",
            "input[aria-label*='Search Facebook']",
            "input[placeholder*='Tìm kiếm trên Facebook']",
            "input[placeholder*='Search Facebook']",
            "div[role='feed']",
            "span:has-text('bạn đang nghĩ gì')",
            "span:has-text('ơi, bạn đang')",
            "span:has-text('what\'s on your mind')",
            "span:has-text('Bạn viết gì đi')",
            "span:has-text('Tạo bài viết công khai')",
            "div[role='main'] span:has-text('Viết gì đó...')",
            "div[aria-label*='Tạo bài viết']",
            "div[aria-label*='Create a post']",
        ]

        verification_selectors = [
            "input[name='approvals_code']",
            "input[id='approvals_code']",
            "input[autocomplete='one-time-code']",
            "button#checkpointSubmitButton",
            "button[name='submit[Continue]']",
            "form[action*='checkpoint']",
            "input[name='captcha_response']",
            "#captcha",
            "iframe[src*='arkoselabs']",
            "iframe[src*='captcha']",
        ]

        verification_keywords = [
            "xác thực 2 yếu tố",
            "xác minh danh tính",
            "ứng dụng xác thực",
            "mã gồm 6 chữ số",
            "phê duyệt đăng nhập",
            "two-factor",
            "two-step",
            "authenticator app",
            "security code",
            "approve from another device",
            "tài khoản của bạn đã bị khóa",
            "chúng tôi đã tạm khóa",
            "your account has been locked",
            "hoạt động bất thường",
            "suspicious activity",
            "xác nhận đó là bạn",
            "confirm your identity",
            "nhập mã bảo mật",
            "mã xác thực",
            "gửi mã qua email",
            "gửi mã qua sms",
            "checkpoint"
        ]

        start_t = time.time()
        deadline = start_t + (timeout_ms / 1000.0)

        while time.time() < deadline:
            try:
                await self.dismiss_scraping_warning(page)
            except Exception:
                pass

            cur_u = page.url or ""
            is_verification_url = is_facebook_checkpoint_or_verification_url(cur_u)

            # 1. Kiểm tra bằng chứng xác minh bảo mật (NEEDS_VERIFICATION) ưu tiên cao khi thực sự xuất hiện
            for v_sel in verification_selectors:
                try:
                    v_loc = page.locator(v_sel).first
                    if await v_loc.is_visible(timeout=100):
                        return FacebookLoginStatus.NEEDS_VERIFICATION
                except Exception:
                    pass

            if is_verification_url:
                return FacebookLoginStatus.NEEDS_VERIFICATION

            try:
                body_text = (await page.inner_text("body", timeout=200)).lower()
                if any(kw in body_text for kw in verification_keywords):
                    if is_verification_url:
                        return FacebookLoginStatus.NEEDS_VERIFICATION
                    has_otp_input = await page.locator("input[name='approvals_code'], input[id='approvals_code'], input[autocomplete='one-time-code'], input[inputmode='numeric']").count() > 0
                    if has_otp_input and any(k in body_text for k in ["xác thực", "two-factor", "mã gồm 6", "mã xác thực", "checkpoint"]):
                        return FacebookLoginStatus.NEEDS_VERIFICATION
            except Exception:
                pass

            # 2. Kiểm tra bằng chứng UI đăng nhập thành công (LOGGED_IN)
            # Query parameter cũ (ví dụ ?checkpoint_src=any) không được phủ định UI evidence hợp lệ
            for sel in logged_in_selectors:
                try:
                    loc = page.locator(sel).first
                    if await loc.is_visible(timeout=100):
                        return FacebookLoginStatus.LOGGED_IN
                except Exception:
                    pass

            # 3. Kiểm tra bằng chứng trang đăng nhập thông thường (LOGGED_OUT)
            is_login_url = is_facebook_login_url(cur_u)
            if is_login_url:
                try:
                    has_login_form = await page.locator("input[name='email'], input[id='email']").first.is_visible(timeout=100)
                    if has_login_form:
                        return FacebookLoginStatus.LOGGED_OUT
                except Exception:
                    pass

            await asyncio.sleep(0.3)

        # 4. Phân loại sau khi hết timeout
        cur_u = page.url or ""
        if is_facebook_checkpoint_or_verification_url(cur_u):
            return FacebookLoginStatus.NEEDS_VERIFICATION

        if is_facebook_login_url(cur_u):
            try:
                has_email = await page.locator("input[name='email'], input[id='email']").first.is_visible(timeout=150)
                if has_email:
                    return FacebookLoginStatus.LOGGED_OUT
            except Exception:
                pass

        return FacebookLoginStatus.UNKNOWN

    async def is_truly_logged_in(self, page: Page) -> bool:
        """
        Kiểm tra trạng thái đăng nhập thực tế dựa trên phân tích DOM.
        Chỉ trả về True khi xác định chắc chắn LOGGED_IN.
        Tuyệt đối không coi NEEDS_VERIFICATION hoặc UNKNOWN là đã đăng nhập.
        """
        status = await self.get_login_status(page, timeout_ms=5000)
        return status == FacebookLoginStatus.LOGGED_IN

    async def _verify_logged_in_and_identity(
        self,
        active_ctx: BrowserContext,
        account_id: str,
        fb_page: Page,
        log: Callable[[str], None]
    ) -> bool:
        """
        Xác minh danh tính nghiêm ngặt khi Facebook UI trả về LOGGED_IN (Fail-Closed):
        1. Trích xuất cookies từ đúng browser context. Nếu lỗi -> return False.
        2. Tìm c_user. Nếu thiếu hoặc rỗng -> return False (UNKNOWN).
        3. Xác minh danh tính qua _check_session_identity. Nếu mismatch -> return False (ACCOUNT_MISMATCH).
        4. Lưu session cache: nếu lỗi lưu cache, log warning nhưng vẫn cho phép tiếp tục phiên nếu UID đã khớp.
        """
        # Bước 1: Trích xuất cookie
        c_cks = []
        try:
            c_cks = await active_ctx.cookies("https://www.facebook.com")
        except Exception as ck_err:
            log(f"❌ [{account_id.upper()}] Lỗi trích xuất cookies từ browser context: {ck_err}. Từ chối xác thực.")
            self.account_login_statuses[account_id] = FacebookLoginStatus.UNKNOWN
            return False

        # Bước 2: Tìm c_user
        c_user_val = next((str(c.get("value", "")).strip() for c in c_cks if c.get("name") == "c_user" and c.get("value")), "")
        if not c_user_val:
            log(f"⚠️ [{account_id.upper()}] Facebook UI hiển thị LOGGED_IN nhưng không tìm thấy cookie UID (c_user). Đánh dấu UNKNOWN (Fail-Closed).")
            self.account_login_statuses[account_id] = FacebookLoginStatus.UNKNOWN
            return False

        # Bước 3: Xác minh danh tính UID
        try:
            id_ok = self._check_session_identity(account_id, c_user_val, log)
            if not id_ok:
                log(f"🛑 [{account_id.upper()}] Xác minh danh tính thất bại (UID không khớp hoặc không hợp lệ). Chặn hoàn toàn.")
                self.account_login_statuses[account_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
                return False
        except Exception as id_err:
            log(f"❌ [{account_id.upper()}] Lỗi trong quá trình đối chiếu danh tính: {id_err}. Chặn tự động để an toàn.")
            self.account_login_statuses[account_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
            return False

        # Bước 4: Lưu session cache độc lập
        # ƯU TIÊN dùng _persist_session để lưu TOÀN BỘ cookie (kể cả cookie
        # thiết bị wd/datr/sb/fr của profile hiện tại) + hạn sửa đã chuẩn hoá.
        # Việc chỉ lưu c_cks (cookie theo URL facebook.com) sẽ bỏ mất cookie
        # thiết bị -> phiên suy yếu dần và bị Facebook thu hồi.
        try:
            persisted = await self._persist_session(active_ctx, account_id, log)
            if not persisted:
                log(f"⚠️ [{account_id.upper()}] Không lưu được session cache (thiếu c_user/xs).")
        except Exception as sess_err:
            log(f"⚠️ [{account_id.upper()}] Đã xác minh UID thành công ({c_user_val}), nhưng không thể lưu session cache: {sess_err}. Vẫn duy trì phiên hiện tại.")

        # Đăng nhập thành công -> xoá bộ đếm Login Guard (cho phép thử lại
        # trong tương lai mà không bị chặn oan).
        try:
            reset_login_guard(account_id)
        except Exception as guard_err:
            log(f"⚠️ [{account_id.upper()}] Không reset được Login Guard: {guard_err}")

        await self._show_page_hud(fb_page, f"✅ [{account_id.upper()}] PHIÊN HỢP LỆ (UID: {c_user_val})", "success")
        self.account_login_statuses[account_id] = FacebookLoginStatus.LOGGED_IN
        return True

    async def _try_auto_totp(self, fb_page: Page, account_id: str, log: Callable[[str], None]) -> bool:
        """
        Tự động điền mã 2FA (TOTP 6 số) nếu Facebook yêu cầu.

        VÌ SAO CẦN:
          Facebook mặc định gửi push notification ("Duyệt đăng nhập") thay vì
          mã 6 số. Nếu không chuyển sang "Ứng dụng xác thực" thì phiên chết
          và ta phải đăng nhập tay -> dễ chạm trần Login Guard.

        CHỈ thử secret CỦA CHÍNH nick này (không xoay vòng secret của nick khác):
          xoay vòng chéo gây "Mã không đúng" liên tục, Facebook ghi nhận
          nhiều lần thất bại 2FA -> tăng rủi ro checkpoint.
        """
        from multi_account_manager import get_account_credentials, get_totp_code

        creds = get_account_credentials(account_id) or {}
        secret = (creds.get("two_factor_secret") or "").strip()
        if not secret:
            return False

        code = get_totp_code(secret)
        if not code:
            return False

        # 1. Chuyển từ "duyệt qua điện thoại" sang "Ứng dụng xác thực"
        try:
            try_another = fb_page.locator(
                "a:has-text('Thử cách khác'), button:has-text('Thử cách khác'), "
                "div[role='button']:has-text('Thử cách khác'), "
                "a:has-text('Try another way'), button:has-text('Try another way')"
            ).first
            if await try_another.is_visible(timeout=2000):
                await try_another.click()
                await fb_page.wait_for_timeout(1500)
                for sel in (
                    "div[role='radio']:has-text('Ứng dụng xác thực')",
                    "label:has-text('Ứng dụng xác thực')",
                    "div[role='radio']:has-text('Authentication app')",
                    "label:has-text('Authentication app')",
                ):
                    opt = fb_page.locator(sel).first
                    if await opt.is_visible(timeout=1500):
                        await opt.click()
                        await fb_page.wait_for_timeout(1000)
                        break
                cont = fb_page.locator(
                    "button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục'), "
                    "button:has-text('Continue'), div[role='button']:has-text('Continue')"
                ).first
                if await cont.is_visible(timeout=1500):
                    await cont.click()
                    await fb_page.wait_for_timeout(1500)
        except Exception:
            pass

        # 2. Tìm ô nhập mã (loại trừ ô email/password)
        exclude = (
            ":not([name*='email' i]):not([id*='email' i])"
            ":not([name*='user' i]):not([id*='user' i])"
            ":not([name*='pass' i]):not([id*='pass' i])"
            ":not([autocomplete='username']):not([autocomplete='current-password'])"
        )
        selector = (
            "input[name='approvals_code'], input[id='approvals_code'], "
            "input[autocomplete='one-time-code'], "
            "input[inputmode='numeric'], input[type='tel'], input[type='number'], "
            "input[type='text']" + exclude
        )
        loc = fb_page.locator(selector).first
        try:
            await loc.wait_for(state="visible", timeout=6000)
        except Exception:
            return False

        try:
            cur = (await loc.input_value() or "").strip()
            if "@" in cur:
                return False
        except Exception:
            pass

        try:
            await loc.click()
        except Exception:
            pass
        try:
            await loc.fill("")
            await loc.fill(code)
        except Exception:
            return False
        await fb_page.wait_for_timeout(600)

        submit = fb_page.locator(
            "button#checkpointSubmitButton, input[type='submit'], button[type='submit'], "
            "button:has-text('Tiếp tục'), div[role='button']:has-text('Tiếp tục'), "
            "button:has-text('Continue'), div[role='button']:has-text('Continue')"
        ).first
        try:
            if await submit.is_visible(timeout=1500):
                await submit.click(force=True)
            else:
                await loc.press("Enter")
        except Exception:
            try:
                await loc.press("Enter")
            except Exception:
                pass

        log(f"🔐 [{account_id.upper()}] Đã tự động gửi mã 2FA (TOTP).")
        return True

    async def ensure_facebook_logged_in(
        self,
        fb_page: Page,
        group_url: Optional[str] = None,
        account_id: str = "nick1",
        ctx: Optional[BrowserContext] = None,
        log_callback: Optional[Callable[[str], None]] = None,
        is_retry: bool = False
    ) -> bool:
        """
        Kiểm tra và đảm bảo phiên đăng nhập Facebook hợp lệ:
        1. Phân biệt rõ ràng LOGGED_IN, LOGGED_OUT, NEEDS_VERIFICATION và UNKNOWN.
        2. Khi gặp NEEDS_VERIFICATION: dừng tự động, không submit form, không xóa profile hay cookie.
        3. Không tự động điều hướng sang facebook.com/login khi trạng thái còn UNKNOWN.
        4. Có timeout chờ trang tải ổn định trước khi đưa ra kết luận.
        5. Chỉ yêu cầu đăng nhập khi thực sự xác định chưa đăng nhập (LOGGED_OUT).
        6. Tuân thủ tuyệt đối: Không dùng cơ chế tự động vượt CAPTCHA / 2FA.
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        active_ctx = ctx or getattr(fb_page, "context", None) or self.context
        if not active_ctx:
            log("⚠️ Không có context trình duyệt hợp lệ để kiểm tra đăng nhập Facebook.")
            return False

        # CIRCUIT BREAKER (đánh giá trạng thái tài khoản trong accounts_config.json).
        # KHÔNG chặn ở đầu hàm: người dùng có thể đã xác minh thủ công xong
        # trên trình duyệt -> phải cho phép phiên đó đi tiếp. Chỉ chặn khi
        # định gửi form login tự động (xem bước Bảo vệ Login Guard bên dưới).
        _acc_entry = None
        _acc_status = ""
        try:
            from multi_account_manager import load_accounts_config
            _acc_entry = next((a for a in load_accounts_config() if a.get("id") == account_id), None)
            _acc_status = str((_acc_entry or {}).get("status") or "").strip().upper()
        except Exception as cb_err:
            log(f"⚠️ [{account_id.upper()}] Không kiểm tra được Circuit Breaker: {cb_err}")

        # Bước 1: Thăm dò trạng thái hiện tại (timeout 4s)
        status = await self.get_login_status(fb_page, ctx=active_ctx, timeout_ms=4000)
        self.account_login_statuses[account_id] = status

        if status == FacebookLoginStatus.LOGGED_IN:
            return await self._verify_logged_in_and_identity(active_ctx, account_id, fb_page, log)

        # Bước 2: Xử lý trạng thái NEEDS_VERIFICATION (Checkpoint / 2FA / Xác minh bảo mật)
        if status == FacebookLoginStatus.NEEDS_VERIFICATION:
            log(f"🛑 [{account_id.upper()}] [CHECKPOINT DETECTED] Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint / Xác minh danh tính).")
            log(f"👉 Trạng thái: NEEDS_VERIFICATION. Dừng tự động hoàn toàn để bảo vệ tài khoản.")
            log(f"⚠️ Giữ nguyên Profile và Cookie cache, không tự động điền form, không thử lại TOTP.")
            await self._show_page_hud(fb_page, f"🛑 [{account_id.upper()}] CẦN XÁC MINH BẢO MẬT (NEEDS_VERIFICATION)", "warning")
            update_tracker(
                status_text=f"🛑 [{account_id.upper()}] CẦN XÁC MINH THỦ CÔNG (NEEDS_VERIFICATION)",
                location=f"🛑 {account_id.upper()} ➔ NEEDS_VERIFICATION",
                action_detail=f"Tài khoản {account_id.upper()} đang yêu cầu xác minh bảo mật (2FA / Checkpoint). Vui lòng xác minh thủ công."
            )
            try:
                from telegram_notifier import notify_account_logged_out
                notify_account_logged_out(account_id, "Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint)")
            except Exception:
                pass
            return False

        # Bước 3: Xử lý trạng thái UNKNOWN (trang đang tải dở hoặc có cookie nhưng chưa render Avatar)
        if status == FacebookLoginStatus.UNKNOWN:
            log(f"⏳ [{account_id.upper()}] Trạng thái phiên chưa rõ ràng (UNKNOWN - đang tải). Chờ DOM ổn định...")
            await fb_page.wait_for_timeout(2500)
            await self.dismiss_scraping_warning(fb_page, log_callback=log)

            status = await self.get_login_status(fb_page, ctx=active_ctx, timeout_ms=3000)
            self.account_login_statuses[account_id] = status
            if status == FacebookLoginStatus.LOGGED_IN:
                return await self._verify_logged_in_and_identity(active_ctx, account_id, fb_page, log)
            elif status == FacebookLoginStatus.NEEDS_VERIFICATION:
                log(f"🛑 [{account_id.upper()}] Phát hiện yêu cầu xác minh bảo mật (NEEDS_VERIFICATION). Dừng tự động.")
                update_tracker(
                    status_text=f"🛑 [{account_id.upper()}] CẦN XÁC MINH THỦ CÔNG (NEEDS_VERIFICATION)",
                    location=f"🛑 {account_id.upper()} ➔ NEEDS_VERIFICATION",
                    action_detail=f"Tài khoản {account_id.upper()} đang yêu cầu xác minh bảo mật. Vui lòng xác minh thủ công."
                )
                try:
                    from telegram_notifier import notify_account_logged_out
                    notify_account_logged_out(account_id, "Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint)")
                except Exception:
                    pass
                return False
            elif status == FacebookLoginStatus.LOGGED_OUT:
                log(f"ℹ️ [{account_id.upper()}] Sau thời gian chờ, xác định rõ trạng thái là LOGGED_OUT. Chuyển sang luồng đăng nhập.")
            else:
                # Vẫn là UNKNOWN hoặc trạng thái bất thường -> DỪNG NGAY LẬP TỨC (Fail-Closed)
                log(f"⚠️ [{account_id.upper()}] Trạng thái phiên vẫn là UNKNOWN sau thời gian chờ. Dừng tự động để bảo vệ tài khoản, KHÔNG mở login form.")
                self.account_login_statuses[account_id] = FacebookLoginStatus.UNKNOWN
                return False

        # Bước 4: CHỈ KHI THỰC SỰ XÁC ĐỊNH CHƯA ĐĂNG NHẬP (LOGGED_OUT):
        if status != FacebookLoginStatus.LOGGED_OUT:
            log(f"🛑 [{account_id.upper()}] Trạng thái là {status.name if hasattr(status, 'name') else status} (không phải LOGGED_OUT). Từ chối mở form login.")
            return False

        # Bước 4b: THỬ KHÔI PHỤC PHIÊN TỪ CACHE trước khi điền form login.
        # Đây là bước quan trọng nhất để tài khoản KHÔNG bị out: nếu profile
        # trên VPS không có cookie nhưng cache còn phiên hợp lệ, nạp lại
        # cookie ĐỊNH DANH PHIÊN (c_user/xs) thay vì gửi form -> tránh
        # checkpoint, tránh Arkose, tránh đốt login attempt.
        try:
            _ctx_cookies = await active_ctx.cookies("https://www.facebook.com")
            _has_cu = any(c.get("name") == "c_user" and c.get("value") for c in _ctx_cookies)
        except Exception:
            _has_cu = False
        if not _has_cu:
            log(f"♻️ [{account_id.upper()}] Profile chưa có phiên - thử khôi phục từ session_cache...")
            try:
                if await self._restore_session(active_ctx, account_id, log):
                    log(f"♻️ [{account_id.upper()}] Đã khôi phục phiên từ cache. Kiểm tra lại trạng thái...")
                    status = await self.get_login_status(fb_page, ctx=active_ctx, timeout_ms=6000)
                    self.account_login_statuses[account_id] = status
                    if status == FacebookLoginStatus.LOGGED_IN:
                        return await self._verify_logged_in_and_identity(active_ctx, account_id, fb_page, log)
                    if status == FacebookLoginStatus.NEEDS_VERIFICATION:
                        log(f"🛑 [{account_id.upper()}] Cần xác minh bảo mật sau khi khôi phục phiên. Dừng tự động.")
                        return False
            except Exception as restore_err:
                log(f"⚠️ [{account_id.upper()}] Không khôi phục được phiên từ cache: {restore_err}")

        # Trên môi trường Linux VPS không có DISPLAY và không có Proxy dân cư:
        # Tuyệt đối KHÔNG cố mở form đăng nhập từ IP Datacenter vì Meta 100% chặn bằng Arkose CAPTCHA
        is_linux_vps = sys.platform != "darwin" and not os.environ.get("DISPLAY")
        if is_linux_vps and not get_proxy_options(account_id):
            log(f"⚠️ [{account_id.upper()}] Phiên cookie chưa sẵn sàng trên VPS. Bỏ qua form login để né Arkose CAPTCHA.")
            log(f"🔄 Hệ thống tự động chuyển giao cho nick dự phòng để tiếp tục chiến dịch!")
            try:
                from telegram_notifier import notify_account_logged_out
                notify_account_logged_out(account_id, "Phiên cookie đã hết hạn / bị đăng xuất trên VPS (LOGGED_OUT)")
            except Exception:
                pass
            return False

        target_dest = group_url or "https://www.facebook.com/"
        cur_u = fb_page.url or ""
        log(f"🔑 [{account_id.upper()}] Xác định chưa đăng nhập Facebook. Đang mở trang đăng nhập...")

        if not (is_facebook_login_url(cur_u) or is_facebook_checkpoint_or_verification_url(cur_u)):
            try:
                await fb_page.goto("https://www.facebook.com/login", wait_until="domcontentloaded", timeout=20000)
                await fb_page.wait_for_timeout(2000)
            except Exception:
                pass

        # Kiểm tra nếu trang yêu cầu CAPTCHA / xác minh bảo mật của Facebook
        content_low = ""
        try:
            content_low = (await fb_page.content()).lower()
        except Exception:
            pass

        if any(w in content_low for w in ["captcha", "arkoselabs", "matchkey", "không phải là người máy"]):
            log(f"🛑 [{account_id.upper()}] Facebook yêu cầu CAPTCHA / Xác minh bảo mật.")
            log(f"👉 Vui lòng thao tác thủ công trong cửa sổ trình duyệt (KHÔNG tự động bypass).")
            try:
                from telegram_notifier import notify_account_logged_out
                notify_account_logged_out(account_id, "Facebook yêu cầu giải CAPTCHA thủ công")
            except Exception:
                pass
            await self._show_page_hud(fb_page, f"🛑 [{account_id.upper()}] VUI LÒNG GIẢI CAPTCHA THỦ CÔNG", "warning")
            # Chờ người dùng tự thao tác
            start_wait = time.time()
            while time.time() - start_wait < 45.0:
                await asyncio.sleep(2)
                if await self.is_truly_logged_in(fb_page):
                    log(f"🎉 [{account_id.upper()}] Đã hoàn tất đăng nhập sau giải CAPTCHA!")
                    return await self._verify_logged_in_and_identity(active_ctx, account_id, fb_page, log)
            return False

        # Điền form cơ bản nếu có cấu hình tài khoản & mật khẩu
        from multi_account_manager import get_account_credentials
        creds = get_account_credentials(account_id) or {}
        fb_acc = (creds.get("fb_account") or "").strip()
        fb_pwd = (creds.get("fb_password") or "").strip()

        if fb_acc and fb_pwd:
            # CIRCUIT BREAKER: tài khoản đang ở trạng thái NEEDS_CHECK
            # (checkpoint / UID lệch) -> TUYỆT ĐỐI không tự ý gửi form login.
            # Người dùng vẫn có thể xác minh thủ công trên cửa sổ trình duyệt.
            if _acc_entry and (_acc_entry.get("status") == "NEEDS_CHECK" or _acc_status == "NEEDS_CHECK"):
                log(f"🛑 [CIRCUIT BREAKER] {account_id.upper()} đang ở trạng thái 'NEEDS_CHECK'. "
                    f"Dừng tự động gửi form login để bảo vệ tài khoản.")
                self.account_login_statuses[account_id] = FacebookLoginStatus.NEEDS_VERIFICATION
                return False

            # BẢO VỆ: kiểm tra Login Guard TRƯỚC khi gửi form.
            # Thiếu bước này -> mỗi vòng lặp slot đều gửi form -> nhanh chóng
            # chạm trần 8 lần/24h của Meta -> checkpoint/tài khoản bị khoá.
            try:
                from session_manager import can_attempt_login
                allowed, guard_reason = can_attempt_login(account_id)
                if not allowed:
                    log(f"🛑 [{account_id.upper()}] Login Guard chặn: {guard_reason}")
                    self.account_login_statuses[account_id] = FacebookLoginStatus.UNKNOWN
                    return False
            except Exception as guard_err:
                log(f"⚠️ [{account_id.upper()}] Không kiểm tra được Login Guard: {guard_err}")

            try:
                email_inp = fb_page.locator("input[id='email'], input[name='email']").first
                pwd_inp = fb_page.locator("input[type='password'], input[name='pass'], input[id='pass']").first
                if await email_inp.is_visible(timeout=1000) and await pwd_inp.is_visible(timeout=1000):
                    log(f"🔑 [{account_id.upper()}] Tự động điền tài khoản...")
                    await email_inp.fill(fb_acc)
                    await fb_page.wait_for_timeout(300)
                    await pwd_inp.fill(fb_pwd)
                    await fb_page.wait_for_timeout(300)
                    # Chỉ đếm 1 lần, ngay TRƯỚC khi gửi form.
                    record_login_attempt(account_id)
                    login_btn = fb_page.locator("button[name='login'], button:has-text('Đăng nhập'), button:has-text('Log In')").first
                    if await login_btn.is_visible(timeout=1000):
                        await login_btn.click()
                    else:
                        await pwd_inp.press("Enter")
                    await fb_page.wait_for_timeout(4000)

                    # Tự động điền mã 2FA (TOTP) nếu Facebook yêu cầu
                    await self._try_auto_totp(fb_page, account_id, log)
            except Exception as e:
                log(f"⚠️ [{account_id.upper()}] Lỗi điền form đăng nhập: {e}")

        # Chờ đăng nhập (tối đa 45 giây) - thông báo người dùng nhập 2FA thủ công nếu có
        start_wait = time.time()
        notified_2fa = False
        while time.time() - start_wait < 45.0:
            if await self.is_truly_logged_in(fb_page):
                log(f"🎉 [{account_id.upper()}] Đã xác nhận đăng nhập thành công qua form!")
                id_ok = await self._verify_logged_in_and_identity(active_ctx, account_id, fb_page, log)
                if not id_ok:
                    return False

                if target_dest and not is_facebook_login_url(target_dest) and not is_facebook_checkpoint_or_verification_url(target_dest) and fb_page.url != target_dest:
                    try:
                        await fb_page.goto(target_dest, wait_until="domcontentloaded", timeout=25000)
                        await fb_page.wait_for_timeout(1500)
                    except Exception:
                        pass
                return True

            # Kiểm tra nếu ở màn hình 2FA
            cur_u = fb_page.url or ""
            if is_facebook_checkpoint_or_verification_url(cur_u) and not notified_2fa:
                notified_2fa = True
                log(f"🔑 [{account_id.upper()}] Facebook yêu cầu mã 2FA. Vui lòng nhập mã xác thực trên màn hình...")
                await self._show_page_hud(fb_page, f"🔑 [{account_id.upper()}] VUI LÒNG NHẬP MÃ 2FA TRÊN MÀN HÌNH", "warning")

            await asyncio.sleep(2)

        log(f"🛑 [{account_id.upper()}] Chưa hoàn tất đăng nhập sau 45 giây.")
        await self._show_page_hud(fb_page, f"🛑 [{account_id.upper()}] CHƯA HOÀN TẤT ĐĂNG NHẬP", "error")
        return False

    async def open_facebook_login_window(self, log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """Mở cửa sổ Facebook một lần duy nhất để người dùng đăng nhập tài khoản cá nhân"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        log("🌐 Đang chuẩn bị mở cửa sổ Facebook để bạn đăng nhập...")
        clean_singleton_lock(CHROME_USER_DATA_DIR)

        p = None
        ctx = None
        logged_in = False
        try:
            p = await async_playwright().start()
            login_kwargs = {
                "user_data_dir": CHROME_USER_DATA_DIR,
                "channel": "chrome",
                "headless": False if (sys.platform == "darwin" or os.environ.get("DISPLAY")) else True,
                "permissions": ["clipboard-read", "clipboard-write"],
                "ignore_default_args": ["--enable-automation"],
                "args": COMMON_CHROME_ARGS
            }
            try:
                ctx = await p.chromium.launch_persistent_context(**login_kwargs)
            except Exception as ex:
                if "SingletonLock" in str(ex):
                    clean_singleton_lock(CHROME_USER_DATA_DIR)
                    await asyncio.sleep(1)
                    ctx = await p.chromium.launch_persistent_context(**login_kwargs)
                elif "distribution 'chrome' is not found" in str(ex) or "Executable doesn't exist" in str(ex):
                    login_kwargs.pop("channel", None)
                    ctx = await p.chromium.launch_persistent_context(**login_kwargs)
                else:
                    raise ex

            try:
                await ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
            except Exception:
                pass

            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("https://www.facebook.com/login")
            
            # Tự động điền tài khoản & mật khẩu nếu đã lưu
            from district_helper import load_app_config
            cfg = load_app_config()
            fb_acc = (cfg.get("fb_account") or "").strip()
            fb_pwd = (cfg.get("fb_password") or "").strip()

            if fb_acc:
                try:
                    await page.wait_for_timeout(1000)
                    email_el = page.locator("input[name='email'], input[id='email']").first
                    if await email_el.is_visible(timeout=2000):
                        await email_el.fill(fb_acc)
                    pwd_el = page.locator("input[name='pass'], input[id='pass']").first
                    if await pwd_el.is_visible(timeout=2000):
                        await pwd_el.fill(fb_pwd)
                        if fb_pwd:
                            await page.wait_for_timeout(500)
                            await pwd_el.press("Enter")
                except Exception:
                    pass

            log("👉 Cửa sổ Facebook đã mở và tự động điền thông tin đăng nhập.")
            log("👉 Nếu xuất hiện ô 'Tôi không phải là người máy' (reCAPTCHA) hoặc mã 2FA, bạn chỉ cần bấm xác minh 1 lần duy nhất!")

            # Đợi cho tới khi người dùng đăng nhập xong (tối đa 300 giây)
            for _ in range(150):
                await page.wait_for_timeout(2000)
                try:
                    st = await self.get_login_status(page, timeout_ms=500)
                    if st == FacebookLoginStatus.LOGGED_IN:
                        log("🎉 ĐĂNG NHẬP FACEBOOK THÀNH CÔNG! Trình duyệt sẽ tự lưu phiên và đóng cửa sổ này.")
                        update_tracker(
                            is_running=False,
                            location="Sẵn sàng",
                            need_fb_login=False,
                            action_detail="✅ Đã đăng nhập Facebook thành công! Bạn có thể bắt đầu chạy chiến dịch."
                        )
                        logged_in = True
                        self.account_login_statuses[self.account_id] = FacebookLoginStatus.LOGGED_IN
                        await page.wait_for_timeout(3000)
                        break
                except Exception:
                    pass
        except Exception as e:
            log(f"❌ Lỗi khi mở cửa sổ đăng nhập: {e}")
        finally:
            if ctx:
                try:
                    await ctx.close()
                except Exception:
                    pass
            if p:
                try:
                    await p.stop()
                except Exception:
                    pass
            clean_singleton_lock(CHROME_USER_DATA_DIR)

        return logged_in

    async def disconnect(self):
        """Ngắt kết nối an toàn"""
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception:
            pass
        finally:
            self.context = None
            self.browser = None
            self.playwright = None
            cur_acc = getattr(self, "account_id", "nick1") or "nick1"
            clean_singleton_lock_for_dir(get_account_profile_path(cur_acc))

    async def ensure_logged_in(self, page: Page, log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """
        Kiểm tra đăng nhập:
        Nếu xuất hiện màn hình đăng nhập tyrahome.win/login:
        -> Tự động điền Email + Mật khẩu đã lưu và bấm Đăng nhập!
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        # Kiểm tra nhanh: Nếu URL đã ở /ops/assistant và không có login -> ĐÃ ĐĂNG NHẬP SẴN (siêu tốc <1ms)
        curr_url = page.url.lower()
        if "/ops/assistant" in curr_url and "login" not in curr_url:
            return True

        await page.wait_for_timeout(400)
        curr_url = page.url.lower()
        is_login_page = "login" in curr_url or await page.locator("input[type='password']").count() > 0

        if is_login_page:
            log("🔑 Phát hiện màn hình đăng nhập Tyrahome!")
            cfg = load_app_config()
            email = cfg.get("tyra_email", "").strip()
            password = cfg.get("tyra_password", "").strip()

            if email and password:
                log(f"✍️ Đang tự động điền Email: {email} và Mật khẩu...")
                try:
                    email_input = page.locator("input[type='email'], input[placeholder*='@tyrahome.vn'], input[name='email'], input[type='text']").first
                    await email_input.fill(email)

                    pass_input = page.locator("input[type='password']").first
                    await pass_input.fill(password)

                    log("🚀 Bấm nút 'Đăng nhập'...")
                    login_btn = page.locator("button:has-text('Đăng nhập')").first
                    await login_btn.click()

                    await page.wait_for_timeout(3000)

                    # Kiểm tra xem đã vào được chưa
                    if "login" not in page.url:
                        log("🎉 TỰ ĐỘNG ĐĂNG NHẬP TYRAHOME THÀNH CÔNG!")
                        if "/ops/assistant" not in page.url:
                            await page.goto("https://tyrahome.win/ops/assistant", wait_until="domcontentloaded")
                        return True
                except Exception as ex:
                    log(f"⚠️ Lỗi khi tự động điền form đăng nhập: {ex}")

            # Nếu chưa có cấu hình hoặc điền bị lỗi
            log("👉 Vui lòng đăng nhập trên cửa sổ Chrome (hoặc lưu tài khoản trên Giao diện Tool để tự động).")
            for _ in range(60):
                await page.wait_for_timeout(2000)
                if "login" not in page.url and await page.locator("text=Trợ lý Facebook").count() > 0:
                    log("🎉 Đăng nhập Tyrahome thành công!")
                    return True

            log("❌ Hết thời gian chờ đăng nhập.")
            return False

        return True

    async def get_or_open_tyra_page(self, log_callback: Optional[Callable[[str], None]] = None) -> Page:
        """Tìm tab Tyrahome đang mở hoặc mở tab mới thẳng vào trang Trợ lý Facebook"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        if not self.context:
            raise RuntimeError("Chưa kết nối tới trình duyệt Chrome.")

        # 1. Tận dụng tab Tyrahome đã mở sẵn còn sống (siêu nhanh <1ms)
        if self.tyra_page and not self.tyra_page.is_closed():
            try:
                await self.tyra_page.bring_to_front()
                if "/ops/assistant" not in self.tyra_page.url and "login" not in self.tyra_page.url:
                    await self.tyra_page.goto("https://tyrahome.win/ops/assistant", wait_until="domcontentloaded")
                return self.tyra_page
            except Exception:
                self.tyra_page = None

        # 2. Tìm trong các tab hiện có
        for p in self.context.pages:
            if "tyrahome.win" in p.url and not p.is_closed():
                self.tyra_page = p
                await p.bring_to_front()
                if "/ops/assistant" not in p.url and "login" not in p.url:
                    log("🌐 Đang chuyển sang trang Trợ lý Facebook...")
                    await p.goto("https://tyrahome.win/ops/assistant", wait_until="domcontentloaded")
                await self.ensure_logged_in(p, log_callback=log)
                return p

        # 3. Mở tab mới
        log("🌐 Đang kết nối trang Tyrahome: https://tyrahome.win/ops/assistant ...")
        page = await self.context.new_page()
        self.tyra_page = page
        try:
            await page.goto("https://tyrahome.win/ops/assistant", wait_until="domcontentloaded", timeout=15000)
        except Exception as net_err:
            log(f"⚠️ Không thể kết nối Tyrahome ({net_err}). Tiếp tục chế độ Kho Mẫu Local độc lập!")
            try:
                await page.close()
            except Exception:
                pass
            self.tyra_page = None
            return None
        await self.ensure_logged_in(page, log_callback=log)
        return page

    async def fetch_saved_templates_from_tyra(self, log_callback: Optional[Callable[[str], None]] = None) -> List[dict]:
        """Lấy danh sách các mẫu bài viết đã lưu sẵn trên Tyrahome"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        tyra_page = await self.get_or_open_tyra_page(log_callback=log)
        await tyra_page.wait_for_timeout(2000)

        if not await self.ensure_logged_in(tyra_page, log_callback=log):
            return []

        log("📂 Đang mở danh sách Mẫu nội dung đã lưu trên Tyrahome...")
        try:
            dialog = tyra_page.locator("[role='dialog']").first
            if not await dialog.is_visible():
                btn_mau = tyra_page.locator("button:has-text('Mẫu nội dung')").first
                if await btn_mau.is_visible():
                    await btn_mau.click()
                    await tyra_page.wait_for_timeout(1500)

            dialog = tyra_page.locator("[role='dialog']").first
            templates = []
            if await dialog.is_visible():
                lis = dialog.locator("li")
                count = await lis.count()
                for i in range(count):
                    li = lis.nth(i)
                    t_el = li.locator(".font-medium").first
                    title = (await t_el.inner_text()).strip() if await t_el.count() > 0 else ""
                    i_el = li.locator(".text-xs").first
                    info = (await i_el.inner_text()).strip() if await i_el.count() > 0 else ""
                    p_el = li.locator("p").first
                    desc = (await p_el.inner_text()).strip() if await p_el.count() > 0 else ""
                    if title and not any(t["name"] == title for t in templates):
                        templates.append({
                            "name": title,
                            "info": info,
                            "full_text": f"{title}\n{info}\n{desc}"
                        })

                # Đóng dialog sau khi đọc xong
                close_btn = dialog.locator("button[data-slot='dialog-close'], button:has-text('Close'), button svg.lucide-x").first
                if await close_btn.is_visible():
                    await close_btn.click()

            log(f"✅ Đã tìm thấy {len(templates)} mẫu đã lưu sẵn trên Tyrahome!")
            return templates
        except Exception as e:
            log(f"⚠️ Lỗi khi đọc danh sách mẫu: {e}")
            return []

    async def select_template_on_tyra(self, template_name: str, log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """Chọn một mẫu đã lưu sẵn trên giao diện Tyrahome"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        tyra_page = await self.get_or_open_tyra_page(log_callback=log)
        if not tyra_page or tyra_page.is_closed():
            log("⚠️ Không thể mở trang Tyrahome. Bỏ qua chọn mẫu trên web.")
            return False
        await tyra_page.wait_for_timeout(1500)

        if not await self.ensure_logged_in(tyra_page, log_callback=log):
            return False

        clean_target = template_name.strip()
        log(f"🔍 Đang chọn mẫu: '{clean_target}' trên Tyrahome...")
        try:
            # 1. Kiểm tra xem mẫu này đã được kích hoạt sẵn trên nút ngoài chưa
            btn_active = tyra_page.locator(f"button:has-text('{clean_target}')").first
            if await btn_active.is_visible():
                log(f"✅ Mẫu '{clean_target}' đã được kích hoạt sẵn trên Tyrahome!")
                return True

            # 2. Mở dialog danh sách mẫu
            btn_mau = tyra_page.locator("button:has-text('Mẫu nội dung')").first
            if await btn_mau.is_visible():
                await btn_mau.click()
                await tyra_page.wait_for_timeout(1500)

            dialog = tyra_page.locator("[role='dialog']").first
            if await dialog.is_visible():
                # Tìm thẻ li chứa tên mẫu
                target_li = dialog.locator(f"li:has-text('{clean_target}')").first
                if await target_li.is_visible():
                    await target_li.click()
                    await tyra_page.wait_for_timeout(1500)
                    log(f"✅ Đã kích hoạt mẫu '{clean_target}' thành công!")
                else:
                    # Thử so khớp tiêu đề không dấu hoặc chứa một phần
                    lis = dialog.locator("li")
                    matched = False
                    for idx in range(await lis.count()):
                        li = lis.nth(idx)
                        title_el = li.locator(".font-medium").first
                        if await title_el.count() > 0:
                            t_title = (await title_el.inner_text()).strip()
                            if clean_target.lower() in t_title.lower() or t_title.lower() in clean_target.lower():
                                await li.click()
                                await tyra_page.wait_for_timeout(1500)
                                log(f"✅ Đã kích hoạt mẫu '{t_title}' thành công!")
                                matched = True
                                break
                    if not matched:
                        log(f"⚠️ Không tìm thấy mẫu '{clean_target}' trong danh sách Tyrahome.")
                        close_btn = dialog.locator("button[data-slot='dialog-close'], button:has-text('Close'), button svg.lucide-x").first
                        if await close_btn.is_visible():
                            await close_btn.click()
                        return False

                # Đóng dialog nếu còn mở
                close_btn = dialog.locator("button[data-slot='dialog-close'], button:has-text('Close'), button svg.lucide-x").first
                if await close_btn.is_visible():
                    await close_btn.click()
                return True
            return False
        except Exception as e:
            log(f"❌ Lỗi khi chọn mẫu: {e}")
            return False

    async def scan_facebook_group_members(self, log_callback: Optional[Callable[[str], None]] = None) -> List[dict]:
        """Quét số lượng thành viên thực tế từ Facebook cho toàn bộ nhóm và sắp xếp từ đông nhất xuống ít nhất"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        groups = load_groups_cache()
        if not groups:
            log("⚠️ Chưa có danh sách nhóm để quét thành viên.")
            return []

        log(f"🚀 Bắt đầu quét số lượng thành viên Facebook cho {len(groups)} nhóm (chạy song song 4 luồng)...")
        sem = asyncio.Semaphore(4)

        async def fetch_single_member(g):
            url = g.get("url", "")
            if not url or "facebook.com" not in url:
                return g
            async with sem:
                try:
                    p = await self.context.new_page()
                    await p.goto(url, wait_until="domcontentloaded", timeout=25000)
                    await p.wait_for_timeout(2500)
                    content = await p.content()
                    m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", content, re.IGNORECASE)
                    raw_text = m.group(1) if m else ""
                    cnt, formatted = parse_member_count(raw_text)
                    g["members_count"] = cnt
                    g["members_text"] = formatted
                    log(f"👥 {g.get('name')[:35]} ➔ {formatted} ({cnt:,} TV)")
                except Exception as e:
                    log(f"⚠️ Lỗi quét thành viên nhóm {g.get('name')[:25]}: {e}")
                finally:
                    try:
                        await p.close()
                    except Exception:
                        pass
            return g

        tasks = [fetch_single_member(g) for g in groups]
        updated = await asyncio.gather(*tasks)
        save_groups_cache(updated)
        log(f"✅ Đã cập nhật xong thành viên cho {len(updated)} nhóm! Top 10 nhóm đông nhất đã được xếp lên đầu.")
        return updated

    async def fetch_groups_from_tyra(self, update_members: bool = False, log_callback: Optional[Callable[[str], None]] = None) -> List[dict]:
        """Quét toàn bộ danh sách nhóm trên Tyrahome, liên kết URL Facebook và tự động nhận diện quận"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        tyra_page = await self.get_or_open_tyra_page(log_callback=log)
        await tyra_page.wait_for_timeout(2000)

        if not await self.ensure_logged_in(tyra_page, log_callback=log):
            return []

        log("🔍 Đang đọc danh sách nhóm trên Tyrahome...")
        buttons = tyra_page.locator("button:has-text('Sao chép & mở nhóm')")
        count = await buttons.count()

        detail_map = {}
        try:
            content = await tyra_page.content()
            clean = content.replace('\\"', '"').replace('\\\\', '\\')
            matches = re.findall(r'\{"id":"([^"]+)","group_key":"([^"]+)","name":"([^"]+)","url":"([^"]+)"(?:,"fb_id":"([^"]+)"|)', clean)
            for idx, m in enumerate(matches):
                gid, gkey, gname, gurl, gfb_id = m
                detail_map[idx] = {
                    "id": gid,
                    "key": gkey,
                    "name": gname,
                    "url": gurl,
                    "fb_id": gfb_id
                }
        except Exception as e:
            log(f"⚠️ Không đọc được RSC metadata: {e}")

        cached_list = load_groups_cache()
        cached_by_url = {g.get("url"): g for g in cached_list if g.get("url")}
        cached_by_name = {g.get("name"): g for g in cached_list if g.get("name")}

        groups_data = []
        for i in range(count):
            btn = buttons.nth(i)
            dt = detail_map.get(i, {})
            name = dt.get("name")
            if not name:
                try:
                    card = btn.locator("xpath=./ancestor::div[2]")
                    text = await card.inner_text()
                    lines = [l.strip() for l in text.split("\n") if l.strip()]
                    content_lines = [l for l in lines if len(l) > 2 and l not in ["Đổi nội dung", "Sao chép & mở nhóm"]]
                    name = content_lines[0] if content_lines else f"Nhóm #{i+1}"
                except Exception:
                    name = f"Nhóm #{i+1}"

            url = dt.get("url", "")
            fb_id = dt.get("fb_id", "")
            key = dt.get("key", "")

            cached_g = cached_by_url.get(url) or cached_by_name.get(name) or {}
            members_count = cached_g.get("members_count", 0)
            members_text = cached_g.get("members_text", "Chưa rõ")

            detected = identify_districts(name)
            groups_data.append({
                "index": i,
                "name": name,
                "url": url,
                "fb_id": fb_id,
                "key": key,
                "is_mandatory": False,
                "districts": detected,
                "members_count": members_count,
                "members_text": members_text
            })

        save_groups_cache(groups_data)
        log(f"✅ Đã quét và đồng bộ thành công {len(groups_data)} nhóm từ Tyrahome!")

        # TỰ ĐỘNG QUÉT SỐ LƯỢNG THÀNH VIÊN CHO CÁC NHÓM MỚI CHƯA CÓ DỮ LIỆU
        missing_members = [g for g in groups_data if g.get("members_count", 0) <= 0 and g.get("url")]
        if missing_members and not update_members:
            log(f"🔍 Phát hiện {len(missing_members)} nhóm mới chưa có số liệu. Đang tự động quét thành viên Facebook (4 luồng)...")
            sem = asyncio.Semaphore(4)

            async def fetch_single_missing(g):
                u = g.get("url", "")
                if not u:
                    return g
                async with sem:
                    try:
                        p = await self.context.new_page()
                        await p.goto(u, wait_until="domcontentloaded", timeout=20000)
                        await p.wait_for_timeout(2500)
                        cntent = await p.content()
                        m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", cntent, re.IGNORECASE)
                        raw_text = m.group(1) if m else ""
                        cnt, formatted = parse_member_count(raw_text)
                        g["members_count"] = cnt
                        g["members_text"] = formatted
                        log(f"👥 Nhóm mới: {g.get('name')[:30]} ➔ {formatted} ({cnt:,} TV)")
                    except Exception as e:
                        log(f"⚠️ Không đọc được thành viên nhóm mới {g.get('name')[:25]}: {e}")
                    finally:
                        try:
                            await p.close()
                        except Exception:
                            pass
                return g

            await asyncio.gather(*[fetch_single_missing(g) for g in missing_members])
            save_groups_cache(groups_data)
            log(f"✅ Đã đo xong số thành viên cho {len(missing_members)} nhóm mới và tự động xếp hạng lại toàn bộ danh sách!")

        if update_members:
            groups_data = await self.scan_facebook_group_members(log_callback=log)

        return groups_data

    async def add_groups_to_tyra(self, group_urls: List[str], log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """Tự động thêm danh sách link nhóm Facebook vào Tyrahome (ops/accounts)"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        if not group_urls:
            log("⚠️ Không có link nhóm nào để thêm.")
            return False

        clean_urls = [u.strip() for u in group_urls if "facebook.com" in u.strip()]
        if not clean_urls:
            log("⚠️ Không tìm thấy link Facebook nhóm hợp lệ.")
            return False

        log(f"🚀 Đang mở Tyrahome (Tài khoản & nhóm) để thêm {len(clean_urls)} nhóm...")
        tyra_page = await self.get_or_open_tyra_page(log_callback=log)
        await tyra_page.goto("https://tyrahome.win/ops/accounts", wait_until="networkidle")
        await tyra_page.wait_for_timeout(2000)

        if not await self.ensure_logged_in(tyra_page, log_callback=log):
            return False

        try:
            add_btn = tyra_page.locator("button:has-text('Thêm nhóm')").first
            if not await add_btn.is_visible():
                log("⚠️ Không tìm thấy nút 'Thêm nhóm' trên trang Tài khoản & nhóm!")
                return False

            await add_btn.click()
            await tyra_page.wait_for_timeout(1500)

            dialog = tyra_page.locator("div[role='dialog']").first
            if not await dialog.is_visible():
                log("⚠️ Hộp thoại 'Thêm nhóm' không xuất hiện.")
                return False

            textarea = dialog.locator("textarea").first
            content_to_paste = "\n".join(clean_urls)
            await textarea.fill(content_to_paste)
            await tyra_page.wait_for_timeout(1000)

            submit_btn = dialog.locator("button:has-text('Thêm')").first
            await submit_btn.click()
            await tyra_page.wait_for_timeout(3000)
            log(f"✅ Đã gửi lệnh nạp {len(clean_urls)} nhóm vào Tyrahome thành công!")

            # Chờ dialog đóng hoặc đóng thủ công
            close_btn = dialog.locator("button:has-text('Close'), button[data-slot='dialog-close'], button svg.lucide-x").first
            if await close_btn.is_visible():
                await close_btn.click()
                await tyra_page.wait_for_timeout(1000)

            # Cập nhật lại danh sách nhóm từ Tyrahome
            await self.fetch_groups_from_tyra(update_members=False, log_callback=log)
            return True
        except Exception as e:
            log(f"❌ Lỗi khi thêm nhóm vào Tyrahome: {e}")
            return False

    async def _check_and_join_group(
        self,
        fb_page: Page,
        log_callback: Optional[Callable[[str], None]] = None,
        account_id: str = "nick1",
    ) -> str:
        """Kiểm tra và tự động tham gia nhóm Facebook theo thao tác giống người thật (Human Agent)."""
        def log(msg: str):
            if log_callback:
                log_callback(msg)

        try:
            # 0. Kiểm tra cảnh báo chặn tạm thời / checkpoint trước khi thao tác
            try:
                body_txt = (await fb_page.inner_text("body") or "").lower()
                spam_signals = [
                    "bạn tạm thời bị hạn chế",
                    "hành động bị chặn",
                    "temporarily blocked",
                    "we limit how often",
                    "tính năng này hiện không khả dụng",
                    "you're temporarily blocked",
                ]
                if any(sig in body_txt for sig in spam_signals):
                    log("🛑 Phát hiện cảnh báo giới hạn thao tác từ Facebook. Dừng tham gia để bảo vệ nick!")
                    return "Cảnh báo spam"
            except Exception:
                pass

            # 1. Kiểm tra xem đã là thành viên chưa
            joined_checks = [
                "div[role='button']:has-text('Đã tham gia')",
                "div[role='button']:has-text('Joined')",
                "div[aria-label='Đã tham gia']",
                "div[aria-label='Joined']",
                "span:has-text('Đã tham gia')",
                "span:has-text('Joined')",
                "span:has-text('Viết gì đó...')",
                "span:has-text('Tạo bài viết')"
            ]
            for sel in joined_checks:
                if await fb_page.locator(sel).first.count() > 0:
                    log("✅ Bạn đã là thành viên của nhóm này.")
                    return "Đã là thành viên"

            # 2. Kiểm tra xem đang chờ duyệt không
            pending_checks = [
                "div[role='button']:has-text('Đã yêu cầu')",
                "div[role='button']:has-text('Pending')",
                "div[role='button']:has-text('Hủy yêu cầu')",
                "span:has-text('Đã yêu cầu')"
            ]
            for sel in pending_checks:
                if await fb_page.locator(sel).first.count() > 0:
                    log("⏳ Đã gửi yêu cầu trước đó (Đang chờ duyệt).")
                    return "Chờ admin duyệt"

            # 3. Tìm nút "Tham gia nhóm" / "Join group"
            join_btn = None
            candidate_buttons = await fb_page.locator("div[role='button']").all()
            for btn in candidate_buttons:
                try:
                    txt = (await btn.inner_text()).strip().lower()
                    if txt in ["tham gia nhóm", "join group", "tham gia", "join"] and "đã" not in txt:
                        if await btn.is_visible():
                            join_btn = btn
                            break
                    aria = (await btn.get_attribute("aria-label") or "").strip().lower()
                    if aria in ["tham gia nhóm", "join group", "tham gia", "join"] and "đã" not in aria:
                        if await btn.is_visible():
                            join_btn = btn
                            break
                except Exception:
                    pass

            if not join_btn:
                direct = fb_page.locator("div[role='button']:has-text('Tham gia nhóm'), div[role='button']:has-text('Join group'), div[role='button'][aria-label='Tham gia nhóm'], div[role='button'][aria-label='Join group']").first
                if await direct.count() > 0 and await direct.is_visible():
                    join_btn = direct

            if join_btn:
                log("🤝 Phát hiện chưa tham gia. Di chuột tự nhiên và bấm 'Tham gia nhóm'...")
                await self.human_agent.human_pause(0.8, 2.0, account_id=account_id)
                clicked = await self.human_agent.human_click_locator(fb_page, join_btn, account_id=account_id)

                if not clicked:
                    try:
                        await join_btn.scroll_into_view_if_needed(timeout=3000)
                        await self.human_agent.human_pause(0.4, 0.9, account_id=account_id)
                        await join_btn.click(timeout=5000)
                        clicked = True
                    except Exception:
                        try:
                            await join_btn.click(force=True, timeout=4000)
                            clicked = True
                        except Exception as c_err:
                            log(f"⚠️ Thử click nút tham gia: {c_err}")

                await self.human_agent.human_pause(1.8, 3.2, account_id=account_id)

                # Kiểm tra hộp thoại câu hỏi thành viên / quy tắc nhóm
                dialog = fb_page.locator("div[role='dialog']").first
                if await dialog.count() > 0 and await dialog.is_visible():
                    log("📝 Xuất hiện câu hỏi quy tắc nhóm. Đang đọc & tích chọn tự nhiên...")
                    await self.human_agent.human_pause(1.2, 2.6, account_id=account_id)
                    cbs = await dialog.locator("input[type='checkbox']").all()
                    for cb in cbs:
                        try:
                            await self.human_agent.human_pause(0.35, 0.9, account_id=account_id)
                            ok_cb = await self.human_agent.human_click_locator(fb_page, cb, account_id=account_id)
                            if not ok_cb:
                                await cb.check(force=True, timeout=2000)
                        except Exception:
                            try:
                                await cb.evaluate("el => { el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true})); }")
                            except Exception:
                                pass
                    await self.human_agent.human_pause(0.8, 1.8, account_id=account_id)

                    submit = dialog.locator("div[role='button']:has-text('Gửi'), button:has-text('Gửi'), div[role='button']:has-text('Submit'), button:has-text('Submit'), div[role='button']:has-text('Hoàn tất'), button:has-text('Đồng ý')").first
                    if await submit.count() > 0 and await submit.is_visible():
                        ok_sub = await self.human_agent.human_click_locator(fb_page, submit, account_id=account_id)
                        if not ok_sub:
                            try:
                                await submit.click(force=True, timeout=5000)
                            except Exception:
                                pass
                        await self.human_agent.human_pause(1.5, 2.8, account_id=account_id)

                log("🎉 Đã gửi yêu cầu tham gia nhóm thành công!")
                return "Đã gửi yêu cầu tham gia"

            return "Đã kiểm tra"
        except Exception as e:
            log(f"⚠️ Không thể tự động tham gia nhóm: {e}")
            return "Chưa rõ"

    async def scan_joined_groups_from_facebook(
        self,
        account_id: str = "nick1",
        max_scrolls: int = 25,
        headless: bool = True,
        log_callback: Optional[Callable[[str], None]] = None,
        set_as_master: Optional[bool] = None,
    ) -> List[dict]:
        """
        Quét toàn bộ danh sách các nhóm mà tài khoản Nick 1 (hoặc tài khoản chỉ định)
        ĐÃ THAM GIA THỰC TẾ TRÊN FACEBOOK tại https://www.facebook.com/groups/joins/
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        clean_acc_id = (account_id or "nick1").lower().strip()
        if set_as_master is None:
            set_as_master = (clean_acc_id == "nick1")

        if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            headless = True

        log(f"🔍 Bắt đầu quét danh sách nhóm thực tế mà {clean_acc_id.upper()} đã tham gia trên Facebook...")
        reset_tracker(total_target=max_scrolls)
        update_tracker(
            is_running=True,
            status_text=f"Đang quét nhóm Facebook của {clean_acc_id.upper()}",
            location="Facebook cá nhân",
            action_detail=f"Mở trình duyệt Chrome qua proxy riêng để đọc danh sách nhóm {clean_acc_id.upper()} đã tham gia..."
        )

        scraped_groups = []
        self.last_scan_error = ""
        try:
            connected = await self.connect(log_callback=log, headless=headless, account_id=clean_acc_id)
            if not connected or not self.context:
                self.last_scan_error = f"Không khởi động được trình duyệt cho {clean_acc_id.upper()}."
                return []

            page = self.context.pages[0] if self.context.pages else await self.context.new_page()

            target_url = "https://www.facebook.com/groups/joins/"
            log(f"🌐 Đang mở: {target_url}...")
            await page.goto(target_url, wait_until="domcontentloaded", timeout=40000)
            await page.wait_for_timeout(3500)

            curr_url = page.url or ""
            has_login_box = False
            try:
                has_login_box = await page.query_selector("input[type='password'], input[name='email'], form#login_form")
            except Exception:
                pass

            if is_facebook_login_url(curr_url) or is_facebook_checkpoint_or_verification_url(curr_url) or has_login_box:
                self.last_scan_error = f"{clean_acc_id.upper()} chưa đăng nhập Facebook hoặc phiên đã hết hạn. Vui lòng mở Chrome Live để đăng nhập trước!"
                log(f"⚠️ {self.last_scan_error}")
                update_tracker(
                    is_running=False,
                    status_text=f"Cần đăng nhập {clean_acc_id.upper()}",
                    location="Facebook",
                    action_detail=self.last_scan_error
                )
                return []

            log("📜 Bắt đầu cuộn trang Facebook để tải toàn bộ danh sách nhóm đã tham gia...")
            seen_urls = {}
            ignored_slugs = {
                "feed", "joins", "discover", "create", "categories", "notifications",
                "search", "chats", "member", "permalink", "posts", "user", "buy_sell_discussion"
            }

            consecutive_no_new = 0
            from district_helper import parse_member_count
            for sc in range(1, max_scrolls + 1):
                if self.should_stop:
                    log("🛑 Đã nhận lệnh dừng quét nhóm.")
                    break

                # Trích xuất link nhóm, tên nhóm và text thẻ cha (để bắt số thành viên nếu có)
                links = await page.eval_on_selector_all(
                    "a[href*='/groups/']",
                    """elements => elements.map(e => {
                        const card = e.closest('[role="listitem"]') || e.closest('div[class]')?.parentElement;
                        return {
                            href: e.href,
                            text: e.innerText,
                            cardText: card ? card.innerText : ''
                        };
                    })"""
                )

                prev_count = len(scraped_groups)
                for item in links:
                    href = (item.get("href") or "").strip()
                    m = re.match(r"(https?://(?:www\.)?facebook\.com/groups/[^/?#]+)", href)
                    if m:
                        clean_u = m.group(1).replace("http://", "https://").replace("www.", "").rstrip("/")
                        slug = clean_u.split("/groups/")[-1].strip("/")
                        if not slug or slug.lower() in ignored_slugs:
                            continue
                        raw_name = (item.get("text") or "").strip()
                        name = raw_name.split("\n")[0].strip() if raw_name else f"Nhóm {slug}"
                        if len(name) > 100:
                            name = name[:100]
                        card_txt = (item.get("cardText") or "").strip()
                        m_cnt, m_txt = parse_member_count(card_txt)

                        if clean_u not in seen_urls:
                            seen_urls[clean_u] = len(scraped_groups)
                            scraped_groups.append({
                                "name": name,
                                "url": clean_u,
                                "group_id": slug,
                                "members_count": m_cnt,
                                "members_text": m_txt,
                            })
                        else:
                            idx = seen_urls[clean_u]
                            if scraped_groups[idx]["name"].startswith("Nhóm ") and raw_name and not raw_name.startswith("Nhóm "):
                                scraped_groups[idx]["name"] = name
                            if m_cnt > scraped_groups[idx].get("members_count", 0):
                                scraped_groups[idx]["members_count"] = m_cnt
                                scraped_groups[idx]["members_text"] = m_txt

                new_found = len(scraped_groups) - prev_count
                if new_found == 0:
                    consecutive_no_new += 1
                else:
                    consecutive_no_new = 0

                update_tracker(
                    current_step_id=sc,
                    posted_count=len(scraped_groups),
                    action_detail=f"Đã cuộn {sc}/{max_scrolls} lần - Tìm thấy {len(scraped_groups)} nhóm của {clean_acc_id.upper()}..."
                )
                log(f"   [Cuộn {sc}/{max_scrolls}] Đã tìm thấy {len(scraped_groups)} nhóm đã tham gia (+{new_found} nhóm mới)...")

                if consecutive_no_new >= 4 and len(scraped_groups) > 0:
                    log("ℹ️ Đã cuộn hết danh sách nhóm (không còn nhóm mới để tải thêm).")
                    break

                await page.evaluate("window.scrollBy(0, 1500);")
                await page.wait_for_timeout(1400)
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                await page.wait_for_timeout(1100)

            log(f"🎉 Hoàn tất quét! Tổng cộng tìm thấy {len(scraped_groups)} nhóm mà {clean_acc_id.upper()} đã tham gia trên Facebook.")
            if scraped_groups:
                if set_as_master:
                    from district_helper import build_and_save_master_groups_from_nick1
                    build_and_save_master_groups_from_nick1(scraped_groups)
                else:
                    from multi_account_manager import save_account_joined_groups
                    save_account_joined_groups(scraped_groups, account_id=clean_acc_id)
            update_tracker(
                is_running=False,
                status_text="Hoàn tất quét nhóm",
                location="Facebook cá nhân",
                action_detail=f"🎉 Hoàn tất! Đã tìm thấy và lưu {len(scraped_groups)} nhóm đã tham gia của {clean_acc_id.upper()}."
            )
            return scraped_groups

        except Exception as e:
            self.last_scan_error = str(e)
            log(f"❌ Lỗi khi quét nhóm Facebook của {clean_acc_id.upper()}: {e}")
            update_tracker(
                is_running=False,
                status_text="Lỗi khi quét nhóm",
                location="Facebook cá nhân",
                action_detail=f"❌ Lỗi: {e}"
            )
            return scraped_groups
        finally:
            await self.disconnect()
            stop_tracker(reason=f"Đã quét xong {len(scraped_groups)} nhóm của {clean_acc_id.upper()}")

    async def auto_join_groups_for_sub_accounts(
        self,
        target_account_ids: List[str],
        group_urls: List[str],
        delay_min: int = 5,
        delay_max: int = 12,
        max_groups: int = 20,
        headless: bool = True,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> dict:
        """
        Tự động đồng bộ và cho các tài khoản phụ (Nick 2, Nick 3) tham gia các nhóm của Nick chính:
        1. Lần lượt mở từng tài khoản phụ bằng profile độc lập (.chrome_nick2, .chrome_nick3).
        2. Duyệt qua danh sách link nhóm của Nick chính.
        3. Kiểm tra nếu chưa tham gia -> Bấm 'Tham gia nhóm', tự động tích quy tắc nhóm nếu có.
        4. Giãn cách an toàn (delay_min - delay_max giây) để chống Facebook quét spam.
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        from multi_account_manager import get_account_profile_path, clean_singleton_lock_for_dir, check_account_facebook_status

        if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            headless = True

        self.is_running = True
        self.should_stop = False
        summary = {"processed": 0, "joined": 0, "already_member": 0, "pending": 0, "errors": 0}

        cleaned_urls = [u.strip() for u in group_urls if u and u.strip().startswith("http")]
        if not cleaned_urls:
            log("⚠️ Không có link nhóm hợp lệ nào để tham gia.")
            self.is_running = False
            return summary

        safe_delay_min = max(int(delay_min or 25), 15)
        safe_delay_max = max(int(delay_max or 55), safe_delay_min + 10)
        actual_urls = cleaned_urls[:max_groups]
        total_ops = len(target_account_ids) * len(actual_urls)
        reset_tracker(total_target=total_ops)
        update_tracker(
            is_running=True,
            status_text="Đang tham gia nhóm tự nhiên",
            location="Đồng bộ nhóm phụ",
            action_detail=f"Bắt đầu cho {len(target_account_ids)} Nick phụ tham gia {len(actual_urls)} nhóm theo nhịp người thật..."
        )

        try:
            for acc_id in target_account_ids:
                if self.should_stop:
                    break

                # 1. Kiểm tra đăng nhập & bỏ qua các nhóm nick này đã ghi nhận tham gia trước đó
                acc_status = await check_account_facebook_status(acc_id)
                if not acc_status.get("is_logged_in"):
                    log(f"⚠️ Tài khoản {acc_id.upper()} chưa đăng nhập Facebook. Đang bỏ qua nick này!")
                    continue

                from multi_account_manager import add_account_joined_group, load_account_joined_groups
                existing_joined = {
                    (g.get("url") or "").strip().rstrip("/").lower()
                    for g in load_account_joined_groups(acc_id).get("groups", [])
                    if g.get("url")
                }
                pending_urls = [u for u in actual_urls if u.rstrip("/").lower() not in existing_joined]
                already_skipped = len(actual_urls) - len(pending_urls)
                if already_skipped > 0:
                    summary["already_member"] += already_skipped
                    summary["processed"] += already_skipped
                    log(f"⏭️ {acc_id.upper()} đã có sẵn {already_skipped} nhóm trong danh sách đã vào — bỏ qua để tránh mở lặp.")

                if not pending_urls:
                    log(f"✅ {acc_id.upper()} đã vào đủ {len(actual_urls)} nhóm được chọn!")
                    continue

                log(f"\n=======================================================")
                log(f"🚀 BẮT ĐẦU CHO {acc_id.upper()} THAM GIA {len(pending_urls)} NHÓM (CHẾ ĐỘ NGƯỜI THẬT)")
                log(f"=======================================================")

                try:
                    connected = await self.connect(log_callback=log, headless=headless, account_id=acc_id)
                    if not connected or not self.context:
                        log(f"❌ Không thể mở trình duyệt (hoặc proxy) cho {acc_id.upper()}.")
                        continue

                    page = self.context.pages[0] if self.context.pages else await self.context.new_page()

                    # 2. Warmup News Feed như người thật mở Facebook trước khi đi xin vào nhóm
                    try:
                        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
                        await self.human_agent.warmup_home_feed(page, account_id=acc_id, log_callback=log)
                    except Exception as wu_err:
                        log(f"⚠️ Bỏ qua warmup nhanh: {wu_err}")

                    new_joins_in_streak = 0
                    for idx, g_url in enumerate(pending_urls, 1):
                        if self.should_stop:
                            log("🛑 Đã nhận lệnh dừng tiến trình tham gia nhóm.")
                            break

                        summary["processed"] += 1
                        update_tracker(
                            current_group=g_url,
                            current_step_id=2,
                            action_detail=f"[{idx}/{len(pending_urls)}] {acc_id.upper()} đang dạo xem nhóm: {g_url}"
                        )
                        log(f"[{idx}/{len(pending_urls)}] 🔍 {acc_id.upper()}: Mở nhóm {g_url}...")

                        is_new_join = False
                        try:
                            await page.goto(g_url, wait_until="domcontentloaded", timeout=25000)
                            await self.human_agent.human_pause(2.2, 4.4, account_id=acc_id)

                            # Cuộn xuống lướt xem bài viết trong nhóm trước khi bấm Tham gia (giống người thật)
                            await self.human_agent.human_wheel_scroll(page, random.randint(240, 480), account_id=acc_id)
                            await self.human_agent.human_pause(1.8, 3.6, account_id=acc_id)
                            if random.random() < 0.55:
                                await self.human_agent.human_wheel_scroll(page, random.randint(150, 320), account_id=acc_id)
                                await self.human_agent.human_pause(1.2, 2.5, account_id=acc_id)
                            # Cuộn mượt lên lại đầu trang để thấy nút Tham gia nhóm
                            await self.human_agent.human_wheel_scroll(page, -random.randint(300, 620), account_id=acc_id)
                            await self.human_agent.human_pause(0.8, 1.8, account_id=acc_id)

                            res_status = await self._check_and_join_group(page, log_callback=log, account_id=acc_id)
                            if "Cảnh báo spam" in res_status:
                                summary["errors"] += 1
                                break
                            elif "Đã là thành viên" in res_status:
                                summary["already_member"] += 1
                                add_account_joined_group(acc_id, g_url)
                            elif "Đã gửi yêu cầu" in res_status:
                                summary["joined"] += 1
                                is_new_join = True
                                new_joins_in_streak += 1
                                add_account_joined_group(acc_id, g_url)
                                # Nán lại lướt nhẹ sau khi xin vào nhóm (không rời đi tức thì)
                                await self.human_agent.human_pause(2.0, 4.2, account_id=acc_id)
                                await self.human_agent.human_wheel_scroll(page, random.randint(160, 340), account_id=acc_id)
                            elif "Chờ admin duyệt" in res_status:
                                summary["pending"] += 1
                                add_account_joined_group(acc_id, g_url)
                            else:
                                summary["already_member"] += 1
                                add_account_joined_group(acc_id, g_url)

                            update_tracker(posted_count=summary["joined"] + summary["already_member"] + summary["pending"])
                        except Exception as ex:
                            summary["errors"] += 1
                            log(f"[{idx}/{len(pending_urls)}] ⚠️ Lỗi truy cập nhóm {g_url}: {ex}")

                        # Giãn cách phi tuyến tính kiểu người thật + nghỉ giải lao sau mỗi 3–4 nhóm mới
                        if idx < len(pending_urls) and not self.should_stop:
                            if is_new_join:
                                delay = compute_human_cooldown(safe_delay_min, safe_delay_max, account_id=acc_id)
                                if new_joins_in_streak >= random.choice([3, 4]):
                                    extra_break = random.randint(45, 90)
                                    delay += extra_break
                                    new_joins_in_streak = 0
                                    log(f"☕ Nghỉ giải lao tự nhiên {delay}s sau chuỗi xin vào nhóm (tránh Meta quét spam)...")
                                else:
                                    log(f"😴 Nghỉ tự nhiên {delay}s trước khi sang nhóm kế tiếp...")
                            else:
                                delay = random.randint(8, 16)
                                log(f"⏳ Đổi sang nhóm tiếp theo sau {delay}s...")

                            for remaining in range(delay, 0, -1):
                                if self.should_stop:
                                    break
                                update_tracker(countdown=remaining, action_detail=f"Nghỉ tự nhiên {remaining}s...")
                                await asyncio.sleep(1)

                except Exception as ex_ctx:
                    log(f"❌ Lỗi mở trình duyệt cho {acc_id.upper()}: {ex_ctx}")
                finally:
                    await self.disconnect()

        except Exception as main_err:
            log(f"❌ Lỗi tiến trình đồng bộ nhóm: {main_err}")
        finally:
            await self.disconnect()
            self.is_running = False
            msg_done = f"🎉 Hoàn tất đợt tham gia nhóm: {summary['joined']} nhóm mới xin vào, {summary['already_member']} nhóm đã là thành viên."
            log(msg_done)
            stop_tracker(msg_done)

        return summary

    async def smart_process_and_add_groups(
        self,
        group_urls: List[str],
        auto_classify: bool = True,
        auto_join: bool = True,
        auto_count_members: bool = True,
        sync_tyrahome: bool = True,
        force_district: Optional[str] = None,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> dict:
        """
        Nạp nhóm thông minh đa năng:
        1. Phân tích từng link Facebook: mở nhóm trên Facebook để lấy tên thật, số lượng thành viên, mô tả
        2. Tự động nhận diện & xếp nhóm vào đúng Quận (Quận 1, 3, 10...) hoặc theo quận chỉ định
        3. Tự động kiểm tra và bấm 'Tham gia nhóm' (kèm tự động tick quy tắc/câu hỏi nếu có)
        4. Cập nhật số lượng thành viên thực tế để xếp hạng Top nhóm đông nhất
        5. Tự động đồng bộ vào Tyrahome (nếu sync_tyrahome=True)
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        clean_urls = []
        for u in group_urls:
            raw = u.strip()
            if "facebook.com/groups/" in raw:
                base_u = raw.split("?")[0].rstrip("/")
                if base_u not in clean_urls:
                    clean_urls.append(base_u)

        if not clean_urls:
            log("⚠️ Không tìm thấy link Facebook nhóm hợp lệ.")
            return {"status": "error", "message": "Không tìm thấy link Facebook nhóm hợp lệ"}

        log(f"🚀 Bắt đầu xử lý thông minh {len(clean_urls)} nhóm Facebook...")

        if not self.context:
            await self.connect(headless=True)

        processed_groups = []
        all_cached = load_groups_cache()

        for idx, g_url in enumerate(clean_urls):
            log(f"\n👉 [{idx+1}/{len(clean_urls)}] Đang truy cập nhóm: {g_url}")
            p = await self.context.new_page()
            try:
                await p.goto(g_url, wait_until="domcontentloaded", timeout=25000)
                await p.wait_for_timeout(2000)

                # 1. Tên nhóm
                group_name = ""
                h1_el = p.locator("h1").first
                if await h1_el.count() > 0:
                    try:
                        h1_txt = (await h1_el.inner_text()).strip()
                        if len(h1_txt) > 2:
                            group_name = h1_txt
                    except Exception:
                        pass

                if not group_name:
                    try:
                        page_title = await p.title()
                        clean_t = page_title.replace(" | Facebook", "").strip()
                        if clean_t and "facebook" not in clean_t.lower():
                            group_name = clean_t
                    except Exception:
                        pass

                if not group_name:
                    group_name = g_url.split("/groups/")[-1].replace("/", " ").replace("-", " ")

                # 2. Thành viên
                members_count = 0
                members_text = "Chưa rõ"
                if auto_count_members:
                    try:
                        cntent = await p.content()
                        m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", cntent, re.IGNORECASE)
                        if m:
                            raw_txt = m.group(1)
                            members_count, members_text = parse_member_count(raw_txt)
                    except Exception:
                        pass

                # 3. Mô tả / Giới thiệu
                intro_desc = ""
                try:
                    intro_el = p.locator("div:has-text('Giới thiệu'), div:has-text('About')").first
                    if await intro_el.count() > 0:
                        intro_desc = (await intro_el.inner_text())[:800]
                except Exception:
                    pass

                # 4. Phân loại Quận
                if force_district and force_district.strip():
                    detected_districts = [force_district.strip()]
                elif auto_classify:
                    detected_districts = identify_districts(group_name, g_url, intro_desc)
                else:
                    detected_districts = ["Chưa phân loại (Khác)"]

                log(f"🏷️ Tên: '{group_name[:40]}' | Thành viên: {members_text} | Khu vực: {', '.join(detected_districts)}")

                # 5. Tự động tham gia nhóm
                join_status = "Đã là thành viên"
                if auto_join:
                    join_status = await self._check_and_join_group(p, log_callback=log)

                # Cập nhật cache
                group_entry = {
                    "name": group_name,
                    "url": g_url,
                    "districts": detected_districts,
                    "members_count": members_count,
                    "members_text": members_text,
                    "join_status": join_status,
                    "is_mandatory": False
                }
                processed_groups.append(group_entry)

                matched = False
                for ex in all_cached:
                    ex_u = (ex.get("url") or "").rstrip("/").lower()
                    if ex_u == g_url.lower() or g_url.lower() in ex_u:
                        ex.update(group_entry)
                        matched = True
                        break
                if not matched:
                    all_cached.append(group_entry)

                save_groups_cache(all_cached)

            except Exception as e:
                log(f"⚠️ Lỗi khi xử lý nhóm {g_url}: {e}")
            finally:
                try:
                    await p.close()
                except Exception:
                    pass

            await asyncio.sleep(1.5)

        # 6. Đồng bộ vào Tyrahome nếu yêu cầu
        if sync_tyrahome:
            log(f"\n🌐 Đang tiến hành nạp {len(clean_urls)} nhóm vào Tyrahome...")
            try:
                await self.add_groups_to_tyra(clean_urls, log_callback=log)
            except Exception as sync_e:
                log(f"⚠️ Lỗi khi đồng bộ Tyrahome: {sync_e}")

        final_groups = load_groups_cache()
        log(f"\n🎉 HOÀN TẤT: Đã xử lý xong {len(processed_groups)} nhóm! Toàn bộ nhóm đã được xếp Quận và đo thành viên.")

        return {
            "status": "ok",
            "total": len(final_groups),
            "added_count": len(processed_groups),
            "groups": final_groups,
            "processed": processed_groups
        }

    async def smart_add_rank_and_join_all(
        self,
        group_urls: List[str],
        log_callback: Optional[Callable[[str], None]] = None
    ) -> dict:
        """
        Nạp nhóm thông minh:
        1. Phân loại quận chuẩn xác từ tên, url và mô tả nhóm.
        2. Quét số lượng thành viên thực tế.
        3. So khớp với Top 10 nhóm đông nhất của Quận:
           - Nếu quận có < 10 nhóm: Thêm trực tiếp vào danh sách.
           - Nếu quận đã có >= 10 nhóm: So sánh với nhóm có ít thành viên nhất trong Top 10.
             Nếu nhóm mới nhiều thành viên hơn: Xóa nhóm ít thành viên nhất và thêm nhóm mới vào Top 10!
             Nếu không vượt qua: Báo không đủ điều kiện vào Top 10.
        4. Với mọi nhóm được thêm vào: Tất cả các nick Facebook (Nick 1, 2, 3...) tự động tham gia nhóm đó.
        """
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        clean_urls = []
        for u in group_urls:
            raw = str(u).strip()
            if "facebook.com/groups/" in raw:
                base_u = raw.split("?")[0].rstrip("/")
                if base_u not in clean_urls:
                    clean_urls.append(base_u)

        if not clean_urls:
            log("⚠️ Không tìm thấy link Facebook nhóm hợp lệ.")
            return {"status": "error", "message": "Không tìm thấy link Facebook nhóm hợp lệ (cần chứa facebook.com/groups/)"}

        log(f"🚀 Bắt đầu quét & phân loại {len(clean_urls)} nhóm Facebook...")

        if not self.context:
            await self.connect(headless=True)

        all_accounts = load_accounts_config()
        results = []
        all_cached = load_groups_cache()

        for idx, g_url in enumerate(clean_urls):
            log(f"\n────────────────────────────────────────────")
            log(f"🔍 [{idx+1}/{len(clean_urls)}] Đang phân tích nhóm: {g_url}")

            p = None
            try:
                p = await self.context.new_page()
                await p.goto(g_url, wait_until="domcontentloaded", timeout=25000)
                await p.wait_for_timeout(2000)

                # 1. Tên nhóm
                group_name = ""
                h1_el = p.locator("h1").first
                if await h1_el.count() > 0:
                    try:
                        h1_txt = (await h1_el.inner_text()).strip()
                        if len(h1_txt) > 2:
                            group_name = h1_txt
                    except Exception:
                        pass

                if not group_name:
                    try:
                        page_title = await p.title()
                        clean_t = page_title.replace(" | Facebook", "").strip()
                        if clean_t and "facebook" not in clean_t.lower():
                            group_name = clean_t
                    except Exception:
                        pass

                if not group_name:
                    group_name = g_url.split("/groups/")[-1].replace("/", " ").replace("-", " ")

                # 2. Thành viên
                members_count = 0
                members_text = "Chưa rõ"
                try:
                    cntent = await p.content()
                    m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", cntent, re.IGNORECASE)
                    if m:
                        raw_txt = m.group(1)
                        members_count, members_text = parse_member_count(raw_txt)
                except Exception:
                    pass

                # 3. Mô tả
                intro_desc = ""
                try:
                    intro_el = p.locator("div:has-text('Giới thiệu'), div:has-text('About')").first
                    if await intro_el.count() > 0:
                        intro_desc = (await intro_el.inner_text())[:800]
                except Exception:
                    pass

                # 4. Phân loại Quận
                detected_districts = identify_districts(group_name, g_url, intro_desc)
                primary_district = detected_districts[0] if detected_districts else "Nhóm chung TP.HCM"

                log(f"🏷️ Tên: '{group_name}'")
                log(f"👥 Thành viên: {members_text} ({members_count:,} TV)")
                log(f"📍 Phân vào: {primary_district}")

                # 5. So sánh với Top 10 của Quận
                dist_groups = [g for g in all_cached if is_group_in_district(g.get("name", ""), primary_district) or primary_district in g.get("districts", [])]
                clean_target_u = g_url.lower()
                dist_groups = [g for g in dist_groups if (g.get("url") or "").rstrip("/").lower() != clean_target_u]
                dist_groups.sort(key=lambda x: x.get("members_count", 0), reverse=True)
                top_10 = dist_groups[:10]

                is_added = False
                replaced_group = None
                reason = ""

                if len(top_10) < 10:
                    is_added = True
                    reason = f"Quận {primary_district} hiện có {len(top_10)} nhóm (< 10). Tự động nạp vào Top 10!"
                    log(f"✅ {reason}")
                else:
                    lowest_group = top_10[-1]
                    lowest_count = lowest_group.get("members_count", 0)

                    if members_count > lowest_count:
                        is_added = True
                        replaced_group = lowest_group
                        lowest_url = (lowest_group.get("url") or "").rstrip("/").lower()
                        all_cached = [g for g in all_cached if (g.get("url") or "").rstrip("/").lower() != lowest_url]
                        reason = f"Thành viên ({members_text}) lớn hơn nhóm thấp nhất Top 10 ('{lowest_group.get('name')}' - {lowest_group.get('members_text')}). Đã xoá nhóm ít TV nhất và thay bằng nhóm này!"
                        log(f"🔥 VƯỢT TOP 10: {reason}")
                    else:
                        is_added = False
                        reason = f"Thành viên ({members_text}) không vượt qua nhóm thấp nhất trong Top 10 ('{lowest_group.get('name')}' - {lowest_group.get('members_text')}). Không đủ điều kiện vào Top 10."
                        log(f"⚠️ {reason}")

                joined_accs = []
                if is_added:
                    new_entry = {
                        "name": group_name,
                        "url": g_url,
                        "districts": [primary_district],
                        "members_count": members_count,
                        "members_text": members_text,
                        "join_status": "Đã tham gia",
                        "is_mandatory": False
                    }
                    existing_idx = next((i for i, g in enumerate(all_cached) if (g.get("url") or "").rstrip("/").lower() == clean_target_u), -1)
                    if existing_idx != -1:
                        all_cached[existing_idx].update(new_entry)
                    else:
                        all_cached.append(new_entry)

                    save_groups_cache(all_cached)

                    # Cho Nick 1 tham gia ngay
                    try:
                        n1_res = await self._check_and_join_group(p, log_callback=log)
                        joined_accs.append(f"Nick 1 ({n1_res})")
                        add_account_joined_group("nick1", {"url": g_url, "name": group_name, "district": primary_district})
                    except Exception as join_err:
                        log(f"⚠️ Nick 1 tham gia lỗi: {join_err}")

                    try:
                        await p.close()
                    except Exception:
                        pass
                    p = None

                    # Cho TẤT CẢ các nick còn lại (Nick 2, Nick 3, ...) tự động tham gia
                    other_accounts = [a for a in all_accounts if a.get("id") != "nick1"]
                    for other_acc in other_accounts:
                        o_id = other_acc.get("id")
                        o_name = other_acc.get("name", o_id.upper())
                        p_dir = get_account_profile_path(o_id)
                        clean_singleton_lock_for_dir(p_dir)

                        log(f"🤝 Đang cho {o_name} tự động tham gia nhóm...")
                        o_ctx = None
                        try:
                            try:
                                o_ctx = await self.playwright.chromium.launch_persistent_context(
                                    user_data_dir=p_dir,
                                    channel="chrome",
                                    headless=True,
                                    args=COMMON_CHROME_ARGS
                                )
                            except Exception:
                                o_ctx = await self.playwright.chromium.launch_persistent_context(
                                    user_data_dir=p_dir,
                                    headless=True,
                                    args=COMMON_CHROME_ARGS
                                )
                            o_page = await o_ctx.new_page()
                            await o_page.goto(g_url, wait_until="domcontentloaded", timeout=25000)
                            await o_page.wait_for_timeout(2000)
                            o_res = await self._check_and_join_group(o_page, log_callback=log)
                            joined_accs.append(f"{o_name} ({o_res})")
                            add_account_joined_group(o_id, {"url": g_url, "name": group_name, "district": primary_district})
                            log(f"🎉 {o_name} đã tham gia: {o_res}")
                        except Exception as acc_e:
                            log(f"⚠️ {o_name} tham gia nhóm thất bại: {acc_e}")
                        finally:
                            if o_ctx:
                                try:
                                    await o_ctx.close()
                                except Exception:
                                    pass

                results.append({
                    "url": g_url,
                    "name": group_name,
                    "district": primary_district,
                    "members_count": members_count,
                    "members_text": members_text,
                    "is_added": is_added,
                    "reason": reason,
                    "replaced_group": replaced_group,
                    "joined_accounts": joined_accs
                })

            except Exception as e:
                log(f"❌ Lỗi xử lý nhóm {g_url}: {e}")
                results.append({
                    "url": g_url,
                    "name": g_url,
                    "district": "Lỗi",
                    "members_count": 0,
                    "members_text": "Lỗi",
                    "is_added": False,
                    "reason": str(e),
                    "replaced_group": None,
                    "joined_accounts": []
                })
            finally:
                if p:
                    try:
                        await p.close()
                    except Exception:
                        pass
                await asyncio.sleep(1)

        final_groups = load_groups_cache()
        log(f"\n🎉 HOÀN TẤT: Đã xử lý xong {len(clean_urls)} nhóm! Danh sách Top 10 các quận đã được cập nhật.")

        return {
            "status": "ok",
            "total_groups": len(final_groups),
            "groups": final_groups,
            "results": results
        }

    async def join_single_group(self, url: str, log_callback: Optional[Callable[[str], None]] = None) -> str:
        """Bấm tham gia cho 1 nhóm cụ thể từ danh sách"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        if not self.context:
            await self.connect(headless=True)

        p = await self.context.new_page()
        try:
            await p.goto(url, wait_until="domcontentloaded", timeout=25000)
            await p.wait_for_timeout(2000)
            status = await self._check_and_join_group(p, log_callback=log)
            groups = load_groups_cache()
            clean_u = url.rstrip("/").lower()
            for g in groups:
                if (g.get("url") or "").rstrip("/").lower() == clean_u:
                    g["join_status"] = status
                    break
            save_groups_cache(groups)
            return status
        finally:
            try:
                await p.close()
            except Exception:
                pass

    async def _show_page_hud(self, page: Optional[Page], text: str, status: str = "info"):
        """Hiển thị bảng thông báo nổi trực quan (chỉ bật khi user chủ động cho phép chèn HUD vào DOM trang)."""
        if not page or page.is_closed():
            return
        if not load_agent_settings().get("show_inpage_hud", False):
            return
        try:
            bg_color = "#1e3a8a"  # xanh đậm
            border_color = "#60a5fa"
            if status == "success":
                bg_color = "#14532d"  # xanh lá đậm
                border_color = "#4ade80"
            elif status == "warning":
                bg_color = "#7c2d12"  # cam đậm
                border_color = "#fb923c"
            elif status == "error":
                bg_color = "#7f1d1d"  # đỏ đậm
                border_color = "#f87171"
            safe_text = text.replace("`", "'").replace('"', '&quot;')
            js = f"""(() => {{
                let hud = document.getElementById('tyra-bot-hud');
                if (!hud) {{
                    hud = document.createElement('div');
                    hud.id = 'tyra-bot-hud';
                    hud.style.position = 'fixed';
                    hud.style.top = '16px';
                    hud.style.left = '50%';
                    hud.style.transform = 'translateX(-50%)';
                    hud.style.zIndex = '2147483647';
                    hud.style.padding = '12px 28px';
                    hud.style.borderRadius = '30px';
                    hud.style.boxShadow = '0 10px 30px rgba(0,0,0,0.85)';
                    hud.style.fontFamily = '-apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, Helvetica, Arial, sans-serif';
                    hud.style.fontSize = '15px';
                    hud.style.fontWeight = '800';
                    hud.style.color = '#ffffff';
                    hud.style.pointerEvents = 'none';
                    hud.style.transition = 'all 0.3s cubic-bezier(0.4, 0, 0.2, 1)';
                    hud.style.letterSpacing = '0.3px';
                    document.body.appendChild(hud);
                }}
                hud.style.backgroundColor = '{bg_color}';
                hud.style.border = '2px solid {border_color}';
                hud.innerHTML = `{safe_text}`;
            }})();"""
            await page.evaluate(js)
        except Exception:
            pass

    async def _find_active_composer_dialog(self, fb_page: Page, timeout_ms: int = 5000) -> Optional[Locator]:
        """Tìm chính xác hộp thoại tạo bài viết đang hiển thị trên màn hình có chứa ô soạn thảo văn bản"""
        start = time.time()
        while (time.time() - start) * 1000 < timeout_ms:
            try:
                dialogs = await fb_page.locator("div[role='dialog']").all()
                for d in dialogs:
                    if await d.is_visible():
                        label = (await d.get_attribute("aria-label") or "").lower()
                        if "thông báo" in label or "bình luận" in label:
                            continue
                        txt = ""
                        try:
                            txt = (await d.inner_text()).lower()
                        except Exception:
                            pass
                        if "thông báo" in txt and "tạo bài viết" not in txt:
                            continue
                        # Bắt buộc phải có ô soạn thảo văn bản bên trong dialog mới là hộp thoại tạo bài thực sự
                        has_tb = (await d.locator("div[role='textbox'], div[contenteditable='true'], div[data-lexical-editor='true']").count()) > 0
                        if has_tb:
                            return d
                        has_post_btn = (await d.locator("div[aria-label*='Đăng'], div[role='button']:has-text('Đăng'), div[role='button']:has-text('Post')").count()) > 0
                        if has_post_btn:
                            return d
                        if "tạo bài viết" in txt:
                            return d

                # Fallback: kiểm tra xem ô soạn thảo textbox đã hiện diện trực tiếp trên trang chưa
                tb = fb_page.locator("div[role='textbox'][contenteditable='true'], div[data-lexical-editor='true']").first
                if await tb.is_visible():
                    parent_dialog = tb.locator("xpath=./ancestor::div[@role='dialog']").first
                    if await parent_dialog.count() > 0 and await parent_dialog.is_visible():
                        return parent_dialog
                    return tb
            except Exception:
                pass
            await asyncio.sleep(0.2)
        return None

    async def _find_composer_textbox(self, fb_page: Page, dialog_scope: Optional[Locator] = None) -> Optional[Locator]:
        """Tìm ô nhập nội dung bài viết với mọi biến thể selector và cơ chế tự phục hồi nếu DOM bị re-render sau khi nạp ảnh"""
        selectors = [
            "div[role='textbox'][contenteditable='true']",
            "div[data-lexical-editor='true']",
            "div[contenteditable='true']",
            "div[role='textbox']",
            "div[aria-label*='Tạo bài viết công khai']",
            "div[aria-label*='Bạn viết gì đi']",
            "div[aria-label*='Bạn đang nghĩ gì']",
            "div[aria-label*='Hãy nói gì đó']",
            "div[aria-label*='Tạo bài viết']",
            "div[aria-label*='Say something']",
            "div[aria-label*='Write something']",
            "p.xdj266r",
        ]
        
        # Thử tìm trong dialog_scope và toàn bộ page trong tối đa 8 giây
        start = time.time()
        while time.time() - start < 8.0:
            scopes_to_try = []
            # 1. Thử lấy dialog mới nhất trên trang
            try:
                active_dialogs = await fb_page.locator("div[role='dialog']").all()
                for d in reversed(active_dialogs):
                    try:
                        if await d.is_visible():
                            scopes_to_try.append(d)
                    except Exception:
                        pass
            except Exception:
                pass
            
            if dialog_scope:
                scopes_to_try.append(dialog_scope)
            scopes_to_try.append(fb_page)

            for scope in scopes_to_try:
                for sel in selectors:
                    try:
                        loc = scope.locator(sel).first
                        if await loc.count() > 0:
                            if await loc.is_visible():
                                return loc
                    except Exception:
                        pass
            await asyncio.sleep(0.4)
        return None

    async def _wait_safe_delay(self, delay_min: int, delay_max: int, log_callback: Callable[[str], None], reason_text: str = ""):
        """
        Nghi giua cac lan post theo phan boi TUONG PHAN (khong phai nghien de quy tac).

        Van de: `random.randint(min, max)` tao ra cac khoang cach gan nhao (vid du
        90-180s) -> nhin ra hanh dong may. Facebook phat hien nhip post quay deu
        ~1.8 phut/lan va danh dau spam.

        Giai phap: dung phan boi Gauss (trung binh o giua, bien do theo khoang)
        -> khoang cach cac khoang bien nhien, giong nguoi that.
        """
        lo = max(1, int(delay_min))
        hi = max(lo + 1, int(delay_max))
        mu = (lo + hi) / 2.0
        sigma = max(1.0, (hi - lo) / 4.0)
        sleep_time = int(round(random.gauss(mu, sigma)))
        sleep_time = max(lo, min(hi, sleep_time))

        # them jitter nho de tranh trung ky (bo qua khi den gio cao diem)
        if hi - lo >= 10:
            sleep_time = max(lo, min(hi, sleep_time + random.randint(-3, 3)))

        log_callback(f"😴 Nghỉ an toàn {sleep_time} giây chống quét spam Facebook... {reason_text}")

        for s in range(sleep_time, 0, -1):
            if self.should_stop:
                break

            update_tracker(
                location="😴 Nghỉ an toàn",
                current_step_id=7,
                current_step_name="😴 Nghỉ An Toàn",
                countdown=s,
                status_text=f"😴 Đang nghỉ an toàn ({s}s) chống Facebook quét spam...",
                action_detail=f"Đang đếm ngược {s}s nghỉ giãn cách trước khi chuyển sang nhóm tiếp theo..."
            )
            if s % 15 == 0 or s <= 5:
                log_callback(f"⏳ Còn {s}s...")
            await asyncio.sleep(1)

    async def _find_verified_approved_post(
        self,
        fb_page: Page,
        clean_group_url: str,
        keywords: Optional[List[str]] = None,
        snippet: Optional[str] = None,
        log_callback: Optional[Callable[[str], None]] = None,
        allow_hours: bool = False,
        recheck_mode: bool = False,
        post_created_at: Optional[str] = None,
        expected_post_id: Optional[str] = None,
        author_names: Optional[List[str]] = None
    ) -> Optional[str]:
        """
        Kiểm tra nghiêm ngặt bài viết trong my_posted_content:
        - BẮT BUỘC URL hiện tại phải nằm trong nhóm (không bị redirect ra Newsfeed / Trang chủ).
        - allow_hours=False (vừa đăng xong): chỉ chấp nhận bài vài giây/vài phút.
        - allow_hours=True (kiểm tra ngay sau đăng): chấp nhận trong ngày.
        - recheck_mode=True (Kiểm tra bài chưa duyệt): Chỉ chấp nhận bài viết được đăng SAU thời điểm tạo bài
          (tuyệt đối không nhận bài cũ từ 1-2 ngày trước hay tuần trước).
        - BẮT BUỘC khớp từ khóa tên phòng/tên đường hoặc snippet nội dung.
        - BẮT BUỘC link bài viết phải thuộc đúng nhóm này (không nhận vơ link nhóm khác).
        """
        def log(msg: str):
            if log_callback:
                log_callback(msg)

        # Tính tuổi của bài viết cần tìm (tính bằng giờ kể từ thời điểm gửi bài)
        post_age_hours = 24.0
        if post_created_at:
            try:
                import datetime as _dt_calc
                c_dt = None
                for _fmt in ("%H:%M:%S %d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
                    try:
                        c_dt = _dt_calc.datetime.strptime(post_created_at.strip()[:19], _fmt)
                        break
                    except Exception:
                        pass
                if c_dt:
                    post_age_hours = max(0.0, (_dt_calc.datetime.now() - c_dt).total_seconds() / 3600.0)
            except Exception:
                pass

        try:
            # 0. Kiểm tra an toàn: Trang web bắt buộc phải đang ở trong đúng nhóm này
            group_slug = clean_group_url.rstrip("/").split("/")[-1].lower()
            curr_url = (fb_page.url or "").lower()
            if group_slug not in curr_url and "/groups/" not in curr_url:
                log(f"   ⚠️ URL hiện tại ({curr_url[:50]}...) đã bị điều hướng khỏi nhóm {group_slug} -> Hủy xác minh.")
                return None

            clean_kws = [k.strip().lower() for k in (keywords or []) if len(k.strip()) >= 3 and k.strip().lower() not in ["đường", "quận", "phường", "cho", "thuê", "phòng", "nhà", "biến", "thể"]]
            clean_snip = (snippet or "").strip().lower()[:35]

            # CHIẾN LƯỢC 1: Tìm qua nút/link 'Xem trong nhóm' (Đặc trưng của trang my_posted_content)
            xem_links = fb_page.locator("a:has-text('Xem trong nhóm'), a[href*='multi_permalinks='], a[href*='/posts/']")
            xem_count = await xem_links.count()
            if xem_count > 0:
                for idx in range(min(xem_count, 6)):
                    try:
                        link_el = xem_links.nth(idx)
                        href = await link_el.get_attribute("href") or ""
                        parent_text = await link_el.evaluate('''el => {
                            // 1. Tìm thẻ bài viết chuẩn trong Facebook
                            let card = el.closest('div[role="article"]') || el.closest('div[role="feed"] > div');
                            if (card && card.innerText && card.innerText.length > 50) {
                                return card.innerText;
                            }
                            // 2. Leo lên cây DOM cho tới khi gom đủ toàn bộ nội dung bài viết
                            let curr = el;
                            for (let i = 0; i < 25; i++) {
                                if (!curr.parentElement) break;
                                curr = curr.parentElement;
                                if (curr.innerText && curr.innerText.length > 250) {
                                    return curr.innerText;
                                }
                            }
                            return curr ? (curr.innerText || '') : '';
                        }''')
                        clean_card = re.sub(r'[\u200B-\u200D\uFEFF\u034F\xa0]', ' ', parent_text.lower())

                        m = re.search(r'(?:multi_permalinks=|/posts/|/permalink/|story_fbid=|pcb\.)(\d+)', href)
                        found_pid = m.group(1) if m else ""

                        # BẢO VỆ 4: Link không được thuộc nhóm khác
                        if "facebook.com/groups/" in href and group_slug not in href.lower():
                            continue

                        # ƯU TIÊN CAO NHẤT: Khớp chính xác ID bài viết đã bắt được qua mạng lúc Đăng bài
                        if expected_post_id and found_pid and str(expected_post_id).strip() == str(found_pid).strip():
                            log(f"   🎯 ĐỐI CHIẾU TRÙNG KHỚP 100% POST ID: {found_pid}!")
                            return f"{clean_group_url}/posts/{found_pid}/"

                        # BẢO VỆ 1: Bắt buộc bài viết của chính bạn
                        # Nếu đang ở my_posted_content, Facebook đảm bảo 100% đây là bài của tài khoản đang đăng nhập
                        in_my_posted_tab = "my_posted_content" in (fb_page.url or "")
                        _owner_names = ["đoản ngọc thanh", "đoàn ngọc thanh", "doan ngoc thanh", "ngọc thanh", "thanh đoàn", "thanh ordinary", "0767"]
                        for _an in (author_names or []):
                            _an_clean = str(_an or "").strip().lower()
                            if len(_an_clean) >= 3 and _an_clean not in _owner_names:
                                _owner_names.append(_an_clean)
                        is_my_post = in_my_posted_tab or any(name in clean_card for name in _owner_names)
                        if not is_my_post:
                            continue

                        # BẢO VỆ 2: Kiểm tra thời gian
                        # Tuyệt đối KHÔNG dùng "tháng " hay "thg " riêng lẻ vì Facebook VN viết "29 Tháng 11" sẽ bị hiểu nhầm là cũ!
                        old_time_signals = [
                            "ngày trước", "hôm qua", "tuần trước", "tháng trước", "năm trước",
                            "yesterday", "days ago", "weeks ago", "months ago", "years ago"
                        ]
                        is_definitely_old = any(t in clean_card for t in old_time_signals)
                        has_fresh_time = any(f in clean_card for f in [
                            "vừa xong", "vài giây", "just now", "phút", "min", "giờ", "hour", "hôm nay", "today"
                        ])

                        if not recheck_mode:
                            if is_definitely_old and not has_fresh_time:
                                continue
                            if allow_hours:
                                is_fresh = has_fresh_time
                            else:
                                is_fresh = any(f in clean_card for f in ["vừa xong", "vài giây", "just now", "1 phút", "2 phút", "3 phút", "4 phút", "5 phút", "10 phút", "1m", "2m", "3m", "4m", "5m"])
                            if not is_fresh:
                                continue
                        else:
                            # Recheck mode:
                            if post_age_hours <= 24:
                                if is_definitely_old and not has_fresh_time:
                                    continue
                            else:
                                if is_definitely_old and not has_fresh_time:
                                    continue

                        # BẢO VỆ 3: Bắt buộc khớp từ khóa độc nhất (tên đường/căn phòng) hoặc snippet
                        matched_content = False
                        if expected_post_id and found_pid and str(expected_post_id).strip() == str(found_pid).strip():
                            matched_content = True
                        elif clean_snip and len(clean_snip) >= 8 and clean_snip in clean_card:
                            matched_content = True
                        elif clean_kws and any(k in clean_card for k in clean_kws):
                            matched_content = True
                        elif in_my_posted_tab and idx == 0 and not is_definitely_old:
                            # Trên tab my_posted_content, bài đầu tiên (idx=0) luôn là bài mới nhất
                            # Nếu bài không có dấu hiệu ngày cũ thì chính là bài vừa được Admin duyệt
                            # (Kể cả khi Facebook thu gọn nội dung dài sau nút '... Xem thêm')
                            matched_content = True
                            log(f"   🎯 Nhận diện chính xác bài viết mới nhất vừa duyệt trong nhóm! ID: {found_pid}")

                        if not matched_content:
                            continue

                        m = re.search(r'(?:multi_permalinks=|/posts/|/permalink/|story_fbid=|pcb\.)(\d+)', href)
                        if m:
                            post_id = m.group(1)
                            log(f"   ✅ Đã xác minh chính xác bài viết mới trên nhóm! ID: {post_id}")
                            return f"{clean_group_url}/posts/{post_id}/"
                    except Exception:
                        pass

            # CHIẾN LƯỢC 2: Tìm qua các thẻ div[role='article'] trên bảng tin nhóm
            cards = fb_page.locator("div[role='feed'] > div, div[role='article']")
            count = await cards.count()
            if count == 0:
                return None

            max_cards = 5 if recheck_mode else 3

            for idx in range(min(count, max_cards)):
                card = cards.nth(idx)
                try:
                    card_text = (await card.inner_text()).lower()
                except Exception:
                    continue

                clean_card = re.sub(r'[\u200B-\u200D\uFEFF\u034F\xa0]', ' ', card_text)

                # BẢO VỆ 1: Bắt buộc bài viết của chính bạn (khớp đúng nick đang kiểm tra)
                _owner_names_s2 = ["đoản ngọc thanh", "đoàn ngọc thanh", "doan ngoc thanh", "thanh ordinary", "0767"]
                for _an in (author_names or []):
                    _an_clean = str(_an or "").strip().lower()
                    if len(_an_clean) >= 3 and _an_clean not in _owner_names_s2:
                        _owner_names_s2.append(_an_clean)
                is_my_post = any(name in clean_card for name in _owner_names_s2)
                if not is_my_post:
                    continue

                old_time_signals = [
                    "ngày trước", "hôm qua", "tuần trước", "tháng trước", "năm trước",
                    "yesterday", "days ago", "weeks ago", "months ago", "years ago"
                ]
                has_fresh_time = any(f in clean_card for f in [
                    "vừa xong", "vài giây", "just now", "phút", "min", "giờ", "hour", "hôm nay", "today"
                ])

                if not recheck_mode:
                    is_definitely_old = any(t in clean_card for t in old_time_signals)
                    if is_definitely_old and not has_fresh_time:
                        log(f"   ↳ Bỏ qua thẻ bài viết #{idx+1} vì có dấu hiệu ngày cũ.")
                        continue

                    if allow_hours:
                        is_fresh = has_fresh_time
                    else:
                        is_fresh = any(f in clean_card for f in [
                            "vừa xong", "vài giây", "just now",
                            "1 phút", "2 phút", "3 phút", "4 phút", "5 phút", "10 phút",
                            "1m", "2m", "3m", "4m", "5m"
                        ])
                    if not is_fresh:
                        log(f"   ↳ Bỏ qua thẻ bài viết #{idx+1} vì không phải bài viết vừa mới đăng.")
                        continue
                else:
                    # Recheck mode: Tuyệt đối không nhận bài cũ hơn thời điểm tạo bài
                    if post_age_hours <= 24:
                        is_very_old = any(t in clean_card for t in old_time_signals)
                        if is_very_old and not has_fresh_time:
                            log(f"   ↳ Bỏ qua thẻ bài viết #{idx+1} vì là bài cũ từ hôm qua/nhiều ngày trước.")
                            continue
                    else:
                        is_very_old = any(t in clean_card for t in old_time_signals)
                        if is_very_old and not has_fresh_time:
                            log(f"   ↳ Bỏ qua thẻ bài viết #{idx+1} vì quá cũ.")
                            continue

                # 3. Kiểm tra tính trùng khớp nội dung (BẮT BUỘC khớp tên phòng/đường hoặc đoạn trích)
                matched_content = False
                if clean_snip and len(clean_snip) >= 12 and clean_snip in clean_card:
                    matched_content = True
                elif clean_kws and any(k in clean_card for k in clean_kws):
                    matched_content = True

                if not matched_content:
                    log(f"   ↳ Bỏ qua thẻ bài viết #{idx+1} vì nội dung không khớp căn phòng vừa đăng.")
                    continue

                # 4. Tìm link permalink bên trong chính thẻ bài viết này
                links = card.locator("a:has-text('Xem trong nhóm'), a[href*='multi_permalinks='], a[href*='/posts/']")
                l_count = await links.count()
                for li in range(l_count):
                    try:
                        href = await links.nth(li).get_attribute("href")
                        if not href:
                            continue
                        # BẢO VỆ CHÉO: Tuyệt đối không lấy link của nhóm khác
                        if "facebook.com/groups/" in href and group_slug not in href.lower():
                            continue
                        m = re.search(r'(?:multi_permalinks=|/posts/|/permalink/|story_fbid=|pcb\.)(\d+)', href)
                        if m:
                            post_id = m.group(1)
                            log(f"   ✅ Đã xác minh chính xác bài viết mới trên nhóm! ID: {post_id}")
                            return f"{clean_group_url}/posts/{post_id}/"
                    except Exception:
                        pass

            return None
        except Exception as e:
            log(f"⚠️ Lỗi xác minh bài duyệt: {e}")
            return None

    async def _post_single_group(
        self,
        tyra_page,
        btn,
        group_name: str,
        current_active_template: str,
        current_active_district: str,
        valid_images: list,
        clean_fallback: str,
        actual_posted_count: int,
        total_target: int,
        log: Callable[[str], None],
        enable_anti_fingerprint: bool = True,
        session_id: str = "default",
        group_seq_index: int = 0,
        target_context: Optional[BrowserContext] = None,
        target_group_url: Optional[str] = None,
        is_tyra_template_active: bool = True,
        account_id: str = "nick1"
    ) -> Tuple[bool, str]:
        """Thực hiện quy trình 7 bước đăng bài cho một nhóm Facebook cụ thể (hỗ trợ đa nick & biến thiên ảnh chống spam)"""
        is_successful_post = False
        post_url = ""
        clean_group_url = ""
        fb_page = None
        use_external_context = target_context and target_context != self.context

        try:
            update_tracker(
                location="🏢 Tại App Tyrahome",
                current_step_id=1,
                current_step_name="🏢 Chuẩn bị Tyra",
                action_detail=f"Đang chuẩn bị đăng nhóm: {group_name}...",
                posted_count=actual_posted_count,
                current_group=group_name,
                current_template=current_active_template,
                current_district=current_active_district
            )

            # BUGFIX: phải dùng context của chính nick này, không phải self.context
            # (nếu dùng self.context thì tab Facebook của nick2/3 sẽ không được phát hiện)
            active_ctx = target_context or self.context
            pages_before = set(active_ctx.pages)
            if btn and is_tyra_template_active:
                await btn.click()

            # Trích xuất nội dung bài viết:
            copied_text = ""
            # CHỈ ĐỌC CLIPBOARD TYRA KHI: Mẫu này thực sự tồn tại & được chọn thành công trên web Tyrahome
            if is_tyra_template_active and tyra_page and btn:
                try:
                    copied_text = await tyra_page.evaluate("navigator.clipboard.readText()")
                    if copied_text and len(copied_text.strip()) >= 20:
                        log(f"📋 Đã sao chép nội dung đã spin từ Tyrahome ({len(copied_text)} ký tự)")
                        update_tracker(last_spun_content=copied_text)
                except Exception as clip_err:
                    log(f"⚠️ Đọc clipboard từ Tyra: {clip_err}")

            # NẾU MẪU ĐƯỢC QUẢN LÝ TRỰC TIẾP TRÊN MÁY MAC (KHO MẪU) HOẶC CLIPBOARD TRỐNG:
            if not is_tyra_template_active or not copied_text or len(copied_text.strip()) < 20:
                if clean_fallback:
                    copied_text = clean_fallback
                    log(f"📝 Sử dụng nội dung biến thể Spin AI của Mẫu '{current_active_template}' ({len(copied_text)} ký tự)")
                    update_tracker(last_spun_content=copied_text)

            # Xác định trang Facebook mở ra
            if btn:
                for _ in range(40):
                    pages_after = set(active_ctx.pages)
                    diff = pages_after - pages_before
                    if diff:
                        fb_page = diff.pop()
                        break
                    await asyncio.sleep(0.15)

            def _normalize_fb_url(u: str) -> str:
                if not u:
                    return ""
                u = u.strip()
                if u.startswith("http://"):
                    u = "https://" + u[7:]
                if u.startswith("https://facebook.com"):
                    u = "https://www.facebook.com" + u[20:]
                elif u.startswith("facebook.com"):
                    u = "https://www.facebook.com" + u[12:]
                return u

            # Chuyển bước sang Bước 2: Mở Nhóm FB trước khi gọi goto
            update_tracker(
                location=f"🌐 Nhóm FB: {group_name}",
                current_step_id=2,
                current_step_name="🌐 Mở Nhóm FB",
                action_detail=f"Đang mở trang nhóm Facebook: {group_name}..."
            )

            async def _safe_goto_fb(page: Page, url: str):
                normalized = _normalize_fb_url(url)
                urls_to_try = [
                    normalized,
                    normalized
                ]
                last_err = None
                for idx, u in enumerate(urls_to_try):
                    try:
                        await page.goto(u, wait_until="domcontentloaded", timeout=22000)
                        return True
                    except Exception as err:
                        last_err = err
                        err_str = str(err)
                        if "ERR_NAME_NOT_RESOLVED" in err_str or "ERR_CONNECTION_RESET" in err_str or "ERR_INTERNET_DISCONNECTED" in err_str:
                            log(f"⚠️ Mạng/DNS đang kết nối lại ({err_str.splitlines()[0][:60]}). Thử lại lần {idx + 2}...")
                            await asyncio.sleep(2.5)
                        else:
                            raise err
                if last_err:
                    raise last_err
                return False

            # Nếu dùng context riêng của nick khác (Nick 2 hoặc Nick 3 trong ma trận)
            if use_external_context:
                target_url_to_open = _normalize_fb_url(target_group_url)
                if fb_page and not target_url_to_open:
                    target_url_to_open = _normalize_fb_url(fb_page.url)
                if fb_page and not fb_page.is_closed():
                    await fb_page.close()
                    fb_page = None

                if target_url_to_open:
                    log(f"🌐 Đang mở nhóm trên trình duyệt của nick riêng biệt: {target_url_to_open[:45]}...")
                    if target_context.pages and target_context.pages[0].url == "about:blank":
                        fb_page = target_context.pages[0]
                    else:
                        fb_page = await target_context.new_page()
                    await _safe_goto_fb(fb_page, target_url_to_open)
                else:
                    log("⚠️ Không có link nhóm hợp lệ để mở trên nick phụ.")
                    return False, ""

            if not fb_page:
                if target_group_url:
                    active_ctx = target_context or self.context
                    if active_ctx.pages and active_ctx.pages[0].url == "about:blank":
                        fb_page = active_ctx.pages[0]
                    else:
                        fb_page = await active_ctx.new_page()
                    norm_url = _normalize_fb_url(target_group_url)
                    await _safe_goto_fb(fb_page, norm_url)
                else:
                    log("⚠️ Không phát hiện tab Facebook mới mở, tiếp tục nhóm sau.")
                    return False, ""

            log("🌐 Mở tab Facebook... Đang chuyển sang tab nhóm...")
            update_tracker(
                location=f"🌐 Nhóm FB: {group_name}",
                current_step_id=2,
                current_step_name="🌐 Mở Nhóm FB",
                action_detail=f"Đang tải trang nhóm Facebook: {group_name}..."
            )
            await fb_page.bring_to_front()
            try:
                await fb_page.wait_for_load_state("domcontentloaded", timeout=12000)
            except Exception:
                pass
            await asyncio.sleep(0.8)

            # Kiểm tra và tự động đăng nhập Facebook nếu hết phiên hoặc chưa đăng nhập
            # RETRY với BACKOFF: thử tối đa 3 lần (30s/60s/120s) thay vì bỏ lượt ngay lập tức
            active_ctx = target_context or self.context
            is_fb_ok = False
            for attempt in range(3):
                if self.account_login_statuses.get(account_id) in (FacebookLoginStatus.NEEDS_VERIFICATION, FacebookLoginStatus.ACCOUNT_MISMATCH):
                    log(f"🛑 [{account_id.upper()}] Tài khoản đang ở trạng thái {self.account_login_statuses.get(account_id)}. Dừng thử lại đăng nhập.")
                    is_fb_ok = False
                    break
                is_fb_ok = await self.ensure_facebook_logged_in(
                    fb_page,
                    group_url=fb_page.url,
                    account_id=account_id,
                    ctx=active_ctx,
                    log_callback=log
                )
                if is_fb_ok:
                    break
                if self.account_login_statuses.get(account_id) in (FacebookLoginStatus.NEEDS_VERIFICATION, FacebookLoginStatus.ACCOUNT_MISMATCH):
                    break
                is_linux_vps = sys.platform != "darwin" and not os.environ.get("DISPLAY")
                if is_linux_vps:
                    # Trên VPS không có session thì lập tức chuyển giao cho nick dự phòng, không đợi timeout
                    break
                if attempt < 2:
                    _bd = get_backoff_delay(attempt)
                    log(f"⚠️ Đăng nhập {account_id.upper()} thất bại (lần {attempt + 1}/3). Thử lại sau {_bd} giây...")
                    # Giữ nguyên session file để điều tra, không xoá tự động
                    pass
                    try:
                        await fb_page.close()
                    except Exception:
                        pass
                    fb_page = await active_ctx.new_page()
                    try:
                        await fb_page.goto(_normalize_fb_url(target_group_url or "https://www.facebook.com/"), wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        pass
                    await asyncio.sleep(_bd)

            if not is_fb_ok:
                # CƠ CHẾ TỰ ĐỘNG CỨU LƯỢT (enable_backup_nick_fallback) - VÔ HIỆU HOÁ HOÀN TOÀN TRÊN STAGING
                # Tuyệt đối không cho phép Nick 2 đăng thay thế Nick 1 khi chưa có cấu hình tường minh.
                # Tắt hoàn toàn fallback nick tự động nếu tài khoản gốc chưa xác thực danh tính.
                _enable_backup_nick_fallback = False
                try:
                    from matrix_manager import load_matrix_config as _lmc
                    _enable_backup_nick_fallback = bool(_lmc().get("enable_backup_nick_fallback", False))
                except Exception:
                    _enable_backup_nick_fallback = False

                # Trên Staging / Phase 2 Hardening: ép buộc tắt hoàn toàn để bảo đảm Account Isolation
                _enable_backup = False  # Hard disabled for staging isolation
                try:
                    if fb_page and not fb_page.is_closed():
                        await fb_page.close()
                except Exception:
                    pass
                log(f"⚠️ [BỎ QUA LƯỢT ĐĂNG] {account_id.upper()} chưa hoàn tất xác thực đăng nhập Facebook. Dừng đăng nhóm '{group_name}' để bảo đảm cô lập tài khoản.")
                try:
                    from telegram_notifier import notify_account_logged_out
                    _st_name = self.account_login_statuses.get(account_id)
                    _st_label = _st_name.name if hasattr(_st_name, "name") else str(_st_name or "LOGGED_OUT")
                    notify_account_logged_out(
                        account_id,
                        f"Tài khoản bị out / chưa xác thực ({_st_label}) khi đang đăng bài",
                        group_name=group_name,
                        district=current_active_district,
                    )
                except Exception:
                    pass
                add_tracker_result(
                    group_name=group_name,
                    status=f"⚠️ Bỏ qua: {account_id.upper()} chưa xác thực",
                    url=target_group_url or "",
                    post_type="failed",
                    failed_step_id=1,
                    template_name=current_active_template,
                    district=current_active_district,
                    nick_id=account_id
                )
                return False, ""

            clean_group_url = fb_page.url.split('?')[0].split('#')[0].rstrip('/')
            await self._show_page_hud(fb_page, f"🌐 [{account_id.upper()}] BƯỚC 2/7: ĐANG MỞ NHÓM '{group_name}'...", status="info")
            await self.dismiss_scraping_warning(fb_page, log_callback=log)

            # 1. Kiểm tra nếu trang nhóm không khả dụng hoặc bị khóa
            page_text = ""
            try:
                page_text = await fb_page.inner_text("body")
            except Exception:
                pass

            if any(msg in page_text for msg in ["Bạn hiện không xem được nội dung này", "Nội dung này hiện không khả dụng", "This content isn't available right now"]):
                log(f"⚠️ Nhóm '{group_name}' hiện không khả dụng (bị khóa, đã xóa hoặc tài khoản chưa có quyền truy cập). Bỏ qua nhóm này.")
                await self._show_page_hud(fb_page, f"⚠️ [{account_id.upper()}] BƯỚC 2/7 LỖI: NHÓM KHÔNG KHẢ DỤNG HOẶC BỊ KHÓA!", status="error")
                await asyncio.sleep(2.0)
                add_tracker_result(group_name, "⚠️ Không thể truy cập nhóm", clean_group_url, post_type="failed", failed_step_id=2, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                await fb_page.close()
                return False, ""

            # 2. Kiểm tra nếu tài khoản chưa tham gia nhóm
            join_btn = fb_page.locator("div[role='main'] div[role='button']:has-text('Tham gia nhóm'), div[role='main'] div[role='button']:has-text('Join group'), div[role='button'][aria-label='Tham gia nhóm'], div[role='button'][aria-label='Join group']").first
            if await join_btn.count() > 0 and await join_btn.is_visible(timeout=500):
                log(f"⚠️ Tài khoản chưa tham gia nhóm '{group_name}'. Đang tự động gửi yêu cầu tham gia...")
                await self._show_page_hud(fb_page, f"⚠️ [{account_id.upper()}] CHƯA VÀO NHÓM: ĐANG TỰ BẤM 'THAM GIA NHÓM'...", status="warning")
                try:
                    await self._check_and_join_group(fb_page, log_callback=log)
                    await self._show_page_hud(fb_page, f"📝 [{account_id.upper()}] ĐÃ GỬI XIN VÀO NHÓM (CHỜ ADMIN DUYỆT TV)", status="warning")
                    await asyncio.sleep(2.0)
                except Exception as auto_j_err:
                    log(f"⚠️ Thử tham gia nhóm: {auto_j_err}")
                add_tracker_result(group_name, "⚠️ Chưa vào nhóm (Chờ Admin duyệt)", clean_group_url, post_type="failed", failed_step_id=2, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                await fb_page.close()
                return False, ""

            human_agent = getattr(self, "human_agent", None) or HumanAgentSession()

            # 2.5. AI Agent lướt đọc nhóm tự nhiên trước khi mở khung soạn bài
            await human_agent.browse_group_before_post(
                fb_page, group_name=group_name, account_id=account_id, log=log
            )

            # 3. Mở khung tạo bài viết trên Facebook nhóm
            post_trigger_selectors = [
                "div[role='button']:has-text('Bạn viết gì đi')",
                "div[role='button']:has-text('Viết gì đó')",
                "div[role='button']:has-text('Tạo bài viết công khai')",
                "div[role='button']:has-text('Tạo bài viết')",
                "div[role='button']:has-text('Bạn đang nghĩ gì')",
                "div[role='button']:has-text('Write something')",
                "span:has-text('Bạn viết gì đi')",
                "span:has-text('Tạo bài viết công khai')",
                "div[role='main'] div[role='button']:has-text('Bạn viết gì đi')",
                "div[role='main'] div[role='button']:has-text('Viết gì đó')",
                "div[role='main'] div[role='button']:has-text('Tạo bài viết công khai')",
                "div[role='main'] div[role='button']:has-text('Tạo bài viết')",
                "div[role='main'] div[role='button']:has-text('Bạn đang nghĩ gì')",
                "div[data-pagelet*='Composer'] div[role='button']",
                "div[data-pagelet*='composer'] div[role='button']"
            ]

            composer_dialog = None
            combined_trigger_sel = ", ".join(post_trigger_selectors[:8])
            try:
                # Chờ Facebook React hydrate xong giao diện bảng tin nhóm (vượt qua màn hình splash screen)
                matched_el = await fb_page.wait_for_selector(combined_trigger_sel, state="visible", timeout=20000)
                if matched_el:
                    await human_agent.human_click_locator(
                        fb_page, matched_el, account_id=account_id, timeout_ms=3000
                    )
                    composer_dialog = await self._find_active_composer_dialog(fb_page, timeout_ms=5000)
                    if composer_dialog:
                        log("✅ Đã mở thành công khung soạn thảo bài viết (tương tác chuột tự nhiên)")
            except Exception:
                pass

            if not composer_dialog:
                for sel in post_trigger_selectors:
                    trigger = fb_page.locator(sel).first
                    try:
                        if await trigger.is_visible(timeout=1500):
                            await human_agent.human_click_locator(
                                fb_page, trigger, account_id=account_id, timeout_ms=3000
                            )
                            composer_dialog = await self._find_active_composer_dialog(fb_page, timeout_ms=5000)
                            if composer_dialog:
                                log(f"✅ Đã mở thành công khung soạn thảo bài viết ({sel})")
                                break
                    except Exception:
                        pass

            if not composer_dialog:
                try:
                    await human_agent.human_wheel_scroll(fb_page, 380, account_id=account_id)
                    await asyncio.sleep(1.0)
                    for sel in post_trigger_selectors:
                        trigger = fb_page.locator(sel).first
                        if await trigger.is_visible(timeout=1500):
                            await human_agent.human_click_locator(
                                fb_page, trigger, account_id=account_id, timeout_ms=3000
                            )
                            composer_dialog = await self._find_active_composer_dialog(fb_page, timeout_ms=5000)
                            if composer_dialog:
                                log(f"✅ Đã mở thành công khung soạn thảo bài viết ({sel})")
                                break
                except Exception:
                    pass

            if not composer_dialog:
                try:
                    base_d = os.path.dirname(os.path.abspath(__file__))
                    dbg_dir = os.path.join(base_d, "logs", "debug")
                    os.makedirs(dbg_dir, exist_ok=True)
                    snap_path = os.path.join(dbg_dir, f"composer_fail_{account_id}_{int(time.time())}.png")
                    await fb_page.screenshot(path=snap_path)
                    log(f"📸 [DEBUG] Đã lưu ảnh chụp lỗi mở ô soạn thảo: {os.path.basename(snap_path)} (URL: {fb_page.url})")
                except Exception:
                    pass
                log(f"⚠️ Không tìm thấy khung tạo bài viết trong nhóm '{group_name}' (nhóm có thể cần duyệt thành viên hoặc bị chặn đăng bài).")
                await self._show_page_hud(fb_page, f"⚠️ [{account_id.upper()}] BƯỚC 2/7: KHÔNG CÓ Ô TẠO BÀI (CẦN DUYỆT TV / BỊ CHẶN)", status="error")
                await asyncio.sleep(2.0)
                add_tracker_result(group_name, "⚠️ Không tìm thấy ô tạo bài (Cần duyệt TV)", clean_group_url, post_type="failed", failed_step_id=2, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                await fb_page.close()
                return False, ""

            dialog_scope = composer_dialog
            await self._show_page_hud(fb_page, f"✍️ [{account_id.upper()}] BƯỚC 2/7: ĐÃ MỞ KHUNG TẠO BÀI VIẾT!", status="success")

            async def _step_attach_photos():
                if not valid_images:
                    return
                from image_mutator import order_tiered_images
                images_to_upload = order_tiered_images(valid_images, group_index=group_seq_index)
                if enable_anti_fingerprint:
                    try:
                        images_to_upload = prepare_anti_fingerprint_batch(
                            valid_images,
                            session_id=session_id,
                            group_index=group_seq_index,
                            rotate_cover=True,
                            log_func=log
                        )
                    except Exception as mut_err:
                        log(f"⚠️ Biến thiên ảnh: {mut_err}. Tiếp tục với ảnh gốc đã phân tầng.")
                        images_to_upload = order_tiered_images(valid_images, group_index=group_seq_index)

                log(f"📷 Đính kèm {len(images_to_upload)} hình ảnh vào bài viết...")
                await self._show_page_hud(fb_page, f"📷 [{account_id.upper()}] BƯỚC 3/7: ĐANG TẢI {len(images_to_upload)} ẢNH PHÒNG CHỐNG AI...", status="info")
                update_tracker(
                    location=f"🌐 Nhóm FB: {group_name}",
                    current_step_id=3,
                    current_step_name="📷 Đính Kèm Ảnh",
                    action_detail=f"Đang tải {len(images_to_upload)} hình ảnh lên bài đăng..."
                )

                file_input = dialog_scope.locator("input[type='file']").first
                if await file_input.count() == 0:
                    file_input = fb_page.locator("div[role='dialog'] input[type='file']").first
                if await file_input.count() == 0:
                    file_input = fb_page.locator("input[type='file'][accept*='image']").last
                if await file_input.count() == 0:
                    file_input = fb_page.locator("input[type='file']").last

                files_attached = False

                if await file_input.count() > 0:
                    try:
                        await file_input.set_input_files(images_to_upload)
                        log(f"📤 Đã gửi {len(images_to_upload)} file ảnh trực tiếp vào trình duyệt (chặn mở Finder)...")
                        files_attached = True
                    except Exception as direct_err:
                        log(f"ℹ️ Nạp ảnh trực tiếp: {direct_err}")

                if not files_attached:
                    photo_btn_selectors = [
                        "div[aria-label='Ảnh/video']",
                        "div[aria-label*='Ảnh/video']",
                        "div[aria-label*='Photo/video']",
                        "div[aria-label*='Photo']",
                        "div[role='button']:has-text('Ảnh/video')",
                        "span:has-text('Ảnh/video')"
                    ]
                    for p_sel in photo_btn_selectors:
                        p_btn = dialog_scope.locator(p_sel).first
                        try:
                            if await p_btn.is_visible(timeout=1000):
                                log(f"🔘 Mở khu vực tải ảnh ({p_sel})...")
                                try:
                                    async with fb_page.expect_file_chooser(timeout=2500) as fc_info:
                                        await human_agent.human_click_locator(
                                            fb_page, p_btn, account_id=account_id, timeout_ms=1500
                                        )
                                    file_chooser = await fc_info.value
                                    await file_chooser.set_files(images_to_upload)
                                    log(f"📤 Đã nạp {len(images_to_upload)} file ảnh qua FileChooser!")
                                    files_attached = True
                                    break
                                except Exception:
                                    await human_agent.human_click_locator(
                                        fb_page, p_btn, account_id=account_id, timeout_ms=1000
                                    )
                                    await fb_page.wait_for_timeout(800)
                                    break
                        except Exception:
                            pass

                if not files_attached:
                    file_input = dialog_scope.locator("input[type='file']").first
                    if await file_input.count() == 0:
                        file_input = fb_page.locator("div[role='dialog'] input[type='file']").first
                    if await file_input.count() > 0:
                        try:
                            await file_input.set_input_files(images_to_upload)
                            log(f"📤 Đã gửi {len(images_to_upload)} file ảnh tới trình duyệt...")
                            files_attached = True
                        except Exception as upload_err:
                            log(f"⚠️ Trình duyệt từ chối nhiều file: {upload_err}. Đang thử nạp ảnh đầu tiên...")
                            try:
                                await file_input.set_input_files(images_to_upload[0])
                                log("✅ Đã nạp ảnh đại diện bài viết!")
                                files_attached = True
                            except Exception as single_err:
                                log(f"❌ Lỗi nạp ảnh: {single_err}")

                uploaded_ok = False
                for _w in range(15):
                    await fb_page.wait_for_timeout(1000)
                    blob_imgs = dialog_scope.locator("img[src^='blob:']")
                    b_count = await blob_imgs.count()
                    if b_count > 0:
                        log(f"✅ Đã gắn thành công {b_count} hình ảnh vào khung bài viết!")
                        await self._show_page_hud(fb_page, f"✅ [{account_id.upper()}] BƯỚC 3/7: ĐÃ GẮN {b_count} ẢNH VÀO BÀI VIẾT!", status="success")
                        uploaded_ok = True
                        break

                if not uploaded_ok:
                    log("⚠️ Đang chờ thêm để Facebook tải trọn vẹn bộ ảnh...")
                    await fb_page.wait_for_timeout(3000)

            async def _step_enter_text():
                log("📋 Nhập nội dung tự nhiên vào bài viết...")
                await self._show_page_hud(fb_page, f"✍️ [{account_id.upper()}] BƯỚC 4/7: ĐANG SOẠN BÀI VIẾT ({len(copied_text)} KÝ TỰ)...", status="info")
                update_tracker(
                    location=f"🌐 Nhóm FB: {group_name}",
                    current_step_id=4,
                    current_step_name="✍️ Dán Bài Viết",
                    action_detail="Đang mở khung soạn thảo và nhập nội dung tự nhiên...",
                    last_spun_content=copied_text
                )

                tb = await self._find_composer_textbox(fb_page, dialog_scope)
                if not tb:
                    log("❌ Không tìm thấy khung soạn thảo văn bản trong hộp thoại bài viết!")
                    await self._show_page_hud(fb_page, f"❌ [{account_id.upper()}] BƯỚC 4/7 LỖI: KHÔNG TÌM THẤY KHUNG SOẠN THẢO!", status="error")
                    await asyncio.sleep(2.0)
                    add_tracker_result(group_name, "⚠️ Không tìm thấy khung soạn thảo", clean_group_url, post_type="failed", failed_step_id=4, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                    await fb_page.close()
                    return None

                await fb_page.bring_to_front()
                await human_agent.human_click_locator(
                    fb_page, tb, account_id=account_id, timeout_ms=2500
                )
                await fb_page.wait_for_timeout(300)

                box_text = ""
                if copied_text:
                    try:
                        box_text = await human_agent.human_type_composer(
                            fb_page, tb, copied_text, account_id=account_id, log=log
                        )
                        await tb.dispatch_event("input")
                        await fb_page.wait_for_timeout(350)
                        box_text = (await tb.inner_text()).strip()
                    except Exception as ins_err:
                        log(f"⚠️ human_type_composer: {ins_err}")

                if len(box_text) < 10 and copied_text:
                    log("⚠️ Thử phương thức 2: Dán qua clipboard (Meta+v)...")
                    try:
                        await fb_page.evaluate("async (text) => { await navigator.clipboard.writeText(text); }", copied_text)
                    except Exception:
                        pass
                    await tb.focus()
                    await fb_page.keyboard.press("Meta+v")
                    await fb_page.wait_for_timeout(500)
                    await tb.dispatch_event("input")
                    await fb_page.wait_for_timeout(400)
                    box_text = (await tb.inner_text()).strip()

                if len(box_text) < 10 and copied_text:
                    log("⚠️ Thử phương thức 3: Phím tắt Control+v...")
                    await tb.focus()
                    await fb_page.keyboard.press("Control+v")
                    await fb_page.wait_for_timeout(500)
                    await tb.dispatch_event("input")
                    await fb_page.wait_for_timeout(400)
                    box_text = (await tb.inner_text()).strip()

                if len(box_text) < 10:
                    log(f"❌ CẢNH BÁO NGUY HIỂM: Khung bài viết không nhận được nội dung (độ dài: {len(box_text)})! HỦY ĐĂNG nhóm này để tránh đăng bài trống không có chữ!")
                    await self._show_page_hud(fb_page, f"❌ [{account_id.upper()}] BƯỚC 4/7 LỖI: BÀI VIẾT TRỐNG CHỮ! HỦY ĐĂNG AN TOÀN", status="error")
                    await asyncio.sleep(2.0)
                    add_tracker_result(group_name, "⚠️ Lỗi: Không thể dán nội dung", clean_group_url, post_type="failed", failed_step_id=4, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                    await fb_page.close()
                    return None

                log(f"✅ Đã soạn nội dung thành công ({len(box_text)} ký tự): '{box_text[:60]}...'")
                await self._show_page_hud(fb_page, f"✅ [{account_id.upper()}] BƯỚC 4/7: ĐÃ SOẠN {len(box_text)} KÝ TỰ BÀI VIẾT!", status="success")
                return tb

            # Luân phiên tự nhiên: khi viết chữ trước rồi nạp ảnh (~45%), khi nạp ảnh trước rồi viết chữ (~55%)
            write_first = human_agent.should_write_text_first()
            if write_first:
                textbox = await _step_enter_text()
                if not textbox:
                    return False, ""
                await human_agent.human_pause(0.5, 1.3, account_id=account_id)
                await _step_attach_photos()
                textbox = (await self._find_composer_textbox(fb_page, dialog_scope)) or textbox
            else:
                await _step_attach_photos()
                await human_agent.human_pause(0.4, 1.1, account_id=account_id)
                textbox = await _step_enter_text()
                if not textbox:
                    return False, ""

            # 6. BƯỚC BẤM NÚT ĐĂNG: Kiểm tra an toàn lần cuối
            log("🚀 Bấm nút ĐĂNG bài...")
            await self._show_page_hud(fb_page, f"🚀 [{account_id.upper()}] BƯỚC 5/7: BẤM NÚT 'ĐĂNG' VÀ CHỜ FACEBOOK NẠP...", status="info")
            update_tracker(
                location=f"🌐 Nhóm FB: {group_name}",
                current_step_id=5,
                current_step_name="🚀 Bấm Đăng Bài",
                action_detail="Đang bấm nút Đăng (Post) và chờ Facebook xử lý..."
            )

            tb_final_text = (await textbox.inner_text()).strip() if await textbox.count() > 0 else ""
            if len(tb_final_text) < 10:
                log("❌ CẢNH BÁO NGUY HIỂM: Khung bài viết không có chữ trước khi bấm Đăng! HỦY ĐĂNG nhóm này.")
                await self._show_page_hud(fb_page, f"❌ [{account_id.upper()}] BƯỚC 5/7 LỖI: BÀI VIẾT TRỐNG CHỮ TRƯỚC KHI ĐĂNG!", status="error")
                await asyncio.sleep(2.0)
                add_tracker_result(group_name, "⚠️ Hủy đăng: Không có chữ trong bài", clean_group_url, post_type="failed", failed_step_id=5, template_name=current_active_template, district=current_active_district, nick_id=account_id)
                await fb_page.close()
                return False, ""

            # =========================================================================
            # LỚP 0 (100% NETWORK INTERCEPTION PRO): Lắng nghe trực tiếp gói tin mạng
            # GraphQL CometGroupPostCreateMutation của Facebook Comet.
            # Ngay khi máy chủ Meta phản hồi HTTP 200 kèm story_fbid / post_id:
            # -> XÁC NHẬN BÀI ĐĂNG THÀNH CÔNG NGAY TRONG ~1 GIÂY!
            # -> KHÔNG phụ thuộc CSS/DOM, KHÔNG cuộn trang, KHÔNG chờ đợi vô nghĩa!
            # =========================================================================
            intercept_result = {
                "done": False,
                "is_pending": False,
                "post_id": None,
                "raw_text_preview": ""
            }
            intercept_event = asyncio.Event()

            async def _on_fb_post_response(resp):
                try:
                    if "graphql" in resp.url and resp.status == 200:
                        text = await resp.text()
                        is_mutation = any(sig in text for sig in [
                            "CometGroupPostCreateMutation",
                            "CometGroupPostCreate",
                            "group_post_create",
                            "GroupPostCreateMutation",
                            "story_create",
                            "CometStoryCreateMutation"
                        ]) or ("story_fbid" in text and ("group" in resp.url.lower() or "group" in text[:300].lower()))

                        if is_mutation:
                            # 1. Nhận diện trạng thái Chờ phê duyệt của Admin nhóm
                            is_pending = any(p in text for p in [
                                "requires_admin_approval",
                                "pending_post",
                                "PENDING_APPROVAL",
                                "pending_approval",
                                "APPROVAL_REQUIRED",
                                "PENDING_REVIEW",
                                "pending_story"
                            ])

                            # 2. Bóc tách story_fbid / post_id / legacy_fbid từ JSON Meta
                            found_id = None
                            m_ids = re.findall(r'"(?:story_fbid|legacy_fbid|post_id)":\s*(?:"(\d{8,})"|(\d{8,}))', text)
                            if m_ids:
                                for t1, t2 in m_ids:
                                    candidate = t1 or t2
                                    if candidate and len(candidate) >= 8:
                                        found_id = candidate
                                        break
                            if not found_id:
                                m_alt = re.findall(r'"id":\s*"(\d{10,})"', text)
                                if m_alt:
                                    found_id = m_alt[0]

                            intercept_result["done"] = True
                            intercept_result["is_pending"] = is_pending
                            intercept_result["post_id"] = found_id
                            intercept_result["raw_text_preview"] = text[:150]
                            intercept_event.set()
                except Exception:
                    pass

            fb_page.on("response", _on_fb_post_response)

            # 1. Rê chuột vào giữa hộp thoại rồi lăn chuột xuống tự nhiên để nút Đăng lộ diện
            try:
                vp = fb_page.viewport_size or {"width": 1366, "height": 768}
                await human_agent.move_mouse_naturally(
                    fb_page,
                    vp["width"] * random.uniform(0.42, 0.58),
                    vp["height"] * random.uniform(0.45, 0.65),
                    account_id=account_id,
                )
                await human_agent.human_wheel_scroll(fb_page, random.randint(260, 480), account_id=account_id, allow_read_back=False)
                await human_agent.human_pause(0.4, 0.85, account_id=account_id)
            except Exception:
                pass

            post_btn_selectors = [
                "div[aria-label='Đăng'][role='button']",
                "div[aria-label='Post'][role='button']",
                "div[aria-label='Đăng']",
                "div[aria-label='Post']",
                "div[role='button']:has-text('Đăng')",
                "div[role='button']:has-text('Post')",
                "button:has-text('Đăng')",
                "button:has-text('Post')",
                "div[role='button'] span:has-text('Đăng')",
                "div[role='button'] span:has-text('Post')",
                "span:text-is('Đăng')",
                "span:text-is('Post')"
            ]

            posted = False
            for sel in post_btn_selectors:
                # Quét trong dialog_scope trước, nếu không có quét tiếp trên toàn trang
                candidates = dialog_scope.locator(sel)
                cnt = await candidates.count()
                if cnt == 0:
                    candidates = fb_page.locator(f"div[role='dialog'] {sel}")
                    cnt = await candidates.count()
                if cnt == 0:
                    candidates = fb_page.locator(sel)
                    cnt = await candidates.count()

                if cnt == 0:
                    continue

                post_btn = candidates.last
                try:
                    await post_btn.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass

                # Chờ Facebook upload xong toàn bộ ảnh và kích hoạt nút Đăng (không còn aria-disabled="true")
                for _wait_dis in range(25):
                    is_dis = await post_btn.get_attribute("aria-disabled")
                    if is_dis != "true":
                        break
                    await fb_page.wait_for_timeout(400)

                await human_agent.human_pause(0.35, 0.85, account_id=account_id)
                clicked_post = await human_agent.human_click_locator(
                    fb_page, post_btn, account_id=account_id, timeout_ms=3000
                )
                if clicked_post:
                    posted = True
                    break

            if posted:
                log("⚡ [100% Network Interception] Đã bấm Đăng! Đang lắng nghe phản hồi gói tin CometGroupPostCreateMutation...")
                await self._show_page_hud(fb_page, f"⚡ [{account_id.upper()}] BƯỚC 5/7: ĐANG BẮT GÓI TIN GRAPHQL TỪ SERVER FACEBOOK...", status="info")

                # Chờ gói tin mạng phản hồi trực tiếp từ Meta (tối đa 12s, thông thường chỉ 1 - 2s)
                try:
                    await asyncio.wait_for(intercept_event.wait(), timeout=12.0)
                except asyncio.TimeoutError:
                    pass
                finally:
                    try:
                        fb_page.remove_listener("response", _on_fb_post_response)
                    except Exception:
                        pass

                detected_on_feed = False
                detected_pending_toast = False
                detected_post_id = intercept_result.get("post_id")
                post_url = None
                network_success = intercept_result.get("done", False)

                if network_success:
                    if intercept_result.get("is_pending", False):
                        detected_pending_toast = True
                        post_url = f"{clean_group_url}/my_pending_content"
                        log(f"⚡ [100% Network Interception] THÀNH CÔNG (~1s): Server Facebook xác nhận bài viết đưa vào hàng đợi CHỜ ADMIN DUYỆT (ID: {detected_post_id or 'pending'})!")
                    elif detected_post_id:
                        post_url = f"{clean_group_url}/posts/{detected_post_id}/"
                        detected_on_feed = True
                        log(f"⚡ [100% Network Interception] THÀNH CÔNG (~1s): Server Facebook xác nhận bài ĐÃ DUYỆT CÔNG KHAI! Story ID: {detected_post_id}")
                        log(f"🎉 Link bài viết chính thức: {post_url}")
                    else:
                        detected_on_feed = True
                        log("⚡ [100% Network Interception] Server Facebook xác nhận tạo bài thành công (HTTP 200 OK)!")
                else:
                    # DỰ PHÒNG CỰC KỲ HIẾM (FALLBACK): Nếu sau 12s không bắt được mutation mạng
                    log("ℹ️ Không bắt được mutation mạng sau 12s, kích hoạt kiểm tra dự phòng DOM...")
                    try:
                        await dialog_scope.wait_for(state="hidden", timeout=4000)
                    except Exception:
                        pass

                    page_text = await fb_page.inner_text("body")
                    clean_text = re.sub(r'[\u200B-\u200D\uFEFF\u034F\xa0]', ' ', page_text).lower()

                    if any(kw in clean_text for kw in ["chờ quản trị viên phê duyệt", "đang chờ phê duyệt", "chờ duyệt", "submitted and pending approval", "pending approval", "bài viết của bạn đã được gửi"]):
                        detected_pending_toast = True
                        log("📢 Facebook hiển thị thông báo: Bài viết đang chờ Quản trị viên phê duyệt.")
                    else:
                        feed_articles = fb_page.locator("div[role='feed'] div[role='article']")
                        if await feed_articles.count() > 0:
                            art_el = feed_articles.first
                            art_text = (await art_el.inner_text()).lower()
                            if any(t in art_text for t in ["vừa xong", "vài giây", "just now"]):
                                p_links = art_el.locator("a[href*='/posts/'], a[href*='multi_permalinks=']")
                                if await p_links.count() > 0:
                                    plink_href = await p_links.first.get_attribute("href")
                                    m_p = re.search(r'(?:multi_permalinks=|/posts/|/permalink/|pcb\.)(\d+)', plink_href or "")
                                    if m_p:
                                        detected_post_id = m_p.group(1)
                                        post_url = f"{clean_group_url}/posts/{detected_post_id}/"
                                        detected_on_feed = True
                                        log(f"🎉 Phát hiện bài viết công khai trên Feed: {post_url}")

                post_snippet = ""
                post_keywords = []
                if current_active_template:
                    post_keywords = extract_distinctive_template_keywords(current_active_template)

                text_for_search = copied_text
                if not text_for_search:
                    try:
                        text_for_search = await tyra_page.evaluate("navigator.clipboard.readText()")
                    except Exception:
                        pass

                if text_for_search:
                    raw_lines = [l.strip() for l in text_for_search.splitlines() if len(l.strip()) >= 3]
                    if raw_lines:
                        post_snippet = raw_lines[0][:60]
                        for line in raw_lines[:3]:
                            clean_l = re.sub(r'[^\w\s]', ' ', line).strip()
                            words = [w for w in clean_l.split() if len(w) >= 3 and w.lower() not in [
                                "chdv", "studio", "phòng", "thuê", "quận", "địa", "chỉ", "tọa", "độ", "giá", "liên", "hệ"
                            ]]
                            if words:
                                post_keywords.extend(words[:5])
                                for wi in range(len(words) - 1):
                                    post_keywords.append(f"{words[wi]} {words[wi+1]}")
                    phones = re.findall(r'0\d{8,10}', text_for_search)
                    post_keywords.extend(phones)

                seen_kw = set()
                unique_kws = []
                for k in post_keywords:
                    k_norm = k.strip().lower()
                    if k_norm and len(k_norm) >= 3 and k_norm not in seen_kw:
                        seen_kw.add(k_norm)
                        unique_kws.append(k.strip())
                post_keywords = unique_kws

                is_approved = detected_on_feed and bool(post_url)
                pending_url = f"{clean_group_url}/my_pending_content"

                # 4. XÁC ĐỊNH TRẠNG THÁI BÀI VIẾT VỪA ĐĂNG
                if detected_pending_toast:
                    log(f"📢 Facebook xác nhận bài viết đang chờ Quản trị viên phê duyệt.")
                    is_approved = False
                    post_url = pending_url
                elif not is_approved and not network_success:
                    # Chỉ kiểm tra my_posted_content khi KHÔNG BẮT ĐƯỢC từ gói tin mạng
                    posted_url = f"{clean_group_url}/my_posted_content"
                    log(f"🔍 Đang kiểm tra xem bài viết có hiển thị ngay không: {posted_url}...")
                    try:
                        await fb_page.goto(posted_url, wait_until="domcontentloaded", timeout=15000)
                        await fb_page.wait_for_timeout(2500)
                        verified_url = await self._find_verified_approved_post(
                            fb_page=fb_page,
                            clean_group_url=clean_group_url,
                            keywords=post_keywords,
                            snippet=post_snippet,
                            log_callback=log
                        )
                        if verified_url:
                            post_url = verified_url
                            m_id = re.search(r'/posts/(\d+)/', post_url)
                            detected_post_id = m_id.group(1) if m_id else detected_post_id
                            is_approved = True
                            log(f"🎉 Bài viết nhóm '{group_name}' ĐÃ ĐƯỢC DUYỆT CÔNG KHAI NGAY! Link: {post_url}")
                        else:
                            log(f"ℹ️ Bài viết vừa đăng đang ở trạng thái Chờ duyệt (Admin nhóm đang xét duyệt).")
                    except Exception as post_err:
                        log(f"⚠️ Kiểm tra posted content: {post_err}")

                if is_approved and post_url:
                    log(f"🎉 BÀI VIẾT ĐÃ ĐƯỢC DUYỆT CÔNG KHAI NGAY! Link chuẩn: {post_url}")
                    log("📊 Dán link chuẩn vào Tyrahome báo bài ghi nhận KPI...")
                    update_tracker(
                        location="🏢 Tại App Tyrahome",
                        current_step_id=6,
                        current_step_name="📊 Báo Bài KPI",
                        action_detail="Đang copy link bài viết vừa đăng và dán vào Tyrahome để tính KPI..."
                    )
                    await self._show_page_hud(fb_page, f"🎉 [{account_id.upper()}] BƯỚC 6/7: ĐĂNG THÀNH CÔNG! ĐÃ TÍNH KPI", status="success")
                    await asyncio.sleep(1.5)
                    if tyra_page and not tyra_page.is_closed():
                        try:
                            await tyra_page.bring_to_front()
                            await tyra_page.evaluate(f"navigator.clipboard.writeText('{post_url}')")
                            await tyra_page.keyboard.press("Meta+v")
                            await tyra_page.wait_for_timeout(2000)
                            log("🎉 KPI đã được cập nhật thành công trên Tyrahome!")
                        except Exception as paste_err:
                            log(f"ℹ️ Dán Tyrahome: {paste_err}")
                    else:
                        log("🎉 KPI đã được lưu vết tự động vào hệ thống!")
                    await human_agent.linger_after_post(fb_page, account_id=account_id, log=log)
                    if fb_page and not fb_page.is_closed():
                        try:
                            await fb_page.close()
                        except Exception:
                            pass
                    add_tracker_result(
                        group_name=group_name,
                        status="✅ Đã duyệt tự động & Tính KPI",
                        url=post_url,
                        post_type="approved",
                        clean_group_url=clean_group_url,
                        post_id=detected_post_id,
                        post_keywords=post_keywords,
                        snippet=post_snippet,
                        template_name=current_active_template,
                        district=current_active_district,
                        nick_id=account_id,
                        slot_id=session_id
                    )
                    return True, post_url

                else:
                    log(f"⏳ Nhóm '{group_name}' chưa duyệt ngay ➔ Hiện trạng thái: ĐANG CHỜ DUYỆT")
                    log(f"🔗 Link theo dõi chờ duyệt: {pending_url}")
                    update_tracker(
                        location="🏢 Tại App Tyrahome",
                        current_step_id=6,
                        current_step_name="📊 Báo Bài KPI",
                        action_detail=f"⏳ Bài viết nhóm '{group_name}' đang chờ Admin duyệt. Hệ thống sẽ tự động đổi sang 'Đã duyệt' ngay khi Admin phê duyệt!",
                        current_template=current_active_template,
                        current_district=current_active_district
                    )
                    await self._show_page_hud(fb_page, f"⏳ [{account_id.upper()}] BƯỚC 6/7: BÀI ĐANG CHỜ ADMIN DUYỆT (ĐÃ LƯU LINK)", status="warning")
                    await asyncio.sleep(1.5)
                    if tyra_page and not tyra_page.is_closed():
                        try:
                            await tyra_page.bring_to_front()
                            await tyra_page.evaluate(f"navigator.clipboard.writeText('{pending_url}')")
                            await tyra_page.keyboard.press("Meta+v")
                            await tyra_page.wait_for_timeout(1500)
                            log("📝 Đã dán link chờ duyệt vào Tyrahome để lưu vết KPI!")
                        except Exception:
                            pass
                    else:
                        log("📝 Đã lưu vết link bài viết chờ duyệt vào hệ thống!")
                    await human_agent.linger_after_post(fb_page, account_id=account_id, log=log)
                    if fb_page and not fb_page.is_closed():
                        try:
                            await fb_page.close()
                        except Exception:
                            pass
                    add_tracker_result(
                        group_name=group_name,
                        status="⏳ Chưa duyệt (Chờ Admin)",
                        url=pending_url,
                        post_type="pending",
                        clean_group_url=clean_group_url,
                        post_id=detected_post_id,
                        post_keywords=post_keywords,
                        snippet=post_snippet,
                        template_name=current_active_template,
                        district=current_active_district,
                        nick_id=account_id,
                        slot_id=session_id
                    )
                    return True, pending_url

            else:
                log("⚠️ Không tìm thấy nút Đăng.")
                await self._show_page_hud(fb_page, f"⚠️ [{account_id.upper()}] BƯỚC 5/7 LỖI: KHÔNG TÌM THẤY NÚT ĐĂNG!", status="error")
                await asyncio.sleep(2.0)
                add_tracker_result(
                    group_name=group_name,
                    status="⚠️ Không tìm thấy nút Đăng",
                    url=clean_group_url,
                    post_type="failed",
                    clean_group_url=clean_group_url,
                    failed_step_id=5,
                    template_name=current_active_template,
                    district=current_active_district,
                    nick_id=account_id,
                    slot_id=session_id
                )
                await fb_page.close()
                return False, ""

        except Exception as ex:
            log(f"❌ Xảy ra sự cố tại nhóm này: {str(ex)}")
            curr_url = clean_group_url if clean_group_url else ""
            try:
                if fb_page and not fb_page.is_closed():
                    await self._show_page_hud(fb_page, f"❌ [{account_id.upper()}] SỰ CỐ: {str(ex)[:35]}", status="error")
                    await asyncio.sleep(2.0)
            except Exception:
                pass
            add_tracker_result(
                group_name=group_name,
                status=f"❌ Lỗi: {str(ex)[:35]}",
                url=curr_url,
                post_type="failed",
                clean_group_url=curr_url,
                template_name=current_active_template,
                district=current_active_district,
                nick_id=account_id,
                slot_id=session_id
            )
            try:
                if fb_page and not fb_page.is_closed():
                    await fb_page.close()
            except Exception:
                pass
            return False, ""

    async def post_to_facebook_groups(
        self,
        target_districts: List[str],
        allow_general: bool = True,
        mandatory_always: bool = True,
        max_groups: int = 15,
        delay_min: int = 60,
        delay_max: int = 90,
        image_paths: Optional[List[str]] = None,
        selected_group_names: Optional[List[str]] = None,
        selected_group_indices: Optional[List[int]] = None,
        selected_template_name: Optional[str] = None,
        fallback_content: Optional[str] = None,
        is_multi_template: bool = False,
        district_template_map: Optional[dict] = None,
        stages: Optional[List[dict]] = None,
        route_mode: str = "round_robin",
        enable_anti_fingerprint: bool = True,
        log_callback: Optional[Callable[[str], None]] = None,
        account_id: Optional[str] = None
    ):
        """Quy trình duyệt nhóm theo bộ lọc Quận và đăng bài trực tiếp"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        running_account_id = (account_id or getattr(self, "account_id", None) or "nick1").lower().strip()

        # --- PREFLIGHT PROBE KIỂM TRA ĐĂNG NHẬP VÀ DANH TÍNH TÀI KHOẢN (TASK 6) ---
        # 1. Kiểm tra status trong accounts_config.json: nếu là needs_check, abort ngay lập tức.
        try:
            from multi_account_manager import load_accounts_config
            accs = load_accounts_config()
            acc_info = next((a for a in accs if a.get("id") == running_account_id), None)
            if acc_info and acc_info.get("status") in ("needs_check", "NEEDS_CHECK"):
                log(f"🛑 [PREFLIGHT ABORT] Tài khoản {running_account_id.upper()} đang ở trạng thái 'needs_check' ({acc_info.get('status_label') or 'cần kiểm tra'}). Hủy chiến dịch ngay lập tức để bảo vệ an toàn tài khoản.")
                stop_tracker(f"🛑 Preflight thất bại: {running_account_id.upper()} needs_check")
                return
        except Exception as e_cfg:
            log(f"⚠️ [PREFLIGHT] Lỗi kiểm tra cấu hình tài khoản {running_account_id}: {e_cfg}")

        # 2. Chạy preflight login probe nhanh qua browser context
        active_ctx = getattr(self, "context", None)
        if active_ctx:
            # 2a. Kiểm tra session_identity (actual UID vs expected UID)
            probe_c_user = None
            try:
                probe_cookies = await active_ctx.cookies("https://www.facebook.com")
                probe_c_user = next((str(c.get("value", "")).strip() for c in probe_cookies if c.get("name") == "c_user"), None)
            except Exception as e_cks:
                log(f"⚠️ [PREFLIGHT] Lỗi đọc cookie Facebook: {e_cks}")

            if not probe_c_user:
                self.account_login_statuses[running_account_id] = FacebookLoginStatus.UNKNOWN
                log(f"🛑 [PREFLIGHT ABORT] Không tìm thấy cookie c_user trong context của {running_account_id.upper()}. Hủy chiến dịch ngay lập tức (Fail-Closed).")
                stop_tracker(f"🛑 Preflight thất bại: {running_account_id.upper()} thiếu c_user")
                return

            id_ok = self._check_session_identity(running_account_id, probe_c_user, log)
            if not id_ok:
                self.account_login_statuses[running_account_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
                log(f"🛑 [PREFLIGHT ABORT] Danh tính phiên Facebook của {running_account_id.upper()} không khớp hoặc bị từ chối (UID: {probe_c_user}). Hủy chiến dịch ngay lập tức.")
                stop_tracker(f"🛑 Preflight thất bại: {running_account_id.upper()} mismatch UID")
                return

            # 2b. Kiểm tra UI DOM với get_login_status
            probe_status = FacebookLoginStatus.UNKNOWN
            probe_page = None
            try:
                probe_page = await active_ctx.new_page()
                await probe_page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
                await probe_page.wait_for_timeout(2000)
                await self.dismiss_scraping_warning(probe_page, log_callback=log)
                probe_status = await self.get_login_status(probe_page, ctx=active_ctx, timeout_ms=5000)
            except Exception as probe_err:
                log(f"⚠️ [PREFLIGHT] Lỗi kết nối thăm dò UI Facebook: {probe_err}")
                probe_status = FacebookLoginStatus.UNKNOWN
            finally:
                if probe_page:
                    try:
                        await probe_page.close()
                    except Exception:
                        pass

            if probe_status != FacebookLoginStatus.LOGGED_IN:
                self.account_login_statuses[running_account_id] = probe_status
                log(f"🛑 [PREFLIGHT ABORT] Trạng thái đăng nhập Facebook của {running_account_id.upper()} là {probe_status.name} (không phải LOGGED_IN). Hủy chiến dịch ngay lập tức.")
                stop_tracker(f"🛑 Preflight thất bại: {probe_status.name}")
                return

            self.account_login_statuses[running_account_id] = FacebookLoginStatus.LOGGED_IN
            log(f"✅ [PREFLIGHT OK] {running_account_id.upper()} đã xác thực danh tính và phiên đăng nhập Facebook thành công.")

        session_id = f"sess_{int(time.time())}_{random.randint(100, 999)}"
        try:
            cleanup_old_mutated_images(24)
        except Exception:
            pass

        current_active_template = selected_template_name or ""
        current_active_district = ""

        def resolve_group_template_and_district(g_name: str):
            if not is_multi_template or not district_template_map:
                return selected_template_name or "", ""
            g_dists = identify_districts(g_name)
            # Ưu tiên giữ nguyên quận hiện tại nếu nhóm thuộc nhiều quận bao gồm quận đang kích hoạt
            if current_active_district and (current_active_district in g_dists or is_group_in_district(g_name, current_active_district)):
                if current_active_district in district_template_map:
                    return district_template_map[current_active_district], current_active_district
            for d, tpl in district_template_map.items():
                if d in g_dists or is_group_in_district(g_name, d):
                    return tpl, d
            first_d = list(district_template_map.keys())[0]
            return district_template_map[first_d], first_d

        tyra_page = None
        # Xác định nguồn mẫu: nếu mẫu nằm trong Kho Mẫu Nội Bộ (templates_config.json) thì
        # không cần mở Tyrahome, chạy đăng bài trực tiếp từ kho cục bộ.
        source_is_custom = False
        if selected_template_name:
            source_is_custom = find_canonical_template(selected_template_name) is not None
        elif is_multi_template and district_template_map:
            first_tpl = list(district_template_map.values())[0] if district_template_map else ""
            source_is_custom = find_canonical_template(first_tpl) is not None

        if not source_is_custom:
            log("🏢 Đang kết nối mẫu bài viết trên Tyrahome...")
            tyra_page = await self.get_or_open_tyra_page(log_callback=log)
            if tyra_page:
                await tyra_page.bring_to_front()
                await tyra_page.wait_for_timeout(2000)
                await self.ensure_logged_in(tyra_page, log_callback=log)
                try:
                    auto_paste_btn = tyra_page.locator("button:has-text('Bật tự dán link'), span:has-text('Bật tự dán link')")
                    if await auto_paste_btn.is_visible():
                        log("⚙️ Kích hoạt: 'Bật tự dán link' để tự ghi nhận KPI.")
                        await auto_paste_btn.click()
                        await tyra_page.wait_for_timeout(1000)
                except Exception:
                    pass
        else:
            log("🏠 Đang sử dụng Mẫu Tự Tạo (Kho Mẫu Nội Bộ). Chạy đăng bài độc lập trực tiếp lên Facebook!")

        buttons_selector = "button:has-text('Sao chép & mở nhóm')"
        count = 0
        buttons = None

        if tyra_page is not None:
            buttons = tyra_page.locator(buttons_selector)
            count = await buttons.count()
            if count == 0:
                log("⚠️ Không tìm thấy nhóm nào trong danh sách 'Nhóm chưa đăng hôm nay'!")
                return
        else:
            # Chế độ Kho Mẫu Nội Bộ: đăng trực tiếp vào nhóm bằng danh sách cache,
            # không cần mở Tyrahome.
            cached_for_count = load_groups_cache()
            count = len(cached_for_count)
            if count == 0:
                log("⚠️ Danh sách nhóm trong kho trống. Hãy quét nhóm trước khi chạy chiến dịch.")
                return
            log(f"📋 Sẽ đăng trực tiếp vào {count} nhóm lấy từ kho nhóm nội bộ (không cần Tyrahome).")

        log(f"📋 Bắt đầu kiểm tra {count} nhóm trên Tyrahome...")
        log(f"📍 Quận mục tiêu: {', '.join(target_districts) if target_districts else 'Tất cả'}")
        log(f"🏙️ Nhóm chung TP.HCM: {'ĐỒNG Ý ĐĂNG' if allow_general else 'BỎ QUA'}")
        log(f"⭐ Nhóm bắt buộc của Team: {'LUÔN ĐĂNG' if mandatory_always else 'LỌC THEO QUẬN'}")
        if selected_group_names:
            log(f"🎯 Bạn đã chủ động chọn lọc riêng {len(selected_group_names)} nhóm mục tiêu để đăng.")

        # Chuẩn bị nội dung dự phòng từ mẫu bài viết (đảm bảo 100% không bao giờ đăng bài thiếu caption)
        clean_fallback = ""
        if fallback_content and len(fallback_content.strip()) > 20:
            clean_fallback = fallback_content.strip()
        elif selected_template_name:
            clean_fallback = get_template_clean_content(selected_template_name)
        if clean_fallback:
            log(f"📝 Đã nạp sẵn nội dung bài viết ({len(clean_fallback)} ký tự) để đảm bảo 100% có caption đầy đủ khi đăng.")

        valid_images = [img for img in (image_paths or []) if os.path.exists(img)]
        actual_posted_count = 0
        attempted_count = 0
        successful_post_urls = []

        # KIỂM TRA VÀ THỰC THI CHẾ ĐỘ LỘ TRÌNH THEO QUẬN (XEN KẼ VÒNG TRÒN HOẶC TUẦN TỰ)
        if stages and len(stages) > 0:
            total_stages = len(stages)
            is_rr = (route_mode == "round_robin")
            mode_text = "XEN KẼ VÒNG TRÒN (Q1 ➔ Q3 ➔ Q10 ➔ Q1... - Chống spam tối đa)" if is_rr else "TUẦN TỰ TỪNG QUẬN (Hết Q1 ➔ Hết Q3)"
            log(f"\n🌟 KÍCH HOẠT LỘ TRÌNH ĐĂNG BÀI ({total_stages} quận · Chế độ: {mode_text}):")
            for idx, st in enumerate(stages):
                log(f"   📍 Chặng {idx + 1}: {st['district']} ➔ Mẫu: '{st['template_name']}' ({st.get('max_groups', 5)} nhóm)")

            # Bước 1: Quét danh sách nhóm trên Tyrahome và phân nhóm theo từng chặng (ưu tiên thành viên cao nhất)
            cached_groups = load_groups_cache()
            if tyra_page is not None:
                group_meta_by_idx = {g.get("index"): g for g in cached_groups}
            else:
                # Chế độ kho nội bộ: ánh xạ theo thứ tự vị trí trong cache
                group_meta_by_idx = {i: g for i, g in enumerate(cached_groups)}

            stage_candidates = {idx: [] for idx in range(total_stages)}
            assigned_indices = set()

            for stage_idx, stage in enumerate(stages):
                stage_target = int(stage.get("max_groups", 5))
                stage_indices = set(stage.get("selected_group_indices") or [])
                stage_names = set(stage.get("selected_group_names") or [])
                stage_dist = stage.get("district", "")

                eligible_for_stage = []
                for i in range(count):
                    if i in assigned_indices:
                        continue

                    if buttons is not None:
                        btn = buttons.nth(i)
                        try:
                            card = btn.locator("xpath=./ancestor::div[2]")
                            raw_text = await card.inner_text()
                            lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
                            content_lines = [l for l in lines if len(l) > 2 and l not in ["Đổi nội dung", "Sao chép & mở nhóm"]]
                            group_name = content_lines[0] if content_lines else f"Nhóm #{i+1}"
                        except Exception:
                            group_name = f"Nhóm #{i+1}"
                    else:
                        group_name = group_meta_by_idx.get(i, {}).get("name", f"Nhóm #{i+1}")

                    is_match = False
                    if stage_indices:
                        if i in stage_indices:
                            is_match = True
                    elif stage_names:
                        if group_name in stage_names:
                            is_match = True
                    else:
                        g_dists = identify_districts(group_name)
                        if stage_dist in g_dists or is_group_in_district(group_name, stage_dist):
                            is_match = True

                    if is_match:
                        m_count = group_meta_by_idx.get(i, {}).get("members_count", 0)
                        eligible_for_stage.append((i, group_name, m_count))

                # Ưu tiên các nhóm có thành viên Facebook đông nhất lên đầu cho chặng này
                eligible_for_stage.sort(key=lambda x: x[2], reverse=True)

                for (i, group_name, m_count) in eligible_for_stage:
                    if len(stage_candidates[stage_idx]) >= stage_target:
                        break
                    stage_candidates[stage_idx].append((i, group_name))
                    assigned_indices.add(i)

            # Bước 2: Sắp xếp thứ tự đăng bài theo chế độ đã chọn
            execution_items = []
            if is_rr:
                max_cand_len = max((len(c) for c in stage_candidates.values()), default=0)
                for r in range(max_cand_len):
                    for stage_idx, stage in enumerate(stages):
                        cands = stage_candidates[stage_idx]
                        if r < len(cands):
                            i, g_name = cands[r]
                            execution_items.append({
                                "stage_idx": stage_idx,
                                "stage": stage,
                                "index": i,
                                "group_name": g_name,
                                "round_idx": r + 1
                            })
            else:
                for stage_idx, stage in enumerate(stages):
                    cands = stage_candidates[stage_idx]
                    for r, (i, g_name) in enumerate(cands):
                        execution_items.append({
                            "stage_idx": stage_idx,
                            "stage": stage,
                            "index": i,
                            "group_name": g_name,
                            "round_idx": r + 1
                        })

            total_target = len(execution_items)
            update_tracker(total_target=total_target)

            if total_target == 0:
                log("⚠️ Không tìm thấy nhóm nào phù hợp với các quận trong lộ trình!")
                stop_tracker("Không có nhóm phù hợp", is_done=True)
                return

            log(f"\n📋 ĐÃ LẬP KẾ HOẠCH {total_target} BÀI ĐĂNG ({'Xen kẽ các quận' if is_rr else 'Tuần tự từng quận'}):")
            for idx, it in enumerate(execution_items):
                s_dist = it['stage'].get('district', '')
                s_tpl = it['stage'].get('template_name', '')
                log(f"   [{idx + 1}/{total_target}] {s_dist} ➔ {it['group_name']} (Mẫu: '{s_tpl}')")

            overall_posted_count = 0
            current_active_template = ""
            current_active_district = ""
            stage_is_tyra = False
            valid_images = []
            clean_fallback = ""

            for item_idx, item in enumerate(execution_items):
                if self.should_stop:
                    log("🛑 Đã nhận tín hiệu dừng từ người dùng.")
                    break

                stage = item["stage"]
                stage_idx = item["stage_idx"]
                stage_dist = stage.get("district", "")
                stage_tpl = stage.get("template_name", "")
                i = item["index"]
                group_name = item["group_name"]
                btn = buttons.nth(i) if buttons is not None else None
                # Link nhóm từ kho nội bộ (dùng khi không có Tyrahome)
                group_url = group_meta_by_idx.get(i, {}).get("url", "") if buttons is None else ""

                # Tự động chuyển đổi mẫu & nạp ảnh nếu mẫu khác với mẫu đang active
                if stage_tpl != current_active_template:
                    canonical_tpl = find_canonical_template(stage_tpl)
                    if canonical_tpl:
                        stage_tpl = canonical_tpl.get("name", stage_tpl)
                        log(f"\n=================================================================")
                        log(f"🏠 CHUYỂN MẪU KHO MẪU APP: '{stage_tpl}' cho khu vực {stage_dist.upper()}")
                        log(f"=================================================================")
                        stage_is_tyra = False
                    else:
                        log(f"\n=================================================================")
                        log(f"🏢 CHUYỂN MẪU TYRAHOME: '{stage_tpl}' cho khu vực {stage_dist.upper()}")
                        log(f"=================================================================")
                        stage_is_tyra = await self.select_template_on_tyra(stage_tpl, log_callback=log)

                    update_tracker(
                        location="🏢 Chuẩn bị bài viết",
                        current_step_id=1,
                        current_step_name="🏢 Nạp Mẫu Bài Viết",
                        action_detail=f"Kích hoạt mẫu '{stage_tpl}' cho {stage_dist}...",
                        current_template=stage_tpl,
                        current_district=stage_dist
                    )

                    current_active_template = stage_tpl
                    current_active_district = stage_dist

                    tpl_photos = list_template_photos(stage_tpl)
                    valid_images = [p["filepath"] for p in tpl_photos if os.path.exists(p["filepath"])]
                    clean_fallback = get_template_clean_content(stage_tpl, variant_index=item_idx)
                    log(f"📷 Đã nạp {len(valid_images)} hình ảnh phòng cố định của mẫu '{stage_tpl}'.")
                else:
                    clean_fallback = get_template_clean_content(stage_tpl, variant_index=item_idx)

                log(f"\n👉 [Bài {item_idx + 1}/{total_target} · {stage_dist}] ĐĂNG NHÓM: {group_name}")
                success, post_url = await self._post_single_group(
                    tyra_page=tyra_page,
                    btn=btn,
                    group_name=group_name,
                    current_active_template=current_active_template,
                    current_active_district=current_active_district,
                    valid_images=valid_images,
                    clean_fallback=clean_fallback,
                    actual_posted_count=overall_posted_count,
                    total_target=total_target,
                    log=log,
                    enable_anti_fingerprint=enable_anti_fingerprint,
                    session_id=session_id,
                    group_seq_index=item_idx,
                    target_group_url=group_url,
                    is_tyra_template_active=stage_is_tyra,
                    account_id=running_account_id
                )

                if success:
                    overall_posted_count += 1
                    successful_post_urls.append(post_url)
                    update_tracker(
                        posted_count=overall_posted_count,
                        status_text=f"✅ Đã đăng xong {overall_posted_count}/{total_target} bài ({stage_dist})"
                    )
                    if item_idx < total_target - 1 and not self.should_stop:
                        next_item = execution_items[item_idx + 1]
                        next_dist = next_item["stage"].get("district", "")
                        delay_reason = f"giữa các bài ({stage_dist} ➔ {next_dist})" if stage_dist != next_dist else f"giữa các nhóm {stage_dist}"
                        await self._wait_safe_delay(delay_min, delay_max, log, reason_text=delay_reason)
                else:
                    log("⏩ Chuyển nhanh sang nhóm tiếp theo sau 2 giây...")
                    await asyncio.sleep(2)

            log(f"\n🏆 ĐÃ HOÀN THÀNH LỘ TRÌNH ĐĂNG BÀI!")
            log(f"   Tổng số nhóm đã đăng thành công: {overall_posted_count}/{total_target}")

            if get_pending_tracker_results() and not self.should_stop:
                try:
                    await self.recheck_pending_posts(log_callback=log)
                except Exception:
                    pass

            stop_tracker(f"Hoàn thành lộ trình {total_stages} quận: {overall_posted_count}/{total_target} bài", is_done=True)
            return

        # 2. CHẾ ĐỘ ĐĂNG BÌNH THƯỜNG / ĐA MẪU CHUNG (Ưu tiên nhóm đông thành viên nhất)
        cached_groups = load_groups_cache()
        if tyra_page is not None:
            group_meta_by_idx = {g.get("index"): g for g in cached_groups}
        else:
            # Chế độ kho nội bộ: ánh xạ theo vị trí trong cache
            group_meta_by_idx = {i: g for i, g in enumerate(cached_groups)}

        if selected_group_indices is not None and len(selected_group_indices) > 0:
            target_indices = [idx for idx in selected_group_indices if 0 <= idx < count]
            target_indices.sort(key=lambda idx: group_meta_by_idx.get(idx, {}).get("members_count", 0), reverse=True)
        else:
            sorted_candidates = []
            for g in cached_groups:
                g_idx = g.get("index") if tyra_page is not None else None
                if tyra_page is not None and (g_idx is None or g_idx >= count):
                    continue
                if tyra_page is None:
                    g_idx = cached_groups.index(g)
                g_name = g.get("name", "")
                if selected_group_names is not None and len(selected_group_names) > 0:
                    if g_name in selected_group_names or any(g_name.lower().strip() == s.lower().strip() for s in selected_group_names):
                        sorted_candidates.append(g_idx)
                else:
                    suitable, _ = is_group_suitable(
                        group_name=g_name,
                        target_districts=target_districts,
                        allow_general=allow_general,
                        is_mandatory=g.get("is_mandatory", False),
                        mandatory_always=mandatory_always
                    )
                    if suitable:
                        sorted_candidates.append(g_idx)
            target_indices = sorted_candidates if sorted_candidates else list(range(count))

        for i in target_indices:
            if self.should_stop or actual_posted_count >= max_groups:
                if actual_posted_count >= max_groups:
                    log(f"🎯 Đã đạt mục tiêu {max_groups} nhóm đăng thành công cho đợt này!")
                break

            is_successful_post = False
            try:
                if tyra_page is not None:
                    await tyra_page.bring_to_front()
                btn = buttons.nth(i) if buttons is not None else None

                g_meta = group_meta_by_idx.get(i, {})
                try:
                    if btn is None:
                        raise Exception("no_tyra_button")
                    card = btn.locator("xpath=./ancestor::div[2]")
                    raw_text = await card.inner_text()
                    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
                    content_lines = [l for l in lines if len(l) > 2 and l not in ["Đổi nội dung", "Sao chép & mở nhóm"]]
                    parsed_name = content_lines[0] if content_lines else f"Nhóm #{i+1}"
                    group_name = g_meta.get("name") or parsed_name
                    is_mandatory = any("bắt buộc" in l.lower() for l in lines)
                except Exception:
                    group_name = g_meta.get("name") or f"Nhóm #{i+1}"
                    is_mandatory = False

                # Kiểm tra lọc theo danh sách nhóm: Nếu người dùng đã chủ động tích chọn cụ thể, ưu tiên tuyệt đối
                if selected_group_indices is not None and len(selected_group_indices) > 0:
                    if i not in selected_group_indices:
                        log(f"⏩ [BỎ QUA] {group_name} ➔ Bạn đã bỏ chọn nhóm này")
                        continue
                    suitable = True
                    reason = "Bạn đã chủ động tích chọn nhóm này trong danh sách"
                elif selected_group_names is not None and len(selected_group_names) > 0:
                    name_matched = (group_name in selected_group_names) or any(group_name.lower().strip() == s.lower().strip() for s in selected_group_names)
                    if not name_matched:
                        log(f"⏩ [BỎ QUA] {group_name} ➔ Không nằm trong danh sách nhóm bạn đã tích chọn")
                        continue
                    suitable = True
                    reason = "Bạn đã chủ động tích chọn nhóm này trong danh sách"
                else:
                    suitable, reason = is_group_suitable(
                        group_name=group_name,
                        target_districts=target_districts,
                        allow_general=allow_general,
                        is_mandatory=is_mandatory,
                        mandatory_always=mandatory_always
                    )
                    if not suitable:
                        log(f"⏩ [BỎ QUA] {group_name} ➔ {reason}")
                        continue

                # Xử lý Đa Mẫu theo Quận: Đổi mẫu trên Tyrahome nếu nhóm này thuộc quận khác
                if is_multi_template and district_template_map:
                    target_tpl, target_dist = resolve_group_template_and_district(group_name)
                    if target_tpl and (target_tpl != current_active_template or not valid_images):
                        if target_tpl != current_active_template:
                            log(f"\n🔄 Đổi mẫu bài viết trên Tyrahome sang khu vực {target_dist}: '{target_tpl}'...")
                        else:
                            log(f"\n🔄 Đồng bộ mẫu bài viết khu vực {target_dist}: '{target_tpl}'...")
                        update_tracker(
                            location="🏢 Tại App Tyrahome",
                            current_step_id=1,
                            current_step_name="🏢 Đổi Mẫu Tyra",
                            action_detail=f"Đang kích hoạt mẫu '{target_tpl}' cho khu vực {target_dist}...",
                            current_template=target_tpl,
                            current_district=target_dist
                        )
                        await self.select_template_on_tyra(target_tpl, log_callback=log)
                        current_active_template = target_tpl
                        current_active_district = target_dist

                        # Nạp lại ảnh và nội dung dự phòng cho mẫu mới
                        tpl_photos = list_template_photos(target_tpl)
                        valid_images = [p["filepath"] for p in tpl_photos if os.path.exists(p["filepath"])]
                        clean_fallback = get_template_clean_content(target_tpl)
                        selected_template_name = target_tpl
                        log(f"📷 Đã nạp {len(valid_images)} hình ảnh phòng cố định của mẫu '{target_tpl}'.")
                    else:
                        current_active_district = target_dist

                attempted_count += 1
                mem_info = f" (👥 {g_meta.get('members_text')})" if g_meta.get("members_text") else ""
                log(f"\n👉 [Lượt {attempted_count}/{max_groups}] ĐĂNG BÀI: {group_name}{mem_info} (Đã xong: {actual_posted_count}/{max_groups})")
                if current_active_template:
                    log(f"   🏠 Mẫu bài viết: '{current_active_template}' ({len(valid_images)} ảnh) · Khu vực: {current_active_district or 'Mặc định'}")
                log(f"   ↳ Phù hợp: {reason}")
                update_tracker(
                    location="🏢 Tại App Tyrahome",
                    current_step_id=1,
                    current_step_name="🏢 Chuẩn bị Tyra",
                    action_detail=f"Đang chuẩn bị nội dung và mở nhóm: {group_name}...",
                    posted_count=actual_posted_count,
                    current_group=group_name,
                    current_template=current_active_template,
                    current_district=current_active_district
                )

                success, post_url = await self._post_single_group(
                    tyra_page=tyra_page,
                    btn=btn,
                    group_name=group_name,
                    current_active_template=current_active_template,
                    current_active_district=current_active_district,
                    valid_images=valid_images,
                    clean_fallback=clean_fallback,
                    actual_posted_count=actual_posted_count,
                    total_target=max_groups,
                    log=log,
                    enable_anti_fingerprint=enable_anti_fingerprint,
                    session_id=session_id,
                    group_seq_index=actual_posted_count,
                    target_group_url=(g_meta.get("url", "") if btn is None else ""),
                    account_id=running_account_id
                )
                if success:
                    actual_posted_count += 1
                    if post_url:
                        successful_post_urls.append(post_url)
                    update_tracker(
                        posted_count=actual_posted_count,
                        status_text=f"✅ Đã xử lý xong nhóm {actual_posted_count}/{max_groups}: {group_name}"
                    )
                    if actual_posted_count < max_groups and not self.should_stop:
                        await self._wait_safe_delay(delay_min, delay_max, log)
                else:
                    log("⏩ Chuyển nhanh sang nhóm tiếp theo sau 2 giây...")
                    await asyncio.sleep(2)
            except Exception as ex:
                log(f"❌ Xảy ra sự cố tại nhóm này: {str(ex)}")
                await asyncio.sleep(2)

        # Rà soát lại bài chờ duyệt một lần nữa sau khi hoàn tất đăng tất cả các nhóm
        if get_pending_tracker_results() and not self.should_stop:
            log(f"\n🔍 Tự động rà soát lại các bài viết đang chờ duyệt sau chiến dịch...")
            try:
                new_approved = await self.recheck_pending_posts(log_callback=log)
                if new_approved:
                    log(f"🎉 Đã phát hiện {len(new_approved)} bài viết được Admin duyệt! Đã chuyển trạng thái và báo KPI.")
            except Exception as rc_end_err:
                log(f"⚠️ Rà soát sau chiến dịch: {rc_end_err}")

        # Nếu có bài viết công khai được đăng thành công, tự động nạp báo bài hàng loạt trên Tyrahome
        if successful_post_urls and not self.should_stop:
            log(f"\n📋 Tiến hành Báo bài hàng loạt ({len(successful_post_urls)} bài) vào mục Báo bài trên Tyrahome...")
            try:
                await self.submit_batch_kpi_to_tyra(successful_post_urls, log_callback=log)
            except Exception as batch_err:
                log(f"⚠️ Báo bài hàng loạt: {batch_err}")

        update_tracker(
            is_running=False,
            location="🏁 Đã hoàn tất",
            current_step_id=7,
            current_step_name="🏁 Hoàn tất",
            countdown=0,
            status_text=f"🎉 Hoàn tất chiến dịch! Đã đăng thành công {actual_posted_count}/{max_groups} nhóm.",
            action_detail=f"Tất cả bài viết đã được đăng và theo dõi trạng thái phê duyệt đầy đủ."
        )
        log(f"\n🏁 CHIẾN DỊCH HOÀN TẤT: Đã đăng thành công {actual_posted_count} nhóm phù hợp với cài đặt!")
        try:
            cleanup_session_mutated_images(session_id)
        except Exception:
            pass

    async def submit_batch_kpi_to_tyra(self, urls: List[str], log_callback: Optional[Callable[[str], None]] = None) -> bool:
        """Tự động mở mục 'Báo bài hàng loạt' trên Tyrahome, dán danh sách link và bấm nút Báo X bài"""
        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        valid_urls = [u.strip() for u in urls if u and u.strip().startswith("http") and "my_pending_content" not in u]
        if not valid_urls:
            log("⚠️ Không có link bài viết công khai hợp lệ nào để báo bài hàng loạt!")
            return False

        tyra_page = await self.get_or_open_tyra_page(log_callback=log)
        await tyra_page.bring_to_front()
        await tyra_page.wait_for_timeout(2000)

        if not await self.ensure_logged_in(tyra_page, log_callback=log):
            return False

        try:
            # 1. Tìm hoặc mở mục 'Báo bài hàng loạt'
            textarea = tyra_page.locator("textarea").first
            if not await textarea.is_visible():
                log("📂 Mở khung 'Báo bài hàng loạt' trên Tyrahome...")
                accordion_btn = tyra_page.locator("button:has-text('Báo bài hàng loạt'), div:has-text('Báo bài hàng loạt')").last
                if await accordion_btn.is_visible():
                    await accordion_btn.click()
                    await tyra_page.wait_for_timeout(1500)

            textarea = tyra_page.locator("textarea").first
            if not await textarea.is_visible():
                log("⚠️ Không tìm thấy ô nhập link 'Báo bài hàng loạt' trên Tyrahome!")
                return False

            # 2. Điền toàn bộ danh sách link (mỗi dòng 1 link)
            batch_text = "\n".join(valid_urls)
            log(f"📝 Đang điền {len(valid_urls)} link bài viết vào ô 'Báo bài hàng loạt'...")
            await textarea.fill(batch_text)
            await textarea.dispatch_event("input")
            await tyra_page.wait_for_timeout(1500)

            # 3. Tìm nút 'Báo X bài' và bấm
            submit_btn = tyra_page.locator("button").filter(has_text=re.compile(r'Báo \d+ bài')).first
            if await submit_btn.is_visible():
                btn_text = await submit_btn.inner_text()
                log(f"🚀 Bấm nút '{btn_text}' để hoàn tất báo KPI hàng loạt...")
                await submit_btn.click()
                await tyra_page.wait_for_timeout(3000)
                log(f"🎉 ĐÃ BÁO KPI HÀNG LOẠT THÀNH CÔNG CHO {len(valid_urls)} BÀI VIẾT TRÊN TYRAHOME!")
                return True
            else:
                log("⚠️ Không thấy nút 'Báo X bài' khả dụng.")
                return False
        except Exception as ex:
            log(f"❌ Lỗi khi báo bài hàng loạt trên Tyrahome: {ex}")
            return False

    async def recheck_pending_posts(self, log_callback: Optional[Callable[[str], None]] = None, quiet: bool = False) -> List[dict]:
        """Kiểm tra lại toàn bộ các bài viết đang 'Chờ Admin duyệt':
        - Hỗ trợ chuẩn xác 3 Nick (Nick 1, Nick 2, Nick 3): Mở đúng trình duyệt của từng nick đã đăng bài
        - Kiểm tra mục 'Đang chờ' (my_pending_content): nhận diện chính xác bài đã rời khỏi mục chờ
        - Kiểm tra mục 'Đã đăng' (my_posted_content): trích xuất bài viết mới nhất đã duyệt và permalink chuẩn
        - Đồng bộ cập nhật vào cả Tracker RAM và post_history.json
        """
        from multi_account_manager import get_account_profile_path, clean_singleton_lock_for_dir, load_accounts_config
        from playwright.async_api import async_playwright

        def log(msg: str, force: bool = False):
            print(msg)
            if not quiet or force:
                add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        pending_items = get_pending_tracker_results()
        if not pending_items:
            log("ℹ️ Không có bài viết nào đang chờ duyệt cần kiểm tra lại.")
            return []

        if not quiet:
            log(f"🔄 Đang tiến hành kiểm tra lại {len(pending_items)} bài viết đang chờ duyệt theo từng nick đã đăng...")

        accounts_by_id = {}
        for _acc in (load_accounts_config() or []):
            _aid = (_acc.get("id") or "").lower().strip()
            if _aid:
                accounts_by_id[_aid] = _acc

        # Nhóm danh sách bài cần kiểm tra theo đúng nick đã đăng
        items_by_nick = {}
        for item in pending_items:
            n_id = (item.get("nick_id") or "nick1").lower().strip()
            items_by_nick.setdefault(n_id, []).append(item)

        newly_approved = []
        local_playwright = None

        if not self.playwright:
            local_playwright = await async_playwright().start()
            playwright_instance = local_playwright
        else:
            playwright_instance = self.playwright

        try:
            for n_id, n_items in items_by_nick.items():
                acc_cfg = accounts_by_id.get(n_id, {})
                acc_label = (acc_cfg.get("user_name") or acc_cfg.get("name") or n_id).strip()
                expected_c_user = str(acc_cfg.get("c_user") or "").strip()
                author_names = [acc_cfg.get("user_name"), acc_cfg.get("name")]

                log(f"\n👤 Bắt đầu kiểm tra {len(n_items)} bài viết bằng đúng nick {n_id.upper()} ({acc_label})...")
                ctx = None
                need_close_ctx = False

                # Chỉ tái sử dụng self.context nếu đúng nick VÀ cookie c_user khớp
                if n_id == self.account_id and self.context:
                    try:
                        _ctx_cookies = await self.context.cookies("https://www.facebook.com")
                        _ctx_c_user = next((str(c.get("value") or "") for c in _ctx_cookies if c.get("name") == "c_user"), "")
                        if _ctx_c_user and (not expected_c_user or _ctx_c_user == expected_c_user):
                            ctx = self.context
                            need_close_ctx = False
                    except Exception:
                        ctx = None

                if ctx is None:
                    p_dir = get_account_profile_path(n_id)
                    os.makedirs(p_dir, exist_ok=True)
                    is_locked, pid, _ = is_profile_locked(p_dir)
                    if is_locked:
                        log(f"⚠️ {n_id.upper()} ({acc_label}) đang có cửa sổ Chrome khác mở (PID {pid}), tạm bỏ qua để tránh xung đột.")
                        continue
                    clean_singleton_lock_for_dir(p_dir)
                    try:
                        launch_kwargs = {
                            "user_data_dir": p_dir,
                            "headless": True,
                            "ignore_default_args": ["--enable-automation"],
                            "args": COMMON_CHROME_ARGS,
                            "timeout": 30000,
                        }
                        launch_kwargs.update(get_context_options(n_id))
                        _acc_proxy = get_proxy_options(n_id)
                        if _acc_proxy:
                            launch_kwargs["proxy"] = _acc_proxy
                            log(f"🌐 [{n_id.upper()}] Mở đúng proxy riêng: {_acc_proxy.get('server', '')}")
                        ctx = await playwright_instance.chromium.launch_persistent_context(**launch_kwargs)
                        await apply_anti_detect(ctx, n_id)
                        await self._restore_session(ctx, n_id, log)
                        need_close_ctx = True
                    except Exception as ctx_err:
                        log(f"⚠️ Không thể mở trình duyệt của {n_id.upper()} ({acc_label}): {ctx_err}")
                        continue

                # Xác minh cookie c_user thật sự của profile vừa mở đúng với tài khoản đã đăng bài
                actual_c_user = ""
                try:
                    _cookies = await ctx.cookies("https://www.facebook.com")
                    actual_c_user = next((str(c.get("value") or "").strip() for c in _cookies if c.get("name") == "c_user"), "")
                except Exception:
                    actual_c_user = ""

                if not actual_c_user:
                    log(f"⚠️ [{n_id.upper()} · {acc_label}] Hồ sơ chưa đăng nhập Facebook (thiếu c_user), bỏ qua để không ghi sai trạng thái.")
                    if need_close_ctx and ctx:
                        try:
                            await ctx.close()
                        except Exception:
                            pass
                    continue

                if expected_c_user and actual_c_user != expected_c_user:
                    log(f"⚠️ [{n_id.upper()} · {acc_label}] Phiên đang đăng nhập UID {actual_c_user} khác UID đã đăng {expected_c_user}, bỏ qua để tránh kiểm tra nhầm nick!")
                    if need_close_ctx and ctx:
                        try:
                            await ctx.close()
                        except Exception:
                            pass
                    continue

                log(f"✅ [{n_id.upper()} · {acc_label}] Xác nhận đúng phiên Facebook UID {actual_c_user}.")

                fb_page = None
                try:
                    fb_page = await ctx.new_page()

                    check_counter = 0
                    total_nick_items = len(n_items)
                    for item in n_items:
                        check_counter += 1
                        group_name = item.get("Tên nhóm") or item.get("group_name", "")
                        template_name = item.get("Mẫu bài viết") or item.get("template_name", "")
                        clean_group_url = (item.get("clean_group_url") or "").strip().rstrip("/")
                        if not clean_group_url:
                            raw_url = item.get("url") or item.get("Liên kết bài viết") or ""
                            m_grp = re.search(r'(https?://(?:www\.|m\.)?facebook\.com/groups/[^/?#]+)', raw_url)
                            if m_grp:
                                clean_group_url = m_grp.group(1).rstrip("/")
                        post_id = item.get("post_id", "")
                        keywords = list(item.get("post_keywords", []) or [])
                        snippet = item.get("snippet", "")

                        if not clean_group_url:
                            continue

                        # TTL BẢO VỆ: Bỏ qua và đánh dấu hết hạn nếu bài đã chờ quá 48 tiếng
                        created_str = item.get("Thời gian") or item.get("created_at") or ""
                        if created_str:
                            try:
                                import datetime as _dt_mod
                                c_time = None
                                for _fmt in ("%H:%M:%S %d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
                                    try:
                                        c_time = _dt_mod.datetime.strptime(created_str.strip()[:19], _fmt)
                                        break
                                    except Exception:
                                        pass
                                if c_time and (_dt_mod.datetime.now() - c_time).total_seconds() > 48 * 3600:
                                    log(f"⏰ [{n_id.upper()}] Nhóm '{group_name}': Bài viết đã quá 48h chờ duyệt ➔ Hết hạn theo dõi (TTL).")
                                    update_tracker_result_status(
                                        group_name=group_name,
                                        status_label="⏰ Hết hạn theo dõi (>48h)",
                                        new_post_type="expired",
                                        clean_group_url=clean_group_url,
                                        nick_id=n_id,
                                        post_id=post_id
                                    )
                                    continue
                            except Exception:
                                pass

                        # Tự động trích xuất từ khóa độc nhất (tên đường/tên riêng) của mẫu căn phòng
                        distinctive_kws = extract_distinctive_template_keywords(template_name)
                        if distinctive_kws:
                            keywords = distinctive_kws
                        elif not keywords and template_name:
                            clean_tpl = re.sub(r'\(.*?\)', '', template_name).strip()
                            keywords = [clean_tpl] if clean_tpl else []

                        log(f"🔍 [{n_id.upper()}] Đang kiểm tra bài nhóm: '{group_name}' (Mẫu: '{template_name}')...")
                        is_now_approved = False
                        approved_post_url = ""

                        # BƯỚC 1: KIỂM TRA MỤC 'ĐANG CHỜ' (my_pending_content) TRƯỚC TIÊN
                        # Chờ React hydrate xong thay vì đọc ngay khung placeholder "Facebook\nFacebook..."
                        still_in_pending = False
                        explicitly_pending = False
                        pending_empty_confirmed = False
                        pending_hydrated = False
                        has_pending_count = 0
                        pending_content_url = f"{clean_group_url}/my_pending_content"
                        try:
                            await fb_page.goto(pending_content_url, wait_until="domcontentloaded", timeout=20000)
                            clean_pending = ""
                            for _wait_round in range(6):
                                await fb_page.wait_for_timeout(1200)
                                pending_body = await fb_page.inner_text("body")
                                clean_pending = re.sub(r'[\u200B-\u200D\uFEFF\u034F\xa0]', ' ', pending_body).lower()
                                if (
                                    "không có bài viết nào để hiển thị" in clean_pending
                                    or "no posts to show" in clean_pending
                                    or "đã đăng lên" in clean_pending
                                    or (keywords and any(kw.lower() in clean_pending for kw in keywords if len(kw) >= 4))
                                    or (snippet and len(snippet.strip()) >= 12 and snippet.strip().lower()[:30] in clean_pending)
                                ):
                                    pending_hydrated = True
                                    break

                            # Kiểm tra chuyển hướng mất phiên hoặc ngoài nhóm
                            curr_p_url = (fb_page.url or "").lower()
                            if "/groups/" not in curr_p_url:
                                log(f"⚠️ [{n_id.upper()}] Nhóm '{group_name}' bị chuyển hướng khỏi nhóm ({curr_p_url[:60]}), giữ nguyên trạng thái Chờ duyệt.")
                                await asyncio.sleep(random.uniform(1.5, 2.5))
                                continue

                            # 1. Trích xuất chính xác số bài đang chờ (hỗ trợ format mới của Facebook: "Đang chờ\nChỉ báo nội dung mới\n14 bài viết" hoặc "Đang chờ · 14")
                            m_cnt = re.search(
                                r'(?:đang chờ|pending(?:\s+posts?)?)\s*(?:chỉ báo nội dung mới|new content indicator)?[\s·\n\r]*(\d+)\s*(?:bài viết|posts?)?',
                                clean_pending
                            )
                            if not m_cnt:
                                m_cnt = re.search(
                                    r'(?:đang chờ|pending)[^\n]*(?:\n\s*(?:chỉ báo nội dung mới|new content indicator)?)*\s*[·\n]\s*(\d+)\b',
                                    clean_pending
                                )
                            if m_cnt:
                                try:
                                    has_pending_count = int(m_cnt.group(1))
                                except Exception:
                                    has_pending_count = 0

                            pending_empty_confirmed = (
                                "không có bài viết nào để hiển thị" in clean_pending
                                or "no posts to show" in clean_pending
                            ) and has_pending_count == 0

                            # Khớp theo snippet hoặc từ khóa
                            if snippet and len(snippet.strip()) >= 12 and snippet.strip().lower()[:30] in clean_pending:
                                still_in_pending = True
                                explicitly_pending = True
                            elif keywords and any(kw.lower() in clean_pending for kw in keywords if len(kw) >= 4):
                                still_in_pending = True
                                explicitly_pending = True
                            elif has_pending_count > 0:
                                still_in_pending = True

                            if still_in_pending:
                                log(f"⏳ Nhóm '{group_name}' [{n_id.upper()}]: Bài viết VẪN ĐANG NẰM TRONG MỤC ĐANG CHỜ (hiện có {has_pending_count} bài chờ).")
                        except Exception as ex:
                            log(f"⚠️ Kiểm tra pending nhóm '{group_name}': {ex}")

                        if explicitly_pending:
                            await asyncio.sleep(random.uniform(1.5, 3.0))
                            continue

                        # BƯỚC 2: KIỂM TRA MỤC 'ĐÃ ĐĂNG' (my_posted_content) ĐỂ TÌM LINK NẾU ADMIN VỪA DUYỆT
                        posted_content_url = f"{clean_group_url}/my_posted_content"
                        posted_empty_confirmed = False
                        try:
                            await fb_page.goto(posted_content_url, wait_until="domcontentloaded", timeout=20000)
                            for _wait_round in range(5):
                                await fb_page.wait_for_timeout(1200)
                                _p_body = (await fb_page.inner_text("body")).lower()
                                if (
                                    "không có bài viết nào để hiển thị" in _p_body
                                    or "no posts to show" in _p_body
                                    or "xem trong nhóm" in _p_body
                                    or (keywords and any(kw.lower() in _p_body for kw in keywords if len(kw) >= 4))
                                ):
                                    posted_empty_confirmed = (
                                        "không có bài viết nào để hiển thị" in _p_body
                                        or "no posts to show" in _p_body
                                    )
                                    break

                            verified_url = await self._find_verified_approved_post(
                                fb_page=fb_page,
                                clean_group_url=clean_group_url,
                                keywords=keywords,
                                snippet=snippet,
                                log_callback=log,
                                recheck_mode=True,
                                post_created_at=created_str,
                                expected_post_id=post_id,
                                author_names=author_names
                            )
                            if verified_url:
                                approved_post_url = verified_url
                                is_now_approved = True
                                m_id = re.search(r'/posts/(\d+)/', approved_post_url)
                                post_id = m_id.group(1) if m_id else post_id
                                log(f"🎉 Nhóm '{group_name}' [{n_id.upper()}]: Phát hiện bài viết ĐÃ ĐƯỢC ADMIN DUYỆT! Link: {approved_post_url}")
                            elif pending_empty_confirmed and posted_empty_confirmed and not still_in_pending and has_pending_count == 0:
                                # CHỈ KHI NÀO CẢ HAI MỤC ĐANG CHỜ VÀ ĐÃ ĐĂNG ĐỀU XÁC NHẬN RỖNG (0 bài chờ) MỚI KẾT LUẬN BỊ TỪ CHỐI/XÓA
                                log(f"❌ Nhóm '{group_name}' [{n_id.upper()}]: Bài viết không còn ở mục Đang chờ (0 bài chờ) và không có ở Đã đăng ➔ Bị Admin từ chối / Xóa.")
                                update_tracker_result_status(
                                    group_name=group_name,
                                    status_label="❌ Bị Admin từ chối / Xóa",
                                    new_post_type="rejected",
                                    clean_group_url=clean_group_url,
                                    nick_id=n_id,
                                    post_id=post_id
                                )
                            else:
                                log(f"⏳ Nhóm '{group_name}' [{n_id.upper()}]: Vẫn đang chờ Admin duyệt ({has_pending_count} bài trong hàng đợi).")
                        except Exception as ex:
                            log(f"⚠️ Kiểm tra posted nhóm '{group_name}': {ex}")

                        # Cập nhật kết quả nếu bài đã được duyệt thực tế
                        if is_now_approved and approved_post_url:
                            log(f"🎉 BÀI VIẾT ĐÃ ĐƯỢC ADMIN DUYỆT: Nhóm '{group_name}' [{n_id.upper()}]!")
                            log(f"   ↳ Link bài viết chính thức: {approved_post_url}")
                            update_tracker_result_to_approved(
                                group_name=group_name,
                                new_post_url=approved_post_url,
                                post_id=post_id,
                                status_label="✅ Đã duyệt (Admin vừa duyệt)",
                                clean_group_url=clean_group_url,
                                nick_id=n_id
                            )
                            newly_approved.append({
                                "group_name": group_name,
                                "post_url": approved_post_url,
                                "post_id": post_id,
                                "nick_id": n_id
                            })
                        elif still_in_pending:
                            log(f"⏳ Nhóm '{group_name}' [{n_id.upper()}]: Chưa lấy được link bài mới trên Đã đăng (Vẫn đang chờ Admin duyệt).")

                        # 1. Nghỉ nhẹ tự nhiên giữa các lần truy cập (2 - 4s)
                        await asyncio.sleep(random.uniform(2.0, 4.0))

                        # 2. CHIA LÔ (BATCHING) CHỐNG SCRAPING RATE LIMIT & ACTION BLOCK:
                        # Cứ kiểm tra tối đa 5 bài thì tạm nghỉ 15 - 30 giây ngẫu nhiên
                        if check_counter % 5 == 0 and check_counter < total_nick_items:
                            batch_pause = random.randint(15, 30)
                            log(f"☕ [Anti-Scraping] Đã rà soát xong lô {check_counter}/{total_nick_items} bài của {n_id.upper()}. Tạm nghỉ {batch_pause}s để bảo vệ tài khoản khỏi Action Block của Facebook...")
                            await asyncio.sleep(batch_pause)

                finally:
                    if fb_page:
                        try:
                            await fb_page.close()
                        except Exception:
                            pass
                    if need_close_ctx and ctx:
                        try:
                            await ctx.close()
                        except Exception:
                            pass

            # Nếu có bài mới được duyệt, tự động nạp báo bài KPI vào Tyrahome
            if newly_approved:
                new_urls = [it["post_url"] for it in newly_approved]
                log(f"\n📊 Đang tự động nạp {len(new_urls)} link bài vừa được duyệt vào Báo bài hàng loạt...", force=True)
                try:
                    await self.submit_batch_kpi_to_tyra(new_urls, log_callback=log)
                    log("🎉 Đã cập nhật KPI thành công cho các bài viết vừa được duyệt!", force=True)
                except Exception as kpi_err:
                    log(f"⚠️ Gửi KPI bài vừa duyệt: {kpi_err}", force=True)

        finally:
            if local_playwright:
                try:
                    await local_playwright.stop()
                except Exception:
                    pass

        return newly_approved

    async def run_matrix_slot(
        self,
        slot_id: str,
        headless: bool = True,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> bool:
        """
        Thực hiện chiến dịch Ma Trận Tiếp Thị Đa Tài Khoản cho 1 khung giờ:
        - 3 Nick chạy luân phiên (N1 -> N2 -> N3 -> N1...)
        - Mỗi nick phụ trách riêng 1 quận (Top 10 nhóm thành viên cao nhất)
        - Biến thiên ảnh tự động (AI Anti-Fingerprint)
        - Tự động báo KPI hàng loạt vào Tyrahome
        """
        from matrix_manager import get_slot_by_id, build_slot_interleaved_plan, load_matrix_config
        from multi_account_manager import get_account_profile_path, clean_singleton_lock_for_dir

        # Bắt buộc headless=True trên môi trường máy chủ Linux không có X Server / DISPLAY
        if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            headless = True

        def log(msg: str):
            print(msg)
            add_tracker_log(msg)
            if log_callback:
                log_callback(msg)

        slot = get_slot_by_id(slot_id)
        if not slot:
            log(f"❌ Không tìm thấy cấu hình khung giờ '{slot_id}'!")
            return False

        from multi_account_manager import check_duplicate_accounts
        dup_info = check_duplicate_accounts()
        if dup_info.get("has_duplicates"):
            log("❌ CHIẾN DỊCH BỊ CHẶN: Phát hiện trùng lặp tài khoản Facebook!")
            for d in dup_info.get("duplicates", []):
                log(f"   ⚠️ {d}")
            log("👉 Điều kiện bắt buộc: 3 Nick phải là 3 tài khoản Facebook hoàn toàn khác nhau để chống spam & checkpoint.")
            update_tracker(is_running=False, status_text="❌ Chặn đăng: Trùng lặp tài khoản FB giữa các nick")
            return False

        plan = build_slot_interleaved_plan(slot_id)
        if not plan:
            log(f"⚠️ Không có nhóm nào phù hợp để đăng trong khung giờ {slot.get('label', slot_id)}!")
            return False

        matrix_cfg = load_matrix_config()
        enable_anti_fingerprint = matrix_cfg.get("enable_anti_fingerprint", True)
        delay_min = matrix_cfg.get("delay_interleaved_min", 25)
        delay_max = matrix_cfg.get("delay_interleaved_max", 45)

        # Chống spam: giới hạn bài/ngày mỗi nick + khoảng cách tối thiểu giữa 2 lần đăng
        _max_posts_per_day = int(matrix_cfg.get("max_posts_per_day_per_nick", 12))
        _min_post_gap = int(matrix_cfg.get("min_post_gap_seconds", 150))

        total_target = len(plan)
        update_tracker(
            is_running=True,
            total_target=total_target,
            posted_count=0,
            status_text=f"🚀 Khởi động Ma Trận: {slot.get('label')} ({total_target} bài đăng)"
        )

        log(f"\n🌟 ===================================================================")
        log(f"🌟 KÍCH HOẠT MA TRẬN TIẾP THỊ 3 NICK: {slot.get('label').upper()}")
        log(f"   Kế hoạch: {total_target} bài đăng cuốn chiếu luân phiên giữa 3 Nick")
        for rot in slot.get("rotations", []):
            log(f"   📍 {rot['nick_id'].upper()}: {rot['district']} ➔ Mẫu: '{rot['template_name']}'")
        log(f"🌟 ===================================================================\n")

        # 1. Khởi tạo phiên làm việc
        self.human_agent = HumanAgentSession()
        self.human_agent.refresh_settings()
        self.account_login_statuses.clear()
        nick_contexts: Dict[str, BrowserContext] = {}
        successful_post_urls = []
        overall_posted_count = 0
        session_id = f"matrix_{slot_id}_{int(time.time())}"

        try:
            try:
                cleanup_old_mutated_images(24)
            except Exception:
                pass

            if not self.context:
                connected = await self.connect(log_callback=log, headless=headless)
                if not connected:
                    log("❌ Không thể khởi động trình duyệt chính.")
                    update_tracker(is_running=False, status_text="❌ Không thể khởi động trình duyệt")
                    return False

            tyra_page = None
            any_tyra_template = any(find_canonical_template(item.get("template_name", "")) is None for item in plan)
            if any_tyra_template:
                log("🏢 Phát hiện mẫu cần lấy từ Tyrahome, đang thử kết nối Tyrahome...")
                try:
                    tyra_page = await self.get_or_open_tyra_page(log_callback=log)
                    if tyra_page:
                        await tyra_page.bring_to_front()
                        await self.ensure_logged_in(tyra_page, log_callback=log)
                except Exception as ex:
                    log(f"⚠️ Không thể kết nối Tyrahome ({ex}). Tự động dùng Kho Mẫu Local dự phòng!")
                    tyra_page = None
            else:
                log("🏠 Toàn bộ mẫu trong khung giờ đều thuộc Kho Mẫu Nội Bộ (Local). Chạy đăng bài độc lập trực tiếp lên Facebook!")

            # 2. Chuẩn bị BrowserContext cho các Nick phụ (Nick 2, Nick 3)
            nick_contexts["nick1"] = self.context
            needed_nicks = set(item["nick_id"] for item in plan if item["nick_id"] != "nick1")

            for n_id in needed_nicks:
                p_dir = get_account_profile_path(n_id)
                os.makedirs(p_dir, exist_ok=True)
                lock_ok, lock_pid, lock_msg = clean_singleton_lock_for_dir(p_dir)
                if not lock_ok:
                    log(f"🛑 [PROFILE LOCKED] {n_id.upper()}: {lock_msg}")
                    nick_contexts[n_id] = None
                    continue
                try:
                    log(f"🚀 Đang khởi động phiên trình duyệt cho {n_id.upper()}...")
                    for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
                        fpath = os.path.join(p_dir, fname)
                        if os.path.islink(fpath) or os.path.exists(fpath):
                            try:
                                os.unlink(fpath)
                            except Exception:
                                pass
                    launch_kw = {
                        "user_data_dir": p_dir,
                        "headless": headless,
                        "ignore_default_args": ["--enable-automation"],
                        "args": COMMON_CHROME_ARGS,
                        "timeout": 30000
                    }
                    # Anti-detect + proxy riêng cho từng nick
                    launch_kw.update(get_context_options(n_id))
                    _n_proxy = get_proxy_options(n_id)
                    if _n_proxy:
                        launch_kw["proxy"] = _n_proxy
                        log(f"🌐 {n_id.upper()} sẽ đi qua proxy: {_n_proxy.get('server', '')}")
                    try:
                        ctx = await self.playwright.chromium.launch_persistent_context(**launch_kw)
                    except Exception:
                        launch_kw.pop("channel", None)
                        ctx = await self.playwright.chromium.launch_persistent_context(**launch_kw)
                    await apply_anti_detect(ctx, n_id)
                    nick_contexts[n_id] = ctx
                    log(f"✅ Phiên làm việc của {n_id.upper()} đã sẵn sàng!")
                except Exception as n_err:
                    log(f"⚠️ Không thể mở riêng {n_id.upper()}: {n_err}.")
                    nick_contexts[n_id] = None

            self.current_slot_nick_contexts = nick_contexts

            # PERSISTENT CONTEXT: Giữ nguyên session gốc trong profile hoặc nạp từ session_cache nếu trên VPS
            for n_id, ctx in list(nick_contexts.items()):
                if ctx:
                    await self._restore_session(ctx, n_id, log)

            # Kiểm tra trạng thái phiên Facebook thực tế cho từng Nick (dựa trên DOM Avatar)
            for n_id, ctx in list(nick_contexts.items()):
                if not ctx:
                    continue
                try:
                    alive, probe_reason = await self._probe_session_alive(ctx, n_id)
                    # Probe THỰC TẾ (mở trang + bằng chứng UI) - bắt buộc vì
                    # cookie 'c_user' tồn tại KHÔNG đồng nghĩa phiên còn hợp lệ.
                    really_alive = False
                    login_st = FacebookLoginStatus.UNKNOWN
                    if alive:
                        chk_p = await ctx.new_page()
                        try:
                            await chk_p.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
                            await chk_p.wait_for_timeout(2000)
                            await self.dismiss_scraping_warning(chk_p, log_callback=log)
                            login_st = await self.get_login_status(chk_p, timeout_ms=5000)
                            really_alive = (login_st == FacebookLoginStatus.LOGGED_IN)
                        except Exception as nav_err:
                            log(f"⚠️ [{n_id.upper()}] Lỗi tải trang Facebook (network/timeout): {nav_err}. Đánh dấu UNKNOWN (Fail-Closed).")
                            login_st = FacebookLoginStatus.UNKNOWN
                            really_alive = False
                        finally:
                            try:
                                await chk_p.close()
                            except Exception:
                                pass

                        if login_st == FacebookLoginStatus.LOGGED_IN:
                            actual_c_user = ""
                            try:
                                c_cks = await ctx.cookies("https://www.facebook.com")
                                actual_c_user = next((str(c.get("value", "")).strip() for c in c_cks if c.get("name") == "c_user"), "")
                            except Exception:
                                pass
                            if actual_c_user:
                                id_ok = self._check_session_identity(n_id, actual_c_user, log)
                                if not id_ok:
                                    self.account_login_statuses[n_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
                                    alive = False
                                    really_alive = False
                                else:
                                    self.account_login_statuses[n_id] = FacebookLoginStatus.LOGGED_IN
                                    alive = True
                                    really_alive = True
                                    log(f"✅ [{n_id.upper()}] Phiên làm việc hợp lệ (Xác thực UI và UID OK)!")
                                    try:
                                        from telegram_notifier import mark_account_logged_in
                                        mark_account_logged_in(n_id)
                                    except Exception:
                                        pass
                            else:
                                self.account_login_statuses[n_id] = FacebookLoginStatus.UNKNOWN
                                alive = False
                                really_alive = False
                                log(f"⚠️ [{n_id.upper()}] Facebook UI hiển thị đăng nhập nhưng không tìm thấy cookie UID. Đánh dấu UNKNOWN.")
                        elif login_st == FacebookLoginStatus.NEEDS_VERIFICATION:
                            self.account_login_statuses[n_id] = FacebookLoginStatus.NEEDS_VERIFICATION
                            alive = False
                            really_alive = False
                            log(f"🛑 [{n_id.upper()}] Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint). Đánh dấu NEEDS_VERIFICATION và dừng tự động.")
                            try:
                                from telegram_notifier import notify_account_logged_out
                                notify_account_logged_out(n_id, "Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint) trước khi đăng bài")
                            except Exception:
                                pass
                        elif login_st == FacebookLoginStatus.LOGGED_OUT:
                            self.account_login_statuses[n_id] = FacebookLoginStatus.LOGGED_OUT
                            alive = False
                            really_alive = False
                            log(f"ℹ️ [{n_id.upper()}] Phiên đã đăng xuất (LOGGED_OUT).")
                            try:
                                from telegram_notifier import notify_account_logged_out
                                notify_account_logged_out(n_id, "Phiên Facebook đã bị đăng xuất (LOGGED_OUT)")
                            except Exception:
                                pass
                        else:
                            self.account_login_statuses[n_id] = FacebookLoginStatus.UNKNOWN
                            alive = False
                            really_alive = False
                            log(f"⚠️ [{n_id.upper()}] Trạng thái đăng nhập không xác định (UNKNOWN). Không cấp quyền đăng bài.")
                    else:
                        self.account_login_statuses[n_id] = FacebookLoginStatus.LOGGED_OUT
                        alive = False
                        really_alive = False
                        log(f"⚠️ [{n_id.upper()}] Cookie phiên chưa sẵn sàng ({probe_reason}).")
                        try:
                            from telegram_notifier import notify_account_logged_out
                            notify_account_logged_out(n_id, f"Cookie phiên chưa sẵn sàng ({probe_reason})")
                        except Exception:
                            pass

                    # CHỈ cho phép thử đăng nhập lại khi thực sự xác định là LOGGED_OUT:
                    # TUYỆT ĐỐI KHÔNG thử đăng nhập lại khi là ACCOUNT_MISMATCH, NEEDS_VERIFICATION, hoặc UNKNOWN!
                    if not alive and self.account_login_statuses.get(n_id) == FacebookLoginStatus.LOGGED_OUT:
                        chk_p = await ctx.new_page()
                        try:
                            await self.ensure_facebook_logged_in(
                                chk_p,
                                account_id=n_id,
                                ctx=ctx,
                                log_callback=log
                            )
                        finally:
                            try:
                                await chk_p.close()
                            except Exception:
                                pass
                except Exception as chk_ex:
                    log(f"⚠️ Lỗi kiểm tra đăng nhập {n_id.upper()}: {chk_ex}")

            # RÀ SOÁT BẮT BUỘC: Kiểm tra UID Facebook thực tế đang mở trên các trình duyệt
            # Đảm bảo 3 Nick phải là 3 tài khoản Facebook hoàn toàn khác nhau!
            # Nếu trùng UID -> DỪNG chiến dịch (đăng bằng 1 account cho nhiều quận
            # là pattern bất thường -> Facebook dễ checkpoint/ban).
            live_uids = {}
            dup_pairs = []
            for n_id, ctx in nick_contexts.items():
                if not ctx:
                    continue
                try:
                    c_cookies = await ctx.cookies("https://www.facebook.com")
                    for c in c_cookies:
                        if c.get("name") == "c_user":
                            actual_uid = str(c.get("value", "")).strip()
                            if actual_uid:
                                if actual_uid in live_uids:
                                    other_nick = live_uids[actual_uid]
                                    dup_pairs.append((other_nick, n_id, actual_uid))
                                    log(f"🚨 [TRÙNG TÀI KHOẢN] {n_id.upper()} và {other_nick.upper()} đang mở CÙNG tài khoản Facebook (UID: {actual_uid})!")
                                else:
                                    live_uids[actual_uid] = n_id
                            break
                except Exception as chk_live_err:
                    log(f"⚠️ Lỗi đọc UID thực tế của {n_id.upper()}: {chk_live_err}")

            if dup_pairs:
                for a_nick, b_nick, uid in dup_pairs:
                    log(f"   → {a_nick.upper()} và {b_nick.upper()} dùng chung UID {uid}. Phải đăng nhập lại đúng tài khoản cho từng nick.")
                update_tracker(
                    is_running=False,
                    status_text="❌ Chặn đăng: Trùng tài khoản Facebook giữa các nick",
                )
                log("🛑 [CIRCUIT BREAKER] Dừng chiến dịch vì phát hiện trùng tài khoản Facebook giữa các nick.")
                return False

            # 2.5. AI Agent: Làm nóng phiên News Feed tự nhiên cho từng nick trước khi đăng
            for n_id, ctx in list(nick_contexts.items()):
                if ctx and self.account_login_statuses.get(n_id) == FacebookLoginStatus.LOGGED_IN and not self.should_stop:
                    await self.human_agent.warmup_home_feed(ctx, n_id, log=log)

            # 3. Chạy cuốn chiếu các bài qua lại giữa các nick
            current_active_template = ""
            current_active_district = ""
            current_active_is_tyra = False
            valid_images = []
            clean_fallback = ""

            # Giãn cách an toàn độc lập từng nick (Interleaved Per-Account Cooldown)
            # Nick 1 đăng xong -> qua ngay Nick 2 -> qua ngay Nick 3. Khi quay lại Nick 1: nếu đã đủ tg thì đăng ngay, chưa đủ thì chờ bù.
            last_post_finish_time = {}   # {n_id: float_timestamp}
            nick_cooldown_target = {}    # {n_id: int_seconds}

            for item_idx, item in enumerate(plan):
                if self.should_stop:
                    log("🛑 Đã nhận tín hiệu dừng từ người dùng.")
                    break

                r_num = item["round"]
                n_id = item["nick_id"]
                dist = item["district"]
                tpl_name = item["template_name"]
                group_name = item["group_name"]
                group_url = item["group_url"]

                # --- POSTING GUARD: giới hạn bài/ngày + nhịp post ---
                try:
                    from posting_guard import check_daily_limit, check_min_gap
                    _dl = check_daily_limit(n_id, max_per_day=_max_posts_per_day)
                    if not _dl.get('allowed'):
                        log(f"🛑 [ĐẶT LƯỢT ĐĂNG] {n_id.upper()}: {_dl.get('message','')}")
                        log(f"   → Dừng chuyển sang lượt tiếp theo. Hệ thống sẽ tự động lại.")
                        update_tracker(status_text=f"⚠️ {n_id.upper()}: đã đăng đủ giới hạn")
                        continue
                    _mg = check_min_gap(n_id, min_gap=_min_post_gap)
                    if not _mg.get('allowed') and _mg.get('wait_seconds', 0) > 0:
                        _w = int(_mg['wait_seconds'])
                        log(f"⏳ {n_id.upper()}: cảnh báo nhịp post - chờ thêm {_w}s để tránh spam")
                        await asyncio.sleep(_w)
                except Exception as _guard_err:
                    log(f"⚠️ Lỗi posting guard: {_guard_err}")

                # KIỂM TRA THỜI GIAN NGHỈ CỦA CHÍNH NICK NÀY (Per-Account Cooldown)
                if n_id in last_post_finish_time:
                    elapsed = time.time() - last_post_finish_time[n_id]
                    req_delay = nick_cooldown_target.get(n_id, random.randint(delay_min, delay_max))
                    rem_delay = req_delay - elapsed
                    if rem_delay > 0:
                        log(f"⏳ [{n_id.upper()}] Cần chờ thêm {int(rem_delay)}s để đủ giãn cách an toàn ({req_delay}s)...")
                        while rem_delay > 0 and not self.should_stop:
                            sleep_step = min(rem_delay, 5.0)
                            update_tracker(
                                countdown=int(rem_delay),
                                status_text=f"⏳ [{n_id.upper()}] Chờ đủ giãn cách: còn {int(rem_delay)}s",
                                action_detail=f"Đang chờ {n_id.upper()} nghỉ đủ giãn cách an toàn ({int(rem_delay)}s)..."
                            )
                            await asyncio.sleep(sleep_step)
                            rem_delay = req_delay - (time.time() - last_post_finish_time[n_id])
                        if self.should_stop:
                            break
                        log(f"✅ [{n_id.upper()}] Đã chờ đủ thời gian giãn cách ({req_delay}s)! Tiếp tục đăng bài.")
                    else:
                        log(f"⚡ [{n_id.upper()}] Đã nghỉ đủ thời gian ({int(elapsed)}s >= {req_delay}s), đăng bài ngay lập tức!")

                log(f"\n👉 [Vòng {r_num} · {item_idx + 1}/{total_target}] {n_id.upper()} ({dist}) ➔ ĐĂNG NHÓM: {group_name}")

                # Nếu tài khoản này không ở trạng thái LOGGED_IN (NEEDS_VERIFICATION, ACCOUNT_MISMATCH, UNKNOWN, LOGGED_OUT): Bỏ qua lượt đăng
                curr_status = self.account_login_statuses.get(n_id)
                if curr_status != FacebookLoginStatus.LOGGED_IN:
                    log(f"🛑 [BỎ QUA LƯỢT ĐĂNG] {n_id.upper()} chưa sẵn sàng (Trạng thái: {curr_status}). Không thao tác đăng bài để bảo vệ an toàn tài khoản.")
                    log(f"   → Ghi rõ {n_id.upper()} chưa đăng bài (0 bài). Các nick khác tiếp tục bình thường.")
                    try:
                        from telegram_notifier import notify_account_logged_out
                        _st_lbl = curr_status.name if hasattr(curr_status, "name") else str(curr_status or "UNKNOWN")
                        notify_account_logged_out(
                            n_id,
                            f"Bỏ qua lượt đăng do phiên không hợp lệ ({_st_lbl})",
                            group_name=group_name,
                            district=dist,
                        )
                    except Exception:
                        pass
                    update_tracker(
                        location=f"🛑 {n_id.upper()} ➔ {curr_status}",
                        current_step_id=1,
                        current_step_name=f"🛑 Bỏ qua {n_id.upper()}",
                        action_detail=f"[Vòng {r_num}] {n_id.upper()} chưa đăng bài do trạng thái {curr_status}. Các nick khác tiếp tục bình thường.",
                        current_template=tpl_name,
                        current_district=dist,
                        current_group=group_name
                    )
                    await asyncio.sleep(1)
                    continue

                update_tracker(
                    location=f"🌐 {n_id.upper()} ➔ {dist}",
                    current_step_id=1,
                    current_step_name=f"🏢 Đổi Mẫu {dist}",
                    action_detail=f"[Vòng {r_num}] {n_id.upper()} đang chuẩn bị đăng nhóm: {group_name}...",
                    current_template=tpl_name,
                    current_district=dist,
                    current_group=group_name
                )

                # Chuyển mẫu nếu khác mẫu hiện tại
                if tpl_name != current_active_template:
                    canonical_tpl = find_canonical_template(tpl_name)
                    if canonical_tpl:
                        tpl_name = canonical_tpl.get("name", tpl_name)
                        log(f"🏠 Sử dụng Mẫu Kho Mẫu App: '{tpl_name}' cho khu vực {dist.upper()} (Đã nạp 10 biến thể Spin AI độc quyền).")
                        current_active_is_tyra = False
                    else:
                        log(f"🏢 Kiểm tra & kích hoạt mẫu '{tpl_name}' trên Tyrahome...")
                        current_active_is_tyra = await self.select_template_on_tyra(tpl_name, log_callback=log)

                    current_active_template = tpl_name
                    current_active_district = dist
                    tpl_photos = list_template_photos(tpl_name)
                    valid_images = [p["filepath"] for p in tpl_photos if os.path.exists(p["filepath"])]
                    if not valid_images:
                        log(f"⚠️ CẢNH BÁO: Mẫu '{tpl_name}' chưa có ảnh phòng! Đang tìm ảnh phòng dự phòng cùng khu vực {dist}...")
                        try:
                            from server import load_templates_cache
                            from district_helper import identify_districts
                            for o_tpl in load_templates_cache():
                                o_name = o_tpl.get("name", "")
                                if o_name != tpl_name:
                                    o_pts = list_template_photos(o_name)
                                    o_val = [p["filepath"] for p in o_pts if os.path.exists(p["filepath"])]
                                    if o_val:
                                        # Kiểm tra cùng quận
                                        d_clean = dist.lower().replace("quận ", "q").replace(" ", "")
                                        if dist.lower() in o_name.lower() or d_clean in o_name.lower() or dist.lower() in o_tpl.get("district", "").lower():
                                            valid_images = o_val
                                            log(f"📷 Đã nạp thành công {len(valid_images)} ảnh phòng cùng khu vực {dist} từ mẫu '{o_name}' để đảm bảo bài đăng có đầy đủ ảnh.")
                                            break
                        except Exception as fb_err:
                            log(f"⚠️ Không thể nạp ảnh dự phòng: {fb_err}")

                    log(f"📷 Đã nạp {len(valid_images)} hình ảnh phòng của mẫu '{tpl_name}'.")

                # Luôn lấy biến thể spin AI của chính mẫu này cho bài viết hiện tại, sau đó đưa qua AI Agent viết tự nhiên
                base_tpl_text = get_template_clean_content(tpl_name, variant_index=item_idx)
                clean_fallback, ai_src = await generate_agent_post_text(
                    base_tpl_text,
                    template_name=tpl_name,
                    district=dist,
                    group_name=group_name,
                    account_id=n_id,
                    variant_index=item_idx,
                    settings=self.human_agent.settings,
                )
                if ai_src.startswith("llm:"):
                    log(f"🧠 [AI Agent · {ai_src}] Đã viết lại bài viết tự nhiên cho {n_id.upper()} tại '{group_name}'.")
                elif ai_src == "organic_rewriter":
                    log(f"✍️ [AI Agent] Đã biến tấu văn phong tự nhiên cho bài đăng tại '{group_name}'.")

                # Tìm nút sao chép trên Tyrahome cho nhóm này nếu có
                target_btn = None
                if current_active_is_tyra:
                    buttons = tyra_page.locator("button:has-text('Sao chép & mở nhóm')")
                    b_count = await buttons.count()
                    for bi in range(b_count):
                        try:
                            b = buttons.nth(bi)
                            parent = b.locator("xpath=./ancestor::li").first
                            if await parent.count() > 0:
                                p_text = await parent.inner_text()
                                if group_name.lower() in p_text.lower():
                                    target_btn = b
                                    break
                        except Exception:
                            pass

                # Chọn context tương ứng của nick này - Tuân thủ quy tắc 3 nick độc lập, không dùng chung context!
                active_ctx = nick_contexts.get(n_id)
                if not active_ctx:
                    log(f"⚠️ [BỎ QUA LƯỢT ĐĂNG] {n_id.upper()} chưa sẵn sàng hoặc không khởi tạo được phiên riêng. Không dùng Nick khác thay thế!")
                    await asyncio.sleep(1)
                    continue

                success, post_url = await self._post_single_group(
                    tyra_page=tyra_page,
                    btn=target_btn,
                    group_name=group_name,
                    current_active_template=current_active_template,
                    current_active_district=dist,
                    valid_images=valid_images,
                    clean_fallback=clean_fallback,
                    actual_posted_count=overall_posted_count,
                    total_target=total_target,
                    log=log,
                    enable_anti_fingerprint=enable_anti_fingerprint,
                    session_id=session_id,
                    group_seq_index=item_idx,
                    target_context=active_ctx,
                    target_group_url=group_url,
                    is_tyra_template_active=current_active_is_tyra,
                    account_id=n_id
                )

                if success:
                    overall_posted_count += 1
                    if post_url:
                        successful_post_urls.append(post_url)
                    update_tracker(
                        posted_count=overall_posted_count,
                        status_text=f"✅ Đã đăng xong {overall_posted_count}/{total_target} bài ({n_id.upper()} - {dist})"
                    )
                    # Ghi nhận thời điểm đăng xong của nick này và sinh thời gian nghỉ tự nhiên (Gaussian + micro-break)
                    last_post_finish_time[n_id] = time.time()
                    next_cd = compute_human_cooldown(
                        delay_min,
                        delay_max,
                        post_index=overall_posted_count,
                        micro_break_every=int(self.human_agent.settings.get("micro_break_every", 4)),
                        persona=get_account_persona(n_id),
                    )
                    nick_cooldown_target[n_id] = next_cd
                    log(f"⏱️ [{n_id.upper()}] Đã lưu mốc hoàn tất. Nhịp nghỉ tự nhiên cho bài sau: {next_cd}s.")

                    # CHUYỂN NGAY LẬP TỨC SANG NICK TIẾP THEO (Không bắt bot ngủ chờ toàn cục)
                    if item_idx < total_target - 1 and not self.should_stop:
                        next_item = plan[item_idx + 1]
                        next_nick = next_item['nick_id'].upper()
                        if next_nick != n_id.upper():
                            log(f"🚀 Chuyển ngay lập tức sang {next_nick} ({next_item['district']}) để đăng bài (không cần chờ)!")
                            await asyncio.sleep(1.5)
                        else:
                            # Cùng một nick đăng 2 bài liên tiếp: tự động chờ đủ cooldown ở đầu vòng tiếp theo
                            pass
                else:
                    log("⏩ Lượt đăng không thành công, chuyển nhanh sang lượt tiếp theo sau 2 giây...")
                    await asyncio.sleep(2)

            log(f"\n🏆 ĐÃ HOÀN THÀNH KHUNG GIỜ {slot.get('label').upper()}!")
            log(f"   Tổng số bài đã đăng thành công: {overall_posted_count}/{total_target}")

            # Rà soát bài chờ duyệt
            if get_pending_tracker_results() and not self.should_stop:
                try:
                    await self.recheck_pending_posts(log_callback=log)
                except Exception as rc_err:
                    log(f"⚠️ Rà soát duyệt bài: {rc_err}")

            # Nạp báo bài hàng loạt trên Tyrahome
            if successful_post_urls and not self.should_stop:
                log(f"\n📋 Tiến hành Báo bài hàng loạt ({len(successful_post_urls)} bài) vào Tyrahome KPI...")
                try:
                    await self.submit_batch_kpi_to_tyra(successful_post_urls, log_callback=log)
                except Exception as batch_err:
                    log(f"⚠️ Báo bài hàng loạt: {batch_err}")

            update_tracker(
                is_running=False,
                location="🏁 Đã hoàn tất khung giờ",
                current_step_id=7,
                current_step_name="🏁 Hoàn tất",
                countdown=0,
                status_text=f"🎉 Hoàn tất khung giờ {slot.get('label')}! Đã đăng thành công {overall_posted_count}/{total_target} bài.",
                action_detail="Tất cả bài viết đã được đăng và báo KPI đầy đủ."
            )
            return True

        except Exception as err:
            log(f"❌ Lỗi tiến trình Ma Trận: {err}")
            update_tracker(
                is_running=False,
                location="❌ Bị gián đoạn",
                status_text=f"❌ Dừng do lỗi: {err}",
                action_detail=f"Tiến trình bị gián đoạn: {err}"
            )
            return False

        finally:
            # 1. Đóng sạch toàn bộ các BrowserContext của 3 Nick để giải phóng RAM
            for n_id, ctx in list(nick_contexts.items()):
                if ctx:
                    try:
                        await ctx.close()
                    except Exception:
                        pass
            if self.context:
                try:
                    await self.context.close()
                    self.context = None
                except Exception:
                    pass
            self.current_slot_nick_contexts = {}

            # 2. Dừng Playwright instance để đóng toàn bộ tiến trình Chromium worker ngầm
            if self.playwright:
                try:
                    await self.playwright.stop()
                    self.playwright = None
                except Exception:
                    pass

            # 3. Dọn dẹp sạch lockfile để sẵn sàng cho slot tiếp theo
            _base_dir = os.path.dirname(os.path.abspath(__file__))
            for p_dir in [os.path.join(_base_dir, ".chrome_user_data"), os.path.join(_base_dir, ".chrome_nick2"), os.path.join(_base_dir, ".chrome_nick3")]:
                clean_singleton_lock(p_dir)
                for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
                    fpath = os.path.join(p_dir, fname)
                    if os.path.islink(fpath) or os.path.exists(fpath):
                        try:
                            os.unlink(fpath)
                        except Exception:
                            pass
            try:
                cleanup_session_mutated_images(session_id)
            except Exception:
                pass

            # 4. Thu hồi bộ nhớ RAM rác tức thời (Garbage Collection)
            import gc
            gc.collect()


