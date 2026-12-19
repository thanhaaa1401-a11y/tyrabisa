"""
Unit & Integration Tests for Enrollment Integrity (Phase 2.1)
Covers the 10 mandatory test scenarios:
1. expected_uid rỗng + watchdog phát hiện c_user → vẫn pending_enrollment.
2. expected_uid rỗng + status check → không cấp ready.
3. pending_enrollment + cookie đầy đủ c_user/xs → vẫn pending_enrollment.
4. expected_uid khớp + session hợp lệ → có thể ready.
5. expected_uid không khớp → needs_check.
6. needs_check không tự chuyển ready.
7. UID không đọc được → không cấp ready.
8. Nick1 pending không ảnh hưởng Nick2 ready.
9. Status check không tự ghi UID chưa được operator xác nhận.
10. Các trường cấu hình khác không bị ghi đè.
"""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import multi_account_manager as mam
from multi_account_manager import (
    check_account_facebook_status_sync,
    check_account_facebook_status,
    load_accounts_config,
    modify_accounts_config,
)
import session_watchdog


class TestEnrollmentIntegrity(unittest.TestCase):
    def setUp(self):
        self._orig_cfg = mam.ACCOUNTS_CONFIG_FILE
        self._orig_lock = mam.ACCOUNTS_CONFIG_LOCK_FILE

        self.test_dir = tempfile.mkdtemp()
        self.config_path = os.path.join(self.test_dir, "accounts_config.json")
        self.lock_path = os.path.join(self.test_dir, "accounts_config.json.lock")

        mam.ACCOUNTS_CONFIG_FILE = self.config_path
        mam.ACCOUNTS_CONFIG_LOCK_FILE = self.lock_path

        self.initial_accounts = [
            {
                "id": "nick1",
                "name": "Nick 1",
                "c_user": "100011111111111",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "is_logged_in": True,
                "fb_account": "0901234567",
                "two_factor_secret": "SECRET1",
                "profile_dir": ".chrome_nick1"
            },
            {
                "id": "nick2_pending",
                "name": "Nick 2 Pending",
                "c_user": "",
                "status": "pending_enrollment",
                "status_label": "Chờ xác nhận danh tính lần đầu",
                "is_logged_in": False,
                "fb_account": "0902222222",
                "two_factor_secret": "SECRET2",
                "profile_dir": ".chrome_nick2"
            },
            {
                "id": "nick3_needs_check",
                "name": "Nick 3 Needs Check",
                "c_user": "100033333333333",
                "status": "needs_check",
                "status_label": "Cần kiểm tra: Nghi ngờ phiên",
                "is_logged_in": False,
                "fb_account": "0903333333",
                "two_factor_secret": "SECRET3",
                "profile_dir": ".chrome_nick3"
            },
            {
                "id": "nick4_unverified",
                "name": "Nick 4 Unverified",
                "c_user": "",
                "status": "unverified",
                "status_label": "Chưa xác minh",
                "is_logged_in": False,
                "fb_account": "0904444444",
                "two_factor_secret": "SECRET4",
                "profile_dir": ".chrome_nick4"
            }
        ]
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.initial_accounts, f)

    def tearDown(self):
        mam.ACCOUNTS_CONFIG_FILE = self._orig_cfg
        mam.ACCOUNTS_CONFIG_LOCK_FILE = self._orig_lock
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # TEST 1: expected_uid rỗng + watchdog phát hiện c_user -> chuyển pending_enrollment
    # -------------------------------------------------------------------------
    def test_1_watchdog_detects_c_user_when_expected_uid_empty_keeps_pending(self):
        # Watchdog phát hiện c_user trên nick4 chưa có expected_uid
        session_watchdog._mark_ready("nick4_unverified", "100099999999999")

        accs = load_accounts_config()
        nick4 = next(a for a in accs if a["id"] == "nick4_unverified")
        self.assertEqual(nick4["status"], "pending_enrollment")
        self.assertEqual(nick4["c_user"], "", "Watchdog tuyệt đối không được tự lưu c_user chưa xác nhận")
        self.assertFalse(nick4["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 2: expected_uid rỗng + status check -> không cấp ready
    # -------------------------------------------------------------------------
    def test_2_status_check_when_expected_uid_empty_does_not_grant_ready(self):
        fake_cookie_rows = {
            "c_user": {"value": "100099999999999", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            res = check_account_facebook_status_sync("nick4_unverified")
            self.assertEqual(res["status"], "pending_enrollment")
            self.assertFalse(res["is_logged_in"])
            self.assertIsNone(res["c_user"])

            # Kiểm tra file config vẫn giữ unverified/pending, không bị cấp ready
            accs = load_accounts_config()
            nick4 = next(a for a in accs if a["id"] == "nick4_unverified")
            self.assertNotEqual(nick4["status"], "ready")
            self.assertEqual(nick4["c_user"], "")

    # -------------------------------------------------------------------------
    # TEST 3: pending_enrollment + cookie đầy đủ c_user/xs -> vẫn pending_enrollment
    # -------------------------------------------------------------------------
    def test_3_pending_enrollment_with_full_cookies_remains_pending(self):
        fake_cookie_rows = {
            "c_user": {"value": "100022222222222", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            # 1. Sync check
            res = check_account_facebook_status_sync("nick2_pending")
            self.assertEqual(res["status"], "pending_enrollment")
            self.assertFalse(res["is_logged_in"])

            # 2. Async check
            asyncio.run(check_account_facebook_status("nick2_pending"))
            accs = load_accounts_config()
            nick2 = next(a for a in accs if a["id"] == "nick2_pending")
            self.assertEqual(nick2["status"], "pending_enrollment")
            self.assertEqual(nick2["c_user"], "")
            self.assertFalse(nick2["is_logged_in"])

            # 3. Watchdog _mark_ready
            session_watchdog._mark_ready("nick2_pending", "100022222222222")
            accs = load_accounts_config()
            nick2 = next(a for a in accs if a["id"] == "nick2_pending")
            self.assertEqual(nick2["status"], "pending_enrollment")

    # -------------------------------------------------------------------------
    # TEST 4: expected_uid khớp + session hợp lệ -> có thể ready
    # -------------------------------------------------------------------------
    def test_4_matching_expected_uid_with_valid_session_grants_ready(self):
        fake_cookie_rows = {
            "c_user": {"value": "100011111111111", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            res = check_account_facebook_status_sync("nick1")
            self.assertEqual(res["status"], "ready")
            self.assertTrue(res["is_logged_in"])
            self.assertEqual(res["c_user"], "100011111111111")

            # Watchdog _mark_ready
            session_watchdog._mark_ready("nick1", "100011111111111")
            accs = load_accounts_config()
            nick1 = next(a for a in accs if a["id"] == "nick1")
            self.assertEqual(nick1["status"], "ready")
            self.assertTrue(nick1["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 5: expected_uid không khớp -> needs_check
    # -------------------------------------------------------------------------
    def test_5_expected_uid_mismatch_sets_needs_check(self):
        fake_cookie_rows = {
            "c_user": {"value": "999999999999999", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            # Sync check
            res = check_account_facebook_status_sync("nick1")
            self.assertEqual(res["status"], "needs_check")
            self.assertFalse(res["is_logged_in"])
            self.assertEqual(res["c_user"], "100011111111111")

            # Watchdog _mark_ready với mismatch UID
            session_watchdog._mark_ready("nick1", "999999999999999")
            accs = load_accounts_config()
            nick1 = next(a for a in accs if a["id"] == "nick1")
            self.assertEqual(nick1["status"], "needs_check")
            self.assertEqual(nick1["c_user"], "100011111111111", "UID đã xác nhận không được bị thay đổi khi mismatch")
            self.assertFalse(nick1["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 6: needs_check không tự chuyển ready
    # -------------------------------------------------------------------------
    def test_6_needs_check_never_automatically_becomes_ready(self):
        fake_cookie_rows = {
            "c_user": {"value": "100033333333333", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            # 1. Sync check
            res = check_account_facebook_status_sync("nick3_needs_check")
            self.assertEqual(res["status"], "needs_check")

            # 2. Async check
            asyncio.run(check_account_facebook_status("nick3_needs_check"))
            accs = load_accounts_config()
            nick3 = next(a for a in accs if a["id"] == "nick3_needs_check")
            self.assertEqual(nick3["status"], "needs_check")

            # 3. Watchdog _mark_ready
            session_watchdog._mark_ready("nick3_needs_check", "100033333333333")
            accs = load_accounts_config()
            nick3 = next(a for a in accs if a["id"] == "nick3_needs_check")
            self.assertEqual(nick3["status"], "needs_check")
            self.assertFalse(nick3["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 7: UID không đọc được -> không cấp ready
    # -------------------------------------------------------------------------
    def test_7_unreadable_or_missing_c_user_never_grants_ready(self):
        # 1. Watchdog với chuỗi rỗng hoặc None
        session_watchdog._mark_ready("nick1", "")
        accs = load_accounts_config()
        nick1 = next(a for a in accs if a["id"] == "nick1")
        self.assertNotEqual(nick1["status_label"], "Đã đăng nhập (UID: )")

        # 2. SQLite thiếu c_user
        fake_cookie_rows = {
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            res = check_account_facebook_status_sync("nick1")
            self.assertNotEqual(res["status"], "ready")
            self.assertFalse(res["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 8: Nick1 pending không ảnh hưởng Nick2 ready
    # -------------------------------------------------------------------------
    def test_8_nick_isolation_pending_does_not_affect_ready(self):
        # Thao tác trên nick4_unverified
        session_watchdog._mark_ready("nick4_unverified", "100099999999999")

        accs = load_accounts_config()
        n1 = next(a for a in accs if a["id"] == "nick1")
        n4 = next(a for a in accs if a["id"] == "nick4_unverified")

        # Nick 1 hoàn toàn giữ nguyên trạng thái ready
        self.assertEqual(n1["status"], "ready")
        self.assertTrue(n1["is_logged_in"])
        self.assertEqual(n1["c_user"], "100011111111111")

        # Nick 4 an toàn ở pending_enrollment
        self.assertEqual(n4["status"], "pending_enrollment")
        self.assertFalse(n4["is_logged_in"])

    # -------------------------------------------------------------------------
    # TEST 9: Status check không tự ghi UID chưa được operator xác nhận
    # -------------------------------------------------------------------------
    def test_9_status_check_never_writes_unconfirmed_uid_to_config(self):
        fake_cookie_rows = {
            "c_user": {"value": "100077777777777", "expired": False},
            "xs": {"value": "valid_xs", "expired": False}
        }
        with patch("multi_account_manager.read_cookie_rows", return_value=fake_cookie_rows):
            res = check_account_facebook_status_sync("nick4_unverified")
            self.assertIsNone(res["c_user"])

            asyncio.run(check_account_facebook_status("nick4_unverified"))
            accs = load_accounts_config()
            n4 = next(a for a in accs if a["id"] == "nick4_unverified")
            self.assertEqual(n4["c_user"], "", "Config tuyệt đối không được lưu UID chưa qua Phase 2 enrollment")
            self.assertNotEqual(n4["status"], "ready")

    # -------------------------------------------------------------------------
    # TEST 10: Các trường cấu hình khác không bị ghi đè
    # -------------------------------------------------------------------------
    def test_10_other_config_fields_not_overwritten(self):
        session_watchdog._mark_ready("nick1", "100011111111111")
        accs = load_accounts_config()
        n1 = next(a for a in accs if a["id"] == "nick1")

        self.assertEqual(n1["fb_account"], "0901234567")
        self.assertEqual(n1["two_factor_secret"], "SECRET1")
        self.assertEqual(n1["profile_dir"], ".chrome_nick1")
        self.assertEqual(n1["name"], "Nick 1")


if __name__ == "__main__":
    unittest.main()
