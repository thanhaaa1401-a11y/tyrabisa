"""
Test Suite: Kiểm thử Quản lý Session và Định danh Tài khoản (9 Kịch Bản Bắt Buộc)

Các kịch bản:
1. Hai tài khoản có UID khác nhau.
2. Hai tài khoản vô tình bị cấu hình trùng UID.
3. Tài khoản A không thể đọc / ghi đè session của tài khoản B.
4. UID session không khớp UID cấu hình (MISMATCHED -> dừng tác vụ, không xoá cookie).
5. File session bị thiếu (UNVERIFIED / graceful fallback).
6. File session bị lỗi định dạng (Corrupted JSON -> sao lưu file hỏng, không crash).
7. Hai tác vụ cùng yêu cầu sử dụng một Browser Profile (Profile lock an toàn).
8. Browser đóng bất thường (Stale lock được dọn khi PID chết; Lock còn sống không bị xoá).
9. Facebook yêu cầu Checkpoint (Dừng khẩn cấp, đánh dấu NEEDS_CHECK, không retry).
"""

import asyncio
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock, AsyncMock, patch

from session_manager import (
    SessionIdentityStatus,
    verify_session_identity,
    save_session,
    load_session,
    load_session_cookies,
    clear_session,
    get_session_file,
    SESSION_CACHE_DIR,
)
from multi_account_manager import (
    check_duplicate_accounts,
    clean_singleton_lock_for_dir,
    is_profile_locked,
    get_profile_async_lock,
)
from bot_engine import TyraFacebookBot


