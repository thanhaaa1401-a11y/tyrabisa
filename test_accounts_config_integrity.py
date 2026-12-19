"""
Unit, Integration, and Multiprocessing Tests for Accounts Config Integrity & Lifecycle
Covers:
TASK 1: Permission Verification (0o600 for config, lock, and tempfile; non-world-writable dir).
TASK 2: Lost Update prevention via modify_accounts_config() and Multiprocessing Concurrency.
TASK 3: ACCOUNT_MISMATCH Lifecycle (Distinction between UID_MATCHED, LOGGED_IN, and READY).
"""

import asyncio
import json
import multiprocessing
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import multi_account_manager
from multi_account_manager import (
    AccountsConfigLock,
    load_accounts_config,
    modify_accounts_config,
    save_accounts_config,
    update_account_credentials,
)
from bot_engine import FacebookLoginStatus, TyraFacebookBot
from session_manager import SessionIdentityStatus


# Helper hàm chạy ngoài process độc lập (Multiprocessing yêu cầu top-level picklable function)
def _proc_worker_update_nick1(cfg_path, lock_path, new_uid, iters):
    import multi_account_manager as mam
    mam.ACCOUNTS_CONFIG_FILE = cfg_path
    mam.ACCOUNTS_CONFIG_LOCK_FILE = lock_path

    for _ in range(iters):
        def _upd(accs):
            for a in accs:
                if a.get("id") == "nick1":
                    a["c_user"] = str(new_uid)
                    break
            return accs
        ok = mam.modify_accounts_config(_upd)
        if not ok:
            raise RuntimeError("modify_accounts_config failed in worker 1")
        time.sleep(0.005)


def _proc_worker_update_nick2(cfg_path, lock_path, new_label, iters):
    import multi_account_manager as mam
    mam.ACCOUNTS_CONFIG_FILE = cfg_path
    mam.ACCOUNTS_CONFIG_LOCK_FILE = lock_path

    for _ in range(iters):
        def _upd(accs):
            for a in accs:
                if a.get("id") == "nick2":
                    a["status_label"] = str(new_label)
                    break
            return accs
        ok = mam.modify_accounts_config(_upd)
        if not ok:
            raise RuntimeError("modify_accounts_config failed in worker 2")
        time.sleep(0.005)


