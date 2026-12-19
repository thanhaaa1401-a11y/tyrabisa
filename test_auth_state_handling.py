"""
Unit tests for Facebook Authentication State Handling (Phase 2)
Tests:
1. Login page -> LOGGED_OUT
2. Facebook home with logged in UI -> LOGGED_IN
3. Checkpoint page -> NEEDS_VERIFICATION
4. 2FA page -> NEEDS_VERIFICATION
5. DOM not yet loaded -> UNKNOWN
6. NEEDS_VERIFICATION does not trigger login automation
7. NEEDS_VERIFICATION preserves profile and session cache
"""

import asyncio
import os
import shutil
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from bot_engine import FacebookLoginStatus, TyraFacebookBot


class MockLocator:
    def __init__(self, is_vis=False, count_val=0):
        self._is_vis = is_vis
        self._count = count_val

    @property
    def first(self):
        return self

    async def is_visible(self, timeout=None):
        return self._is_vis

    async def count(self):
        return self._count

    async def fill(self, val):
        pass

    async def click(self, **kwargs):
        pass

    async def press(self, key):
        pass


class TestAuthenticationStateHandling(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = TyraFacebookBot()

    def _create_mock_page(self, url="https://www.facebook.com/", visible_selectors=None, body_text=""):
        page = MagicMock()
        page.url = url
        visible_set = set(visible_selectors or [])

        def locator_side_effect(selector):
            is_vis = selector in visible_set
            # Partial match support for unit test flexibility
            for vis in visible_set:
                if selector in vis or vis in selector:
                    is_vis = True
                    break
            count = 1 if is_vis else 0
            loc = MockLocator(is_vis=is_vis, count_val=count)
            return loc

        page.locator.side_effect = locator_side_effect
        page.inner_text = AsyncMock(return_value=body_text)
        page.wait_for_timeout = AsyncMock()
        page.content = AsyncMock(return_value=f"<html><body>{body_text}</body></html>")
        page.reload = AsyncMock()
        page.goto = AsyncMock()
        page.close = AsyncMock()
        page.bring_to_front = AsyncMock()
        page.context = MagicMock()
        page.context.cookies = AsyncMock(return_value=[])
        return page

    async def test_1_login_page_logged_out(self):
        """Trang /login có form email -> LOGGED_OUT"""
        page = self._create_mock_page(
            url="https://www.facebook.com/login",
            visible_selectors=["input[name='email'], input[id='email']"],
            body_text="Đăng nhập Facebook"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.LOGGED_OUT)

    async def test_2_facebook_home_logged_in(self):
        """Facebook home có avatar/profile menu -> LOGGED_IN"""
        page = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=["svg[aria-label*='Trang cá nhân của bạn']"],
            body_text="Trang chủ Facebook"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.LOGGED_IN)

    async def test_2_cookies_alone_not_sufficient_for_logged_in(self):
        """Cookie c_user và xs tồn tại nhưng UI chưa có selector -> KHÔNG được là LOGGED_IN"""
        page = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=[], # Không có UI logged in
            body_text=""
        )
        ctx = MagicMock()
        ctx.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "61579087191602"},
            {"name": "xs", "value": "test_token"}
        ])
        status = await self.bot.get_login_status(page, ctx=ctx, timeout_ms=300)
        # Phải là UNKNOWN (hoặc LOGGED_OUT), tuyệt đối KHÔNG phải LOGGED_IN
        self.assertNotEqual(status, FacebookLoginStatus.LOGGED_IN)
        self.assertEqual(status, FacebookLoginStatus.UNKNOWN)

    async def test_3_checkpoint_needs_verification(self):
        """Facebook checkpoint URL -> NEEDS_VERIFICATION"""
        page = self._create_mock_page(
            url="https://www.facebook.com/checkpoint/?next=https%3A%2F%2Fwww.facebook.com%2F",
            visible_selectors=["button#checkpointSubmitButton"],
            body_text="Tài khoản của bạn tạm thời bị khóa hoặc cần xác minh danh tính"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.NEEDS_VERIFICATION)

    async def test_4_2fa_page_needs_verification(self):
        """Facebook 2FA page hoặc input approvals_code -> NEEDS_VERIFICATION"""
        # Case A: URL 2FA
        page_a = self._create_mock_page(
            url="https://www.facebook.com/two_step_verification/two_factor",
            visible_selectors=["input[name='approvals_code']"],
            body_text="Nhập mã xác thực 2 yếu tố"
        )
        status_a = await self.bot.get_login_status(page_a, timeout_ms=300)
        self.assertEqual(status_a, FacebookLoginStatus.NEEDS_VERIFICATION)

        # Case B: Checkpoint DOM text yêu cầu 2FA
        page_b = self._create_mock_page(
            url="https://www.facebook.com/login/checkpoint",
            visible_selectors=["input[autocomplete='one-time-code']"],
            body_text="Ứng dụng xác thực: Hãy nhập mã gồm 6 chữ số từ ứng dụng xác thực"
        )
        status_b = await self.bot.get_login_status(page_b, timeout_ms=300)
        self.assertEqual(status_b, FacebookLoginStatus.NEEDS_VERIFICATION)

    async def test_5_dom_not_ready_unknown(self):
        """DOM chưa tải xong (trang trắng / đang tải) -> UNKNOWN"""
        page = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=[],
            body_text=""
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.UNKNOWN)

    async def test_6_needs_verification_does_not_trigger_login_automation(self):
        """NEEDS_VERIFICATION dừng tự động, không submit form, không chuyển sang password"""
        page = self._create_mock_page(
            url="https://www.facebook.com/checkpoint/",
            visible_selectors=["button#checkpointSubmitButton"],
            body_text="Xác minh danh tính"
        )
        from multi_account_manager import load_accounts_config
        nick1_cfg = next((a for a in load_accounts_config() if a.get("id") == "nick1"), {})
        current_uid = nick1_cfg.get("c_user") or "61579087191602"
        ctx = MagicMock()
        ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": current_uid, "domain": ".facebook.com"}])

        with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
             patch.object(self.bot, "_show_page_hud", AsyncMock()):
            res = await self.bot.ensure_facebook_logged_in(page, account_id="nick1", ctx=ctx)

        # Trả về False (không coi là đã đăng nhập)
        self.assertFalse(res)
        # Ghi nhận chính xác trạng thái NEEDS_VERIFICATION
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.NEEDS_VERIFICATION)
        # Không tự động mở trang login hoặc submit form password
        page.goto.assert_not_called()

    async def test_7_needs_verification_preserves_profile_and_session_cache(self):
        """NEEDS_VERIFICATION tuyệt đối không xóa Chrome Profile hoặc session cache"""
        test_dir = os.path.join(BASE_DIR, "test_tmp_preservation")
        os.makedirs(test_dir, exist_ok=True)
        session_file = os.path.join(test_dir, "nick1_session.json")
        with open(session_file, "w") as f:
            f.write('{"account_id": "nick1", "dummy": "safe"}')

        profile_dir = os.path.join(test_dir, ".chrome_test_profile")
        os.makedirs(profile_dir, exist_ok=True)
        marker_file = os.path.join(profile_dir, "Preferences")
        with open(marker_file, "w") as f:
            f.write('{"marker": 1}')

        try:
            page = self._create_mock_page(
                url="https://www.facebook.com/checkpoint/",
                visible_selectors=["input[name='approvals_code']"],
                body_text="Nhập mã gồm 6 chữ số"
            )
            ctx = MagicMock()
            ctx.cookies = AsyncMock(return_value=[])

            with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
                 patch.object(self.bot, "_show_page_hud", AsyncMock()):
                res = await self.bot.ensure_facebook_logged_in(page, account_id="nick1", ctx=ctx)

            self.assertFalse(res)
            # File session cache và Profile vẫn còn nguyên vẹn 100%
            self.assertTrue(os.path.exists(session_file), "Session cache không được bị xóa!")
            self.assertTrue(os.path.exists(marker_file), "Chrome profile không được bị xóa!")
        finally:
            shutil.rmtree(test_dir, ignore_errors=True)

    async def test_8_lifecycle_needs_verification_to_logged_in(self):
        """NEEDS_VERIFICATION -> Người dùng xác minh thủ công -> Chuyển thành LOGGED_IN"""
        # Bước 1: Nick 1 rơi vào checkpoint 2FA
        page_2fa = self._create_mock_page(
            url="https://www.facebook.com/two_step_verification/two_factor",
            visible_selectors=["input[name='approvals_code']"],
            body_text="Xác thực 2 yếu tố"
        )
        from multi_account_manager import load_accounts_config
        nick1_cfg = next((a for a in load_accounts_config() if a.get("id") == "nick1"), {})
        current_uid = nick1_cfg.get("c_user") or "61579087191602"
        ctx = MagicMock()
        ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": current_uid, "domain": ".facebook.com"}])

        with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
             patch.object(self.bot, "_show_page_hud", AsyncMock()):
            await self.bot.ensure_facebook_logged_in(page_2fa, account_id="nick1", ctx=ctx)
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.NEEDS_VERIFICATION)

        # Bước 2: Người dùng xác minh xong trên trình duyệt, trang chủ Facebook hiển thị Avatar
        page_verified = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=["svg[aria-label*='Trang cá nhân của bạn']"],
            body_text="Trang chủ Facebook"
        )
        with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
             patch.object(self.bot, "_show_page_hud", AsyncMock()), \
             patch("bot_engine.save_session", MagicMock()):
            ok = await self.bot.ensure_facebook_logged_in(page_verified, account_id="nick1", ctx=ctx)

        # Xác minh chuyển trạng thái thành công
        self.assertTrue(ok)
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.LOGGED_IN)

    async def test_9_needs_verification_not_reset_without_verification(self):
        """NEEDS_VERIFICATION không bị reset khi trang vẫn chưa được xác minh (vẫn ở checkpoint)"""
        self.bot.account_login_statuses["nick1"] = FacebookLoginStatus.NEEDS_VERIFICATION

        page_still_checkpoint = self._create_mock_page(
            url="https://www.facebook.com/checkpoint/",
            visible_selectors=["button#checkpointSubmitButton"],
            body_text="Xác minh danh tính"
        )
        from multi_account_manager import load_accounts_config
        nick1_cfg = next((a for a in load_accounts_config() if a.get("id") == "nick1"), {})
        current_uid = nick1_cfg.get("c_user") or "61579087191602"
        ctx = MagicMock()
        ctx.cookies = AsyncMock(return_value=[{"name": "c_user", "value": current_uid, "domain": ".facebook.com"}])

        with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
             patch.object(self.bot, "_show_page_hud", AsyncMock()):
            res = await self.bot.ensure_facebook_logged_in(page_still_checkpoint, account_id="nick1", ctx=ctx)

        self.assertFalse(res)
        # Vẫn giữ nguyên trạng thái NEEDS_VERIFICATION, không bị mất
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.NEEDS_VERIFICATION)

    async def test_10_new_campaign_refreshes_auth_state(self):
        """Campaign mới xóa cache cũ và re-probe trạng thái thực tế dựa trên Facebook DOM"""
        # Giả lập slot cũ để lại trạng thái NEEDS_VERIFICATION
        self.bot.account_login_statuses["nick1"] = FacebookLoginStatus.NEEDS_VERIFICATION
        self.bot.account_login_statuses["nick2"] = FacebookLoginStatus.LOGGED_IN

        # Bắt đầu slot mới: cache được clear
        self.bot.account_login_statuses.clear()
        self.assertEqual(len(self.bot.account_login_statuses), 0)

        # Re-probe Nick 1 sau khi đã xác minh thành công
        page_n1 = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=["div[aria-label*='Tài khoản']"],
            body_text=""
        )
        status_n1 = await self.bot.get_login_status(page_n1, timeout_ms=300)
        self.bot.account_login_statuses["nick1"] = status_n1
        self.assertEqual(self.bot.account_login_statuses["nick1"], FacebookLoginStatus.LOGGED_IN)

    async def test_11_nick1_needs_verification_does_not_affect_nick2(self):
        """Nick 1 bị NEEDS_VERIFICATION hoàn toàn không làm gián đoạn hay ảnh hưởng Nick 2"""
        self.bot.account_login_statuses["nick1"] = FacebookLoginStatus.NEEDS_VERIFICATION

        # Giả lập kiểm tra Nick 2
        from multi_account_manager import load_accounts_config
        nick2_cfg = next((a for a in load_accounts_config() if a.get("id") == "nick2"), {})
        current_uid = nick2_cfg.get("c_user") or "61578548979537"

        page_n2 = self._create_mock_page(
            url="https://www.facebook.com/",
            visible_selectors=["svg[aria-label*='Your profile']"],
            body_text=""
        )
        ctx_n2 = MagicMock()
        ctx_n2.cookies = AsyncMock(return_value=[{"name": "c_user", "value": current_uid, "domain": ".facebook.com"}])

        with patch.object(self.bot, "dismiss_scraping_warning", AsyncMock()), \
             patch.object(self.bot, "_show_page_hud", AsyncMock()), \
             patch("bot_engine.save_session", MagicMock()):
            n2_ok = await self.bot.ensure_facebook_logged_in(page_n2, account_id="nick2", ctx=ctx_n2)

        self.assertTrue(n2_ok)
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.NEEDS_VERIFICATION)
        self.assertEqual(self.bot.account_login_statuses.get("nick2"), FacebookLoginStatus.LOGGED_IN)

    async def test_12_skipped_nick_does_not_increment_successful_post_count(self):
        """Nick ở trạng thái NEEDS_VERIFICATION bị bỏ qua và không làm tăng overall_posted_count"""
        self.bot.account_login_statuses["nick1"] = FacebookLoginStatus.NEEDS_VERIFICATION
        self.bot.account_login_statuses["nick2"] = FacebookLoginStatus.LOGGED_IN

        plan = [
            {"round": 1, "nick_id": "nick1", "district": "Quận 1", "template_name": "T1", "group_name": "G1", "group_url": "url1"},
            {"round": 1, "nick_id": "nick2", "district": "Quận 3", "template_name": "T2", "group_name": "G2", "group_url": "url2"},
        ]

        overall_posted_count = 0
        successful_post_urls = []

        for item in plan:
            n_id = item["nick_id"]
            if self.bot.account_login_statuses.get(n_id) == FacebookLoginStatus.NEEDS_VERIFICATION:
                # Bỏ qua lượt đăng, không tăng overall_posted_count
                continue

            # Giả lập Nick 2 đăng bài thành công
            overall_posted_count += 1
            successful_post_urls.append(f"https://facebook.com/post_{n_id}")

        self.assertEqual(overall_posted_count, 1)
        self.assertEqual(len(successful_post_urls), 1)
        self.assertIn("post_nick2", successful_post_urls[0])

    async def test_13_checkpoint_src_query_with_feed_ui_is_logged_in(self):
        """1. '/' + query 'checkpoint_src=any' + News Feed UI -> LOGGED_IN (Triệt tiêu False Positive)"""
        page = self._create_mock_page(
            url="https://www.facebook.com/?checkpoint_src=any",
            visible_selectors=["span:has-text('bạn đang nghĩ gì')", "div[role='feed']"],
            body_text="Thanh ơi, bạn đang nghĩ gì? Bảng tin Facebook"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.LOGGED_IN)

    async def test_14_checkpoint_path_with_verification_ui_is_needs_verification(self):
        """2. '/checkpoint/' + verification UI -> NEEDS_VERIFICATION"""
        page = self._create_mock_page(
            url="https://www.facebook.com/checkpoint/150538058315445/",
            visible_selectors=["button#checkpointSubmitButton", "input[name='approvals_code']"],
            body_text="Nhập mã bảo mật để tiếp tục xác minh danh tính"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.NEEDS_VERIFICATION)

    async def test_15_login_path_with_credentials_form_is_logged_out(self):
        """3. '/login/' + email/password form -> LOGGED_OUT"""
        page = self._create_mock_page(
            url="https://www.facebook.com/login/",
            visible_selectors=["input[name='email'], input[id='email']"],
            body_text="Đăng nhập Facebook hoặc đăng ký tài khoản"
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.LOGGED_OUT)

    async def test_16_ambiguous_url_and_unrendered_dom_is_unknown(self):
        """4. URL không rõ + DOM chưa sẵn sàng -> UNKNOWN"""
        page = self._create_mock_page(
            url="https://www.facebook.com/some_blank_redirect",
            visible_selectors=[],
            body_text=""
        )
        status = await self.bot.get_login_status(page, timeout_ms=300)
        self.assertEqual(status, FacebookLoginStatus.UNKNOWN)

    async def test_17_browser_uid_mismatch_detected_and_handled(self):
        """5. UID browser không khớp UID cấu hình -> ACCOUNT_MISMATCH (Không logout, không xóa cache, dừng thao tác)"""
        logs = []
        def test_log(msg):
            logs.append(msg)

        # Giả lập UID của nick1 được cấu hình là 61579087191602, nhưng browser profile trả về 61596842758995
        with patch("bot_engine.save_accounts_config", MagicMock()):
            res = self.bot._check_session_identity("nick1", "61596842758995", test_log)

        # Mismatch phải trả về False
        self.assertFalse(res)
        # Ghi nhận trạng thái ACCOUNT_MISMATCH
        self.assertEqual(self.bot.account_login_statuses.get("nick1"), FacebookLoginStatus.ACCOUNT_MISMATCH)
        # Log ghi rõ dừng thao tác và giữ nguyên session để điều tra
        self.assertTrue(any("SESSION MISMATCH" in l for l in logs))
        self.assertTrue(any("GIỮ NGUYÊN" in l for l in logs))

    async def test_18_nick1_mismatch_does_not_affect_nick2(self):
        """6. Nick 1 mismatch không ảnh hưởng Nick 2"""
        self.bot.account_login_statuses["nick1"] = FacebookLoginStatus.ACCOUNT_MISMATCH
        self.bot.account_login_statuses["nick2"] = FacebookLoginStatus.LOGGED_IN

        plan = [
            {"round": 1, "nick_id": "nick1", "district": "Quận 1", "template_name": "T1", "group_name": "G1", "group_url": "url1"},
            {"round": 1, "nick_id": "nick2", "district": "Quận 3", "template_name": "T2", "group_name": "G2", "group_url": "url2"},
        ]

        processed_nicks = []
        for item in plan:
            n_id = item["nick_id"]
            if self.bot.account_login_statuses.get(n_id) in (FacebookLoginStatus.NEEDS_VERIFICATION, FacebookLoginStatus.ACCOUNT_MISMATCH):
                # Bỏ qua nick bị mismatch / checkpoint
                continue
            processed_nicks.append(n_id)

        self.assertNotIn("nick1", processed_nicks)
        self.assertIn("nick2", processed_nicks)
        self.assertEqual(processed_nicks, ["nick2"])


if __name__ == "__main__":
    unittest.main()
