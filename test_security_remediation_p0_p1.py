"""
Security Remediation Validation Tests (P0/P1)
Covers:
1. P0-1: UNKNOWN Fallthrough Elimination (ensure_facebook_logged_in never falls through to login page)
2. P0-2: Missing c_user Fail-Closed (no save_session with invalid/empty UID, returns False)
3. First-Time Enrollment 2-Phase TOFU Prevention:
   - Phase 1: empty expected_uid returns HTTP 202 pending_enrollment, no ready, no UID write
   - Phase 2: confirmed_uid mismatch rejected with HTTP 400
   - Phase 2: confirmed_uid match accepted, writes config and session cache, grants ready
4. Account Isolation: Backup nick fallback disabled in _post_single_group
5. Normal Campaign Preflight:
   - Aborts immediately on needs_check
   - Aborts immediately on UID identity mismatch
   - Aborts immediately on UI status UNKNOWN / NEEDS_VERIFICATION / LOGGED_OUT
6. Transaction Integrity across CLI tools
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
from bot_engine import FacebookLoginStatus, TyraFacebookBot


class TestSecurityRemediationP0P1(unittest.TestCase):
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
                "c_user": "100012345678901",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "is_logged_in": True,
            },
            {
                "id": "nick2",
                "name": "Nick 2",
                "c_user": "100098765432109",
                "status": "ready",
                "status_label": "Đã đăng nhập",
                "is_logged_in": True,
            },
            {
                "id": "nick3_new",
                "name": "Nick 3 Mới",
                "c_user": "",
                "status": "unverified",
                "status_label": "Chưa xác minh",
                "is_logged_in": False,
            }
        ]
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.initial_accounts, f)

    def tearDown(self):
        mam.ACCOUNTS_CONFIG_FILE = self._orig_cfg
        mam.ACCOUNTS_CONFIG_LOCK_FILE = self._orig_lock
        shutil.rmtree(self.test_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # TASK 1: P0-1 UNKNOWN Fallthrough Elimination
    # --------------------------------------------------------------------------
    def test_p0_1_unknown_status_fails_closed_and_never_navigates_to_login(self):
        bot = TyraFacebookBot()
        fb_page = MagicMock()
        fb_page.url = "https://www.facebook.com/"
        fb_page.wait_for_timeout = AsyncMock()

        active_ctx = MagicMock()
        active_ctx.cookies = AsyncMock(return_value=[])

        # get_login_status returns UNKNOWN initially and UNKNOWN after waiting DOM
        bot.get_login_status = AsyncMock(return_value=FacebookLoginStatus.UNKNOWN)
        bot._perform_form_login = AsyncMock()
        bot.dismiss_scraping_warning = AsyncMock()

        res = asyncio.run(bot.ensure_facebook_logged_in(
            fb_page,
            group_url=fb_page.url,
            account_id="nick1",
            ctx=active_ctx,
            log_callback=lambda m: None
        ))

        self.assertFalse(res, "UNKNOWN sau DOM wait phải trả về False ngay lập tức")
        bot._perform_form_login.assert_not_called()
        self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.UNKNOWN)

    # --------------------------------------------------------------------------
    # TASK 2: P0-2 Missing c_user Fail-Closed
    # --------------------------------------------------------------------------
    def test_p0_2_missing_c_user_fails_closed_no_save_session(self):
        bot = TyraFacebookBot()
        fb_page = MagicMock()
        fb_page.url = "https://www.facebook.com/"

        # Context has cookies but NO c_user
        active_ctx = MagicMock()
        active_ctx.cookies = AsyncMock(return_value=[
            {"name": "xs", "value": "some_xs_val", "domain": ".facebook.com"}
        ])

        # UI indicates LOGGED_IN
        bot.get_login_status = AsyncMock(return_value=FacebookLoginStatus.LOGGED_IN)

        with patch("session_manager.save_session") as mock_save:
            res = asyncio.run(bot.ensure_facebook_logged_in(
                fb_page,
                group_url=fb_page.url,
                account_id="nick1",
                ctx=active_ctx,
                log_callback=lambda m: None
            ))

            self.assertFalse(res, "Missing c_user must fail closed and return False")
            mock_save.assert_not_called()
            self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.UNKNOWN)

    # --------------------------------------------------------------------------
    # TASK 3: Two-Phase Enrollment (TOFU Prevention)
    # --------------------------------------------------------------------------
    def test_first_time_enrollment_phase1_returns_202_and_no_ready(self):
        import server
        from server import CookiePayload, import_facebook_cookie

        mock_pw = MagicMock()
        mock_p_instance = MagicMock()
        mock_pw.return_value.start = AsyncMock(return_value=mock_p_instance)

        mock_ctx = MagicMock()
        mock_ctx.add_cookies = AsyncMock()
        # c_user in actual session
        mock_ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "100088877766655", "domain": ".facebook.com"},
            {"name": "xs", "value": "test_xs", "domain": ".facebook.com"}
        ])
        mock_page = MagicMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_ctx.new_page = AsyncMock(return_value=mock_page)
        mock_ctx.close = AsyncMock()
        mock_p_instance.stop = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)

        with patch("server.async_playwright", mock_pw), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock) as mock_st, \
             patch("multi_account_manager.clean_singleton_lock_for_dir", return_value=(True, None, "ok")):
            mock_st.return_value = FacebookLoginStatus.LOGGED_IN

            payload = CookiePayload(account_id="nick3_new", cookie_str="c_user=100088877766655; xs=test_xs")
            resp = asyncio.run(import_facebook_cookie(payload))

            # Phase 1: Returns HTTP 202
            self.assertEqual(resp.status_code, 202)
            content = json.loads(resp.body.decode("utf-8"))
            self.assertEqual(content["status"], "pending_enrollment")
            self.assertTrue(content["requires_confirmation"])
            self.assertIn("***", content["masked_uid"])

            # Verify config: status is pending_enrollment, c_user is NOT saved
            accs = mam.load_accounts_config()
            nick3 = next(a for a in accs if a["id"] == "nick3_new")
            self.assertEqual(nick3["status"], "pending_enrollment")
            self.assertEqual(nick3["c_user"], "", "Phase 1 must not persist UID")
            self.assertFalse(nick3["is_logged_in"])

    def test_first_time_enrollment_phase2_mismatch_rejected(self):
        from server import ConfirmEnrollmentPayload, confirm_enrollment_endpoint

        mock_pw = MagicMock()
        mock_p_instance = MagicMock()
        mock_pw.return_value.start = AsyncMock(return_value=mock_p_instance)

        mock_ctx = MagicMock()
        mock_ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "100088877766655", "domain": ".facebook.com"},
            {"name": "xs", "value": "test_xs", "domain": ".facebook.com"}
        ])
        mock_page = MagicMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_ctx.new_page = AsyncMock(return_value=mock_page)
        mock_ctx.close = AsyncMock()
        mock_p_instance.stop = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)

        with patch("server.async_playwright", mock_pw), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock) as mock_st, \
             patch("multi_account_manager.clean_singleton_lock_for_dir", return_value=(True, None, "ok")):
            mock_st.return_value = FacebookLoginStatus.LOGGED_IN

            # Operator confirms WRONG UID
            payload = ConfirmEnrollmentPayload(account_id="nick3_new", confirmed_uid="999999999999999")
            resp = asyncio.run(confirm_enrollment_endpoint(payload))

            self.assertEqual(resp.status_code, 400)
            content = json.loads(resp.body.decode("utf-8"))
            self.assertIn("KHÔNG khớp", content["message"])

            # Config must NOT have updated
            accs = mam.load_accounts_config()
            nick3 = next(a for a in accs if a["id"] == "nick3_new")
            self.assertNotEqual(nick3["status"], "ready")
            self.assertEqual(nick3["c_user"], "")

    def test_first_time_enrollment_phase2_match_success(self):
        from server import ConfirmEnrollmentPayload, confirm_enrollment_endpoint

        mock_pw = MagicMock()
        mock_p_instance = MagicMock()
        mock_pw.return_value.start = AsyncMock(return_value=mock_p_instance)

        mock_ctx = MagicMock()
        mock_ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "100088877766655", "domain": ".facebook.com"},
            {"name": "xs", "value": "test_xs", "domain": ".facebook.com"}
        ])
        mock_page = MagicMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_ctx.new_page = AsyncMock(return_value=mock_page)
        mock_ctx.close = AsyncMock()
        mock_p_instance.stop = AsyncMock()
        mock_p_instance.chromium.launch_persistent_context = AsyncMock(return_value=mock_ctx)

        with patch("server.async_playwright", mock_pw), \
             patch("bot_engine.TyraFacebookBot.get_login_status", new_callable=AsyncMock) as mock_st, \
             patch("session_manager.save_session") as mock_save, \
             patch("multi_account_manager.clean_singleton_lock_for_dir", return_value=(True, None, "ok")):
            mock_st.return_value = FacebookLoginStatus.LOGGED_IN

            # Operator confirms EXACT matching UID
            payload = ConfirmEnrollmentPayload(account_id="nick3_new", confirmed_uid="100088877766655")
            resp = asyncio.run(confirm_enrollment_endpoint(payload))

            self.assertEqual(resp["status"], "ok")
            mock_save.assert_called_once()

            # Config updated to ready with UID
            accs = mam.load_accounts_config()
            nick3 = next(a for a in accs if a["id"] == "nick3_new")
            self.assertEqual(nick3["status"], "ready")
            self.assertEqual(nick3["c_user"], "100088877766655")
            self.assertTrue(nick3["is_logged_in"])

    # --------------------------------------------------------------------------
    # TASK 5: Account Isolation / Fallback Nick Disabled
    # --------------------------------------------------------------------------
    def test_backup_nick_fallback_completely_disabled(self):
        bot = TyraFacebookBot()
        bot.context = MagicMock()

        mock_nick1_ctx = MagicMock()
        mock_nick2_ctx = MagicMock()
        mock_nick2_ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": "100098765432109"}])
        bot.current_slot_nick_contexts = {"nick1": mock_nick1_ctx, "nick2": mock_nick2_ctx}

        bot.ensure_facebook_logged_in = AsyncMock(return_value=False)
        bot._show_page_hud = AsyncMock()
        bot.dismiss_scraping_warning = AsyncMock()

        success, post_url = asyncio.run(bot._post_single_group(
            tyra_page=None,
            btn=None,
            group_name="Nhóm Quận 1",
            current_active_template="Mẫu test",
            current_active_district="Quận 1",
            valid_images=[],
            clean_fallback="Nội dung test",
            actual_posted_count=0,
            total_target=5,
            log=lambda m: None,
            target_group_url="https://facebook.com/groups/12345",
            account_id="nick1"
        ))

        self.assertFalse(success)
        self.assertEqual(post_url, "")
        # Đảm bảo KHÔNG mượn nick2
        calls = bot.ensure_facebook_logged_in.call_args_list
        self.assertTrue(all(call.kwargs.get("account_id") != "nick2" for call in calls),
                        "Tuyệt đối không được gọi login cho nick2 khi nick1 thất bại")

    # --------------------------------------------------------------------------
    # TASK 6: Normal Campaign Preflight Probe
    # --------------------------------------------------------------------------
    def test_campaign_preflight_aborts_when_account_needs_check(self):
        # Đánh dấu nick1 thành needs_check
        def _upd(accs):
            for a in accs:
                if a["id"] == "nick1":
                    a["status"] = "needs_check"
            return accs
        mam.modify_accounts_config(_upd)

        bot = TyraFacebookBot()
        bot.context = MagicMock()
        bot.get_or_open_tyra_page = AsyncMock()

        asyncio.run(bot.post_to_facebook_groups(
            target_districts=["Quận 1"],
            account_id="nick1"
        ))

        # Phải abort ngay lập tức, không mở Tyra page hay nhóm nào
        bot.get_or_open_tyra_page.assert_not_called()

    def test_campaign_preflight_aborts_when_identity_mismatched(self):
        bot = TyraFacebookBot()
        mock_ctx = MagicMock()
        # Context has different UID than nick1 (100012345678901)
        mock_ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "999999999999999", "domain": ".facebook.com"}
        ])
        bot.context = mock_ctx
        bot.get_or_open_tyra_page = AsyncMock()

        asyncio.run(bot.post_to_facebook_groups(
            target_districts=["Quận 1"],
            account_id="nick1"
        ))

        bot.get_or_open_tyra_page.assert_not_called()
        self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.ACCOUNT_MISMATCH)

    def test_campaign_preflight_aborts_when_ui_status_unknown(self):
        bot = TyraFacebookBot()
        mock_ctx = MagicMock()
        mock_ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "100012345678901", "domain": ".facebook.com"}
        ])
        mock_probe_page = MagicMock()
        mock_probe_page.goto = AsyncMock()
        mock_probe_page.wait_for_timeout = AsyncMock()
        mock_probe_page.close = AsyncMock()
        mock_ctx.new_page = AsyncMock(return_value=mock_probe_page)

        bot.context = mock_ctx
        bot.dismiss_scraping_warning = AsyncMock()
        bot.get_login_status = AsyncMock(return_value=FacebookLoginStatus.UNKNOWN)
        bot.get_or_open_tyra_page = AsyncMock()

        asyncio.run(bot.post_to_facebook_groups(
            target_districts=["Quận 1"],
            account_id="nick1"
        ))

        bot.get_or_open_tyra_page.assert_not_called()
        self.assertEqual(bot.account_login_statuses.get("nick1"), FacebookLoginStatus.UNKNOWN)

    # --------------------------------------------------------------------------
    # TASK 4: CLI Transaction Integrity
    # --------------------------------------------------------------------------
    def test_cli_scripts_use_transaction_and_enforce_identity(self):
        import setup_account
        import launch_chrome_login

        # 1. setup_account.update_account_status with mismatch sets needs_check
        setup_account.update_account_status("nick1", "999999999999999")
        accs = mam.load_accounts_config()
        nick1 = next(a for a in accs if a["id"] == "nick1")
        self.assertEqual(nick1["status"], "needs_check")

        # 2. launch_chrome_login.update_account_status_in_config with matching updates ready
        launch_chrome_login.update_account_status_in_config("nick2", "ready", "Đã đăng nhập", "100098765432109")
        accs = mam.load_accounts_config()
        nick2 = next(a for a in accs if a["id"] == "nick2")
        self.assertEqual(nick2["status"], "ready")
        self.assertTrue(nick2["is_logged_in"])


if __name__ == "__main__":
    unittest.main()