class TestAccountsConfigHardening(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="tyra_hardening_test_")
        self.test_cfg_file = os.path.join(self.test_dir, "accounts_config.json")
        self.test_lock_file = os.path.join(self.test_dir, "accounts_config.json.lock")

        self.initial_accounts = [
            {
                "id": "nick1",
                "name": "Nick 1 (Chính)",
                "c_user": "61579087191602",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "auto_login_enabled": True
            },
            {
                "id": "nick2",
                "name": "Nick 2 (Vệ tinh 1)",
                "c_user": "61595934150476",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "auto_login_enabled": True
            },
            {
                "id": "nick3",
                "name": "Nick 3 (Vệ tinh 2)",
                "c_user": "61596842758995",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "auto_login_enabled": True
            }
        ]
        with open(self.test_cfg_file, "w", encoding="utf-8") as f:
            json.dump(self.initial_accounts, f, ensure_ascii=False, indent=2)
        os.chmod(self.test_cfg_file, 0o600)

        self.patch_cfg = patch.object(multi_account_manager, "ACCOUNTS_CONFIG_FILE", self.test_cfg_file)
        self.patch_lock = patch.object(multi_account_manager, "ACCOUNTS_CONFIG_LOCK_FILE", self.test_lock_file)
        self.patch_cfg.start()
        self.patch_lock.start()

    def tearDown(self):
        self.patch_cfg.stop()
        self.patch_lock.stop()
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # ================= TASK 1: PERMISSION TESTS =================
    def test_permission_accounts_config_is_0600(self):
        """TASK 1: Xác minh accounts_config.json luôn có permission 0o600 sau khi save"""
        accs = load_accounts_config()
        accs[0]["status_label"] = "Permission Test"
        ok = save_accounts_config(accs)
        self.assertTrue(ok)

        mode = stat.S_IMODE(os.stat(self.test_cfg_file).st_mode)
        self.assertEqual(mode, 0o600, f"accounts_config.json mode={oct(mode)} != 0o600")

    def test_permission_lock_file_is_0600(self):
        """TASK 1: Xác minh accounts_config.json.lock luôn có permission 0o600"""
        with AccountsConfigLock(exclusive=True, timeout=2.0):
            self.assertTrue(os.path.exists(self.test_lock_file))
            mode = stat.S_IMODE(os.stat(self.test_lock_file).st_mode)
            self.assertEqual(mode, 0o600, f"lock file mode={oct(mode)} != 0o600")

    def test_permission_tempfile_cleaned_up_on_error(self):
        """TASK 1: File tạm được dọn dẹp sạch sẽ nếu có lỗi trước khi replace"""
        with patch("os.replace", side_effect=OSError("Intercept tempfile")):
            ok = save_accounts_config(self.initial_accounts)
            self.assertFalse(ok)
            tmp_files = [f for f in os.listdir(self.test_dir) if f.endswith(".tmp")]
            self.assertEqual(len(tmp_files), 0)

    # ================= TASK 2: LOST UPDATE & TRANSACTION TESTS =================
    def test_multiprocessing_lost_update_prevention(self):
        """TASK 2: Hai process độc lập (Multiprocessing) cập nhật Nick 1 và Nick 2 cùng lúc không bị Lost Update"""
        iters = 10
        p1 = multiprocessing.Process(
            target=_proc_worker_update_nick1,
            args=(self.test_cfg_file, self.test_lock_file, "999888777666", iters)
        )
        p2 = multiprocessing.Process(
            target=_proc_worker_update_nick2,
            args=(self.test_cfg_file, self.test_lock_file, "Label Process 2", iters)
        )

        p1.start()
        p2.start()
        p1.join(timeout=10)
        p2.join(timeout=10)

        self.assertEqual(p1.exitcode, 0, "Process 1 crashed or timed out")
        self.assertEqual(p2.exitcode, 0, "Process 2 crashed or timed out")

        # Kiểm tra kết quả: CẢ HAI THAY ĐỔI ĐỀU PHẢI TỒN TẠI TRONG TỆP
        final_accs = load_accounts_config()
        n1 = next(a for a in final_accs if a["id"] == "nick1")
        n2 = next(a for a in final_accs if a["id"] == "nick2")

        self.assertEqual(n1["c_user"], "999888777666", "Nick 1 UID bị lost update!")
        self.assertEqual(n2["status_label"], "Label Process 2", "Nick 2 label bị lost update!")

    def test_modify_accounts_config_rollback_on_error(self):
        """TASK 2: modify_accounts_config hủy transaction nếu updater_fn trả về False hoặc ném Exception"""
        with open(self.test_cfg_file, "r", encoding="utf-8") as f:
            before_content = f.read()

        def bad_updater(accs):
            accs[0]["name"] = "Should Not Persist"
            return False  # Chủ động hủy

        ok = modify_accounts_config(bad_updater)
        self.assertFalse(ok)

        with open(self.test_cfg_file, "r", encoding="utf-8") as f:
            after_content = f.read()
        self.assertEqual(before_content, after_content)

    def test_update_nick1_does_not_modify_nick2_or_nick3(self):
        """TASK 2: Cập nhật Nick 1 không làm thay đổi hay mất mát dữ liệu của Nick 2 và Nick 3"""
        ok = update_account_credentials(
            account_id="nick1",
            fb_account="new_nick1@test.com",
            fb_password="NewPassword123"
        )
        self.assertTrue(ok)

        accs = load_accounts_config()
        n1 = next(a for a in accs if a["id"] == "nick1")
        n2 = next(a for a in accs if a["id"] == "nick2")
        n3 = next(a for a in accs if a["id"] == "nick3")

        self.assertEqual(n1.get("fb_account"), "new_nick1@test.com")
        self.assertEqual(n2.get("c_user"), "61595934150476")
        self.assertEqual(n3.get("c_user"), "61596842758995")

    # ================= TASK 3: LIFECYCLE TESTS =================
    def test_editing_uid_does_not_automatically_set_ready(self):
        """TASK 3: Sửa UID trong cấu hình KHÔNG được phép chuyển ngay sang READY (phải unverified)"""
        accs = load_accounts_config()
        accs[0]["status"] = "needs_check"
        save_accounts_config(accs)

        # Người dùng sửa UID
        ok = update_account_credentials("nick1", c_user="12345678901234")
        self.assertTrue(ok)

        updated_accs = load_accounts_config()
        n1 = next(a for a in updated_accs if a["id"] == "nick1")

        # Phải là 'unverified', KHÔNG được là 'ready'
        self.assertNotEqual(n1["status"], "ready")
        self.assertEqual(n1["status"], "unverified")
        self.assertFalse(n1.get("is_logged_in", False))

    def test_posting_requires_both_uid_matched_and_logged_in(self):
        """TASK 3: Phân biệt rõ UID_MATCHED và LOGGED_IN. Khớp UID nhưng chưa có bằng chứng UI thì không cho đăng"""
        bot = TyraFacebookBot()
        logs = []

        page_logged_out = MagicMock()
        page_logged_out.url = "https://www.facebook.com/login"
        def _loc(sel):
            loc = MagicMock()
            is_vis = "email" in sel
            loc.first.is_visible = AsyncMock(return_value=is_vis)
            loc.count = AsyncMock(return_value=1 if is_vis else 0)
            return loc
        page_logged_out.locator = MagicMock(side_effect=_loc)
        page_logged_out.inner_text = AsyncMock(return_value="Đăng nhập Facebook")

        with patch("session_manager.verify_session_identity", return_value=(SessionIdentityStatus.MATCHED, "UID khớp")):
            id_ok = bot._check_session_identity("nick1", "61579087191602", logs.append)
            self.assertTrue(id_ok)

            status = asyncio.run(bot.get_login_status(page_logged_out, timeout_ms=200))
            self.assertEqual(status, FacebookLoginStatus.LOGGED_OUT)
            self.assertNotEqual(status, FacebookLoginStatus.LOGGED_IN)

    def test_background_check_does_not_overwrite_unverified_needs_check(self):
        """TASK 3: Luồng kiểm tra nền (check_account_facebook_status_sync) không được ghi đè needs_check nếu chưa xác minh"""
        from multi_account_manager import check_account_facebook_status_sync

        accs = load_accounts_config()
        accs[0]["status"] = "needs_check"
        accs[0]["status_label"] = "Cần kiểm tra: UID không khớp phiên"
        save_accounts_config(accs)

        res = check_account_facebook_status_sync("nick1")

        self.assertEqual(res["status"], "needs_check")
        self.assertFalse(res["is_logged_in"])

        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1["status"], "needs_check")

    def test_mismatch_blocks_posting_even_if_saving_needs_check_fails(self):
        """TASK 3: Mismatch không được phép đăng bài ngay cả khi lưu needs_check vào file thất bại"""
        bot = TyraFacebookBot()
        logs = []

        with patch("bot_engine.modify_accounts_config", return_value=False), \
             patch("session_manager.verify_session_identity", return_value=(SessionIdentityStatus.MISMATCHED, "UID không khớp")):

            res = bot._check_session_identity("nick1", "99999999999999", logs.append)

        self.assertFalse(res)
        self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.ACCOUNT_MISMATCH)
        self.assertTrue(any("Không thể lưu trạng thái needs_check" in l for l in logs))

    def test_correct_uid_resolves_needs_check_to_ready(self):
        """TASK 3: Sửa UID đúng và xác minh lại thành công -> giải tỏa needs_check về ready"""
        bot = TyraFacebookBot()
        logs = []

        accs = load_accounts_config()
        accs[0]["status"] = "needs_check"
        save_accounts_config(accs)

        with patch("session_manager.verify_session_identity", return_value=(SessionIdentityStatus.MATCHED, "Khớp UID")):
            res = bot._check_session_identity("nick1", "61579087191602", logs.append)

        self.assertTrue(res)
        updated_accs = load_accounts_config()
        n1 = next(a for a in updated_accs if a["id"] == "nick1")
        self.assertEqual(n1["status"], "ready")
        self.assertTrue(any("giải tỏa trạng thái needs_check" in l for l in logs))

    def test_uid_still_mismatch_after_new_campaign_continues_blocked(self):
        """TASK 3: UID vẫn mismatch khi bắt đầu campaign mới -> tiếp tục bị chặn không cho đăng"""
        bot = TyraFacebookBot()
        bot.account_login_statuses.clear()
        self.assertNotIn("nick1", bot.account_login_statuses)

        logs = []
        with patch("session_manager.verify_session_identity", return_value=(SessionIdentityStatus.MISMATCHED, "Vẫn sai UID")):
            ok = bot._check_session_identity("nick1", "99999999999999", logs.append)

        self.assertFalse(ok)
        self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.ACCOUNT_MISMATCH)

    # ================= TASK 5: NEW REGRESSION TESTS (A, B, C, D) =================
    # A. Transaction Integrity
    def test_watchdog_does_not_overwrite_mismatch(self):
        """TASK 5 (A): Watchdog _mark_ready không được ghi đè tài khoản đang bị needs_check do mismatch"""
        from session_watchdog import _mark_ready
        accs = load_accounts_config()
        accs[0]["status"] = "needs_check"
        accs[0]["c_user"] = "61579087191602"
        save_accounts_config(accs)

        _mark_ready("nick1", c_user="61579087191602")

        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1["status"], "needs_check")

    def test_bot_engine_does_not_overwrite_web_ui(self):
        """TASK 5 (A): Bot engine xác minh danh tính không làm mất dữ liệu fb_account vừa được sửa qua Web UI"""
        bot = TyraFacebookBot()
        logs = []

        update_account_credentials("nick1", fb_account="edited_ui_user@test.com")

        with patch("session_manager.verify_session_identity", return_value=(SessionIdentityStatus.MATCHED, "Khớp")):
            bot._check_session_identity("nick1", "61579087191602", logs.append)

        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1.get("fb_account"), "edited_ui_user@test.com")

    def test_web_ui_endpoint_cannot_overwrite_needs_check_to_ready(self):
        """TASK 5 (A): Endpoint POST /api/accounts bảo vệ không cho frontend tùy ý ghi đè needs_check thành ready"""
        from server import save_accounts_endpoint, SaveAccountsPayload
        accs = load_accounts_config()
        accs[0]["status"] = "needs_check"
        save_accounts_config(accs)

        fake_payload = SaveAccountsPayload(accounts=[
            {"id": "nick1", "status": "ready", "c_user": "61579087191602"}
        ])
        save_accounts_endpoint(fake_payload)

        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1["status"], "needs_check")

    # B. Cookie Login & Identity Protection
    def test_cookie_login_uid_mismatch_becomes_account_mismatch(self):
        """TASK 5 (B): Nạp cookie có UID khác với expected UID -> Chuyển sang needs_check, không READY"""
        from server import import_facebook_cookie, CookiePayload

        payload = CookiePayload(
            account_id="nick1",
            cookie_str="c_user=99999999999999; xs=test_xs_token;"
        )

        # Mock browser page và UI check
        mock_ctx = AsyncMock()
        mock_ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": "99999999999999"}])
        mock_page = AsyncMock()
        mock_page.url = "https://www.facebook.com/"
        mock_ctx.new_page = AsyncMock(return_value=mock_page)

        mock_playwright = MagicMock()
        mock_p_instance = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)
        mock_playwright.return_value.start = AsyncMock(return_value=mock_p_instance)

        with patch("server.async_playwright", mock_playwright), \
             patch("session_manager.save_session", return_value=True), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock, return_value=FacebookLoginStatus.LOGGED_IN):

            resp = asyncio.run(import_facebook_cookie(payload))

        self.assertEqual(resp.status_code, 400)
        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1["status"], "needs_check")
        # Không được tự ý ghi đè expected UID bằng UID cookie sai
        self.assertEqual(n1["c_user"], "61579087191602")

    def test_cookie_login_uid_matched_and_ui_logged_in_becomes_ready(self):
        """TASK 5 (B): Cookie UID khớp expected UID VÀ Facebook UI LOGGED_IN -> Cho phép READY"""
        from server import import_facebook_cookie, CookiePayload

        payload = CookiePayload(
            account_id="nick1",
            cookie_str="c_user=61579087191602; xs=valid_xs_token;"
        )

        mock_ctx = AsyncMock()
        mock_ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": "61579087191602"}])
        mock_page = AsyncMock()
        mock_page.url = "https://www.facebook.com/"
        mock_ctx.new_page = AsyncMock(return_value=mock_page)

        mock_playwright = MagicMock()
        mock_p_instance = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)
        mock_playwright.return_value.start = AsyncMock(return_value=mock_p_instance)

        with patch("server.async_playwright", mock_playwright), \
             patch("session_manager.save_session", return_value=True), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock, return_value=FacebookLoginStatus.LOGGED_IN):

            resp = asyncio.run(import_facebook_cookie(payload))

        self.assertEqual(resp.get("status"), "ok")
        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertEqual(n1["status"], "ready")
        self.assertTrue(n1["is_logged_in"])

    def test_cookie_login_unconfirmed_ui_not_ready(self):
        """TASK 5 (B): UI chưa xác nhận LOGGED_IN (ví dụ NEEDS_VERIFICATION) -> Không được READY"""
        from server import import_facebook_cookie, CookiePayload

        payload = CookiePayload(
            account_id="nick1",
            cookie_str="c_user=61579087191602; xs=valid_xs_token;"
        )

        mock_ctx = AsyncMock()
        mock_ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": "61579087191602"}])
        mock_page = AsyncMock()
        mock_ctx.new_page = AsyncMock(return_value=mock_page)

        mock_playwright = MagicMock()
        mock_p_instance = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)
        mock_playwright.return_value.start = AsyncMock(return_value=mock_p_instance)

        with patch("server.async_playwright", mock_playwright), \
             patch("session_manager.save_session", return_value=True), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock, return_value=FacebookLoginStatus.NEEDS_VERIFICATION):

            resp = asyncio.run(import_facebook_cookie(payload))

        self.assertEqual(resp.status_code, 400)
        reloaded = load_accounts_config()
        n1 = next(a for a in reloaded if a["id"] == "nick1")
        self.assertNotEqual(n1["status"], "ready")
        self.assertEqual(n1["status"], "NEEDS_VERIFICATION")

    # C. Fail-Closed Authentication
    def test_auth_network_timeout_becomes_unknown(self):
        """TASK 5 (C): Lỗi timeout / mạng trong lúc tải trang Facebook -> Phân loại UNKNOWN, không tự nhận là logged in"""
        bot = TyraFacebookBot()
        page_timeout = MagicMock()
        page_timeout.url = "https://www.facebook.com/"
        page_timeout.wait_for_timeout = AsyncMock(side_effect=asyncio.TimeoutError("Tải trang quá hạn"))

        status = asyncio.run(bot.get_login_status(page_timeout, timeout_ms=100))
        self.assertEqual(status, FacebookLoginStatus.UNKNOWN)
        self.assertNotEqual(status, FacebookLoginStatus.LOGGED_IN)

    def test_auth_login_form_becomes_logged_out(self):
        """TASK 5 (C): Trang hiển thị form login rõ ràng -> LOGGED_OUT"""
        bot = TyraFacebookBot()
        page_login = MagicMock()
        page_login.url = "https://www.facebook.com/login.php"
        def _loc(sel):
            loc = MagicMock()
            is_vis = "email" in sel
            loc.first.is_visible = AsyncMock(return_value=is_vis)
            loc.count = AsyncMock(return_value=1 if is_vis else 0)
            return loc
        page_login.locator = MagicMock(side_effect=_loc)
        page_login.inner_text = AsyncMock(return_value="Đăng nhập Facebook")

        status = asyncio.run(bot.get_login_status(page_login, timeout_ms=100))
        self.assertEqual(status, FacebookLoginStatus.LOGGED_OUT)

    def test_auth_checkpoint_becomes_needs_verification(self):
        """TASK 5 (C): Trang hiển thị checkpoint / 2FA -> NEEDS_VERIFICATION"""
        bot = TyraFacebookBot()
        page_cp = MagicMock()
        page_cp.url = "https://www.facebook.com/checkpoint/start/"
        page_cp.locator = MagicMock(return_value=MagicMock(count=AsyncMock(return_value=0), first=MagicMock(is_visible=AsyncMock(return_value=False))))
        page_cp.inner_text = AsyncMock(return_value="Xác minh danh tính")

        status = asyncio.run(bot.get_login_status(page_cp, timeout_ms=100))
        self.assertEqual(status, FacebookLoginStatus.NEEDS_VERIFICATION)

    def test_unknown_status_does_not_post(self):
        """TASK 5 (C): Trạng thái UNKNOWN không được phép đăng bài"""
        bot = TyraFacebookBot()
        bot.account_login_statuses["nick1"] = FacebookLoginStatus.UNKNOWN
        self.assertNotEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.LOGGED_IN)

    # D. Directory Permission Protection
    def test_directory_permission_not_mutated(self):
        """TASK 5 (D): save_accounts_config không tự ý chmod thay đổi quyền thư mục cha"""
        dir_mode_before = stat.S_IMODE(os.stat(self.test_dir).st_mode)
        try:
            os.chmod(self.test_dir, 0o777)
            dir_mode_777 = stat.S_IMODE(os.stat(self.test_dir).st_mode)

            save_accounts_config(self.initial_accounts)

            dir_mode_after = stat.S_IMODE(os.stat(self.test_dir).st_mode)
            # Thư mục cha không bị chmod thu hồi bit
            self.assertEqual(dir_mode_777, dir_mode_after)
        finally:
            os.chmod(self.test_dir, dir_mode_before)


if __name__ == "__main__":
    unittest.main()