class TestSessionAndIdentity(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="tyra_test_session_")
        self.orig_session_cache_dir = SESSION_CACHE_DIR

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Kịch bản 1: Hai tài khoản có UID khác nhau
    # -------------------------------------------------------------------------
    def test_scenario_1_two_accounts_different_uids(self):
        """Hai tài khoản có UID khác nhau hoạt động độc lập và xác minh thành công"""
        acc_1_id = "nick_test_1"
        acc_1_uid = "100011112222333"

        acc_2_id = "nick_test_2"
        acc_2_uid = "100044445555666"

        # Xác minh nick 1 với UID của nick 1
        st1, msg1 = verify_session_identity(acc_1_id, acc_1_uid, expected_uid=acc_1_uid)
        self.assertEqual(st1, SessionIdentityStatus.MATCHED)
        self.assertIn("khớp", msg1)

        # Xác minh nick 2 với UID của nick 2
        st2, msg2 = verify_session_identity(acc_2_id, acc_2_uid, expected_uid=acc_2_uid)
        self.assertEqual(st2, SessionIdentityStatus.MATCHED)
        self.assertIn("khớp", msg2)

        # Lưu session độc lập cho 2 nick
        cookies_1 = [{"domain": ".facebook.com", "name": "c_user", "value": acc_1_uid},
                     {"domain": ".facebook.com", "name": "xs", "value": "test_xs_1"}]
        cookies_2 = [{"domain": ".facebook.com", "name": "c_user", "value": acc_2_uid},
                     {"domain": ".facebook.com", "name": "xs", "value": "test_xs_2"}]

        with patch("session_manager.get_session_file", side_effect=lambda a: os.path.join(self.test_dir, f"{a}_session.json")), \
             patch("session_manager.get_legacy_cookie_file", side_effect=lambda a: os.path.join(self.test_dir, f"{a}_cookies.json")):
            save_session(acc_1_id, cookies_1, c_user=acc_1_uid)
            save_session(acc_2_id, cookies_2, c_user=acc_2_uid)

            data1 = load_session(acc_1_id)
            data2 = load_session(acc_2_id)

            self.assertIsNotNone(data1)
            self.assertIsNotNone(data2)
            self.assertEqual(data1["c_user"], acc_1_uid)
            self.assertEqual(data2["c_user"], acc_2_uid)
            self.assertNotEqual(data1["c_user"], data2["c_user"])

    # -------------------------------------------------------------------------
    # Kịch bản 2: Hai tài khoản vô tình bị cấu hình trùng UID
    # -------------------------------------------------------------------------
    def test_scenario_2_two_accounts_duplicate_uids(self):
        """Phát hiện và cảnh báo khi 2 tài khoản bị gán trùng UID hoặc thông tin định danh"""
        mock_accounts = [
            {"id": "nick1", "c_user": "61599999999999", "name": "Nick 1"},
            {"id": "nick2", "c_user": "61588888888888", "name": "Nick 2"},
            {"id": "nick3", "c_user": "61599999999999", "name": "Nick 3 (Trùng UID Nick 1)"},
        ]
        with patch("multi_account_manager.load_accounts_config", return_value=mock_accounts), \
             patch("os.path.exists", return_value=False):
            res = check_duplicate_accounts()
            self.assertTrue(res["has_duplicates"])
            self.assertTrue(len(res["duplicates"]) > 0)
            self.assertIn("trùng", res["message"].lower())
            self.assertTrue(any("61599999999999" in d for d in res["duplicates"]))

    # -------------------------------------------------------------------------
    # Kịch bản 3: Tài khoản A không thể đọc hoặc ghi đè session của tài khoản B
    # -------------------------------------------------------------------------
    def test_scenario_3_account_isolation_no_cross_read(self):
        """Session của tài khoản A độc lập hoàn toàn, không thể bị nạp chéo cho tài khoản B"""
        nick_a = "nick_a"
        nick_b = "nick_b"
        cookies_a = [{"domain": ".facebook.com", "name": "c_user", "value": "111111111"},
                     {"domain": ".facebook.com", "name": "xs", "value": "secret_xs_a"}]

        # Giả sử file session của nick_b vô tình bị ghi đè payload của nick_a
        path_b = os.path.join(self.test_dir, f"{nick_b}_session.json")
        payload_contaminated = {
            "account_id": nick_a,  # Khác với nick_b
            "c_user": "111111111",
            "saved_at": "2026-11-22 00:00:00",
            "saved_at_ts": time.time(),
            "cookies": cookies_a
        }
        with open(path_b, "w", encoding="utf-8") as f:
            json.dump(payload_contaminated, f)

        with patch("session_manager.get_session_file", return_value=path_b):
            # load_session của nick_b phải từ chối nạp vì account_id bên trong là nick_a
            loaded = load_session(nick_b)
            self.assertIsNone(loaded, "load_session phải từ chối nạp file mang account_id của nick khác!")

    # -------------------------------------------------------------------------
    # Kịch bản 4: UID session không khớp UID cấu hình (MISMATCHED)
    # -------------------------------------------------------------------------
    def test_scenario_4_session_uid_mismatch(self):
        """Khi UID không khớp: Dừng thao tác, KHÔNG xoá cookie, đánh dấu NEEDS_CHECK"""
        bot = TyraFacebookBot()
        account_id = "nick1"
        configured_uid = "61579087191602"
        actual_session_uid = "61599999999999"  # Bị lệch UID

        logs = []
        def log_cb(msg):
            logs.append(msg)

        mock_accs = [{"id": "nick1", "c_user": configured_uid, "status": "ready"}]
        test_cfg = os.path.join(self.test_dir, "accounts_config.json")
        with open(test_cfg, "w", encoding="utf-8") as f:
            json.dump(mock_accs, f)

        def _mock_modify(updater_fn):
            res = updater_fn(mock_accs)
            if res is not False:
                with open(test_cfg, "w", encoding="utf-8") as f:
                    json.dump(mock_accs, f)
                return True
            return False

        with patch("bot_engine.modify_accounts_config", side_effect=_mock_modify), \
             patch("bot_engine.load_accounts_config", return_value=mock_accs), \
             patch("session_manager.BASE_DIR", self.test_dir), \
             patch("bot_engine.save_accounts_config") as mock_save_accs, \
             patch("session_manager.clear_session") as mock_clear_session:

            result = bot._check_session_identity(account_id, actual_session_uid, log_cb)

            # Phải trả về False để dừng tác vụ
            self.assertFalse(result)
            # TUYỆT ĐỐI KHÔNG gọi clear_session
            mock_clear_session.assert_not_called()
            # Phải đánh dấu status thành needs_check
            self.assertEqual(mock_accs[0]["status"], "needs_check")
            # Log phải chứa thông báo MISMATCH rõ ràng
            self.assertTrue(any("MISMATCH" in l for l in logs))

    # -------------------------------------------------------------------------
    # Kịch bản 5: File session bị thiếu
    # -------------------------------------------------------------------------
    def test_scenario_5_session_file_missing(self):
        """Khi file session không tồn tại: load_session trả về None một cách an toàn không gây crash"""
        non_existent_id = "non_existent_account_123"
        with patch("session_manager.get_session_file", return_value=os.path.join(self.test_dir, "ghost.json")):
            res = load_session(non_existent_id)
            self.assertIsNone(res)
            cookies = load_session_cookies(non_existent_id)
            self.assertEqual(cookies, [])

    # -------------------------------------------------------------------------
    # Kịch bản 6: File session bị lỗi định dạng (Corrupted JSON)
    # -------------------------------------------------------------------------
    def test_scenario_6_session_file_corrupted(self):
        """Khi file session bị hỏng (corrupted JSON): Tự động sao lưu file hỏng, trả None, không crash"""
        corrupted_path = os.path.join(self.test_dir, "corrupted_session.json")
        # Ghi nội dung JSON rách/lỗi
        with open(corrupted_path, "w", encoding="utf-8") as f:
            f.write("{\"account_id\": \"nick1\", \"cookies\": [MALFORMED_JSON_HERE...")

        with patch("session_manager.get_session_file", return_value=corrupted_path):
            res = load_session("nick1")
            self.assertIsNone(res)

            # Kiểm tra xem file backup .corrupted có được tạo không
            corrupted_backups = [f for f in os.listdir(self.test_dir) if ".corrupted." in f]
            self.assertTrue(len(corrupted_backups) > 0, "Phải tạo bản sao lưu .corrupted cho file lỗi!")

    # -------------------------------------------------------------------------
    # Kịch bản 7: Hai tác vụ cùng yêu cầu sử dụng một Browser Profile
    # -------------------------------------------------------------------------
    def test_scenario_7_two_tasks_same_browser_profile(self):
        """Cơ chế Profile Lock ngăn chặn 2 tác vụ cùng lúc can thiệp vào một Browser Profile"""
        async def run_test():
            profile_dir = os.path.join(self.test_dir, ".chrome_profile_shared")
            os.makedirs(profile_dir, exist_ok=True)

            lock1 = get_profile_async_lock(profile_dir)
            lock2 = get_profile_async_lock(profile_dir)

            # Cùng một thư mục profile thì lock object là một
            self.assertIs(lock1, lock2)

            # Giả lập Tác vụ A chiếm lock
            await lock1.acquire()
            self.assertTrue(lock1.locked())

            # Tác vụ B kiểm tra lock
            task_b_can_acquire = False
            try:
                # Thử acquire có timeout
                await asyncio.wait_for(lock2.acquire(), timeout=0.1)
                task_b_can_acquire = True
            except asyncio.TimeoutError:
                task_b_can_acquire = False

            self.assertFalse(task_b_can_acquire, "Tác vụ B không được phép chiếm profile khi Tác vụ A đang chạy!")
            lock1.release()

        asyncio.run(run_test())

    # -------------------------------------------------------------------------
    # Kịch bản 8: Browser đóng bất thường & Stale Lock Recovery
    # -------------------------------------------------------------------------
    def test_scenario_8_browser_abnormal_closure_stale_lock(self):
        """
        Xử lý SingletonLock an toàn:
        - Nếu PID đang sống: TUYỆT ĐỐI KHÔNG XÓA LOCK, báo lỗi an toàn.
        - Nếu PID đã chết (stale lock do crash): Dọn dẹp sạch sẽ.
        """
        profile_dir = os.path.join(self.test_dir, ".chrome_profile_crash")
        os.makedirs(profile_dir, exist_ok=True)
        lock_file = os.path.join(profile_dir, "SingletonLock")

        # Trường hợp A: Lock trỏ đến PID đang sống (PID của chính tiến trình test hiện tại)
        current_pid = os.getpid()
        os.symlink(f"myhostname-{current_pid}", lock_file)

        is_locked, pid, reason = is_profile_locked(profile_dir)
        self.assertTrue(is_locked, "Phải phát hiện profile đang bị PID sống chiếm giữ!")
        self.assertEqual(pid, current_pid)

        # Thử dọn lock khi tiến trình còn sống -> PHẢI TỪ CHỐI
        cleaned, _, msg = clean_singleton_lock_for_dir(profile_dir)
        self.assertFalse(cleaned, "Không được phép xoá lock khi Chrome đang chạy!")
        self.assertTrue(os.path.islink(lock_file) or os.path.lexists(lock_file), "File SingletonLock phải còn nguyên!")

        # Trường hợp B: Lock trỏ đến PID chết (stale lock, ví dụ PID 99999999)
        os.unlink(lock_file)
        fake_dead_pid = 99999999
        os.symlink(f"myhostname-{fake_dead_pid}", lock_file)

        is_locked_stale, pid_stale, _ = is_profile_locked(profile_dir)
        self.assertFalse(is_locked_stale, "Stale lock từ PID chết không được coi là active lock!")

        # Dọn stale lock -> PHẢI THÀNH CÔNG
        cleaned_stale, _, msg_stale = clean_singleton_lock_for_dir(profile_dir)
        self.assertTrue(cleaned_stale)
        self.assertFalse(os.path.lexists(lock_file), "Stale lock phải được dọn dẹp sạch sẽ!")

    # -------------------------------------------------------------------------
    # Kịch bản 9: Facebook yêu cầu Checkpoint (Dừng khẩn cấp, không retry)
    # -------------------------------------------------------------------------
    def test_scenario_9_facebook_checkpoint_demanded_halt(self):
        """Khi Facebook yêu cầu Checkpoint / Xác minh bảo mật: Dừng ngay, đánh dấu trạng thái, không retry"""
        async def run_checkpoint_test():
            bot = TyraFacebookBot()
            account_id = "nick1"

            mock_page = AsyncMock()
            mock_page.url = "https://www.facebook.com/checkpoint/?next=https%3A%2F%2Fwww.facebook.com"
            mock_page.screenshot = AsyncMock()
            mock_page.content = AsyncMock(return_value="<html><body>Checkpoint verification</body></html>")
            mock_ctx = AsyncMock()
            mock_ctx.cookies.return_value = []

            logs = []
            def log_cb(msg):
                logs.append(msg)

            with patch("bot_engine.can_attempt_login", return_value=(True, "OK")), \
                 patch("multi_account_manager.load_accounts_config", return_value=[{"id": "nick1", "status": "ready"}]), \
                 patch("multi_account_manager.save_accounts_config") as mock_save:

                # Gọi ensure_facebook_logged_in khi page đang ở URL checkpoint
                result = await bot.ensure_facebook_logged_in(
                    fb_page=mock_page,
                    account_id=account_id,
                    ctx=mock_ctx,
                    log_callback=log_cb,
                    is_retry=False
                )

                # Phải trả về False (Dừng ngay)
                self.assertFalse(result)
                # Phải ghi log CHECKPOINT DETECTED
                self.assertTrue(any("CHECKPOINT DETECTED" in l for l in logs))

        asyncio.run(run_checkpoint_test())


if __name__ == "__main__":
    unittest.main(verbosity=2)
