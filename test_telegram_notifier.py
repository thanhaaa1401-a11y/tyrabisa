"""
Unit tests for telegram_notifier.py and Telegram endpoints in server.py.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import telegram_notifier
from server import PASSWORD_MASK, app


class TestTelegramNotifier(unittest.TestCase):
    def setUp(self):
        telegram_notifier._LAST_ALERT_BY_ACCOUNT.clear()

    def test_noop_when_unconfigured(self):
        with patch.object(
            telegram_notifier,
            "get_telegram_settings",
            return_value={"enabled": True, "bot_token": "", "chat_id": ""},
        ), patch("telegram_notifier.requests.post") as mock_post:
            sent = telegram_notifier.notify_account_logged_out(
                "nick1", "Phiên hết hạn", blocking=True
            )
            self.assertFalse(sent)
            mock_post.assert_not_called()

    def test_cooldown_and_reset_on_relogin(self):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"ok": True}

        with patch.object(
            telegram_notifier,
            "get_telegram_settings",
            return_value={"enabled": True, "bot_token": "123:ABC", "chat_id": "999"},
        ), patch("telegram_notifier.requests.post", return_value=mock_resp) as mock_post:
            first = telegram_notifier.notify_account_logged_out(
                "nick1",
                "Phiên đã đăng xuất",
                group_name="Phòng trọ <Q1 & Q3>",
                district="Quận 1",
                cooldown_seconds=1800,
                blocking=True,
            )
            self.assertTrue(first)
            self.assertEqual(mock_post.call_count, 1)
            body = mock_post.call_args.kwargs["json"]
            self.assertEqual(body["chat_id"], "999")
            self.assertIn("NICK1", body["text"])
            self.assertIn("Phòng trọ &lt;Q1 &amp; Q3&gt;", body["text"])

            # Lần 2 trong thời gian cooldown -> bỏ qua để tránh spam
            second = telegram_notifier.notify_account_logged_out(
                "nick1", "Phiên đã đăng xuất", cooldown_seconds=1800, blocking=True
            )
            self.assertFalse(second)
            self.assertEqual(mock_post.call_count, 1)

            # Nick khác vẫn được gửi bình thường
            other = telegram_notifier.notify_account_logged_out(
                "nick2", "Checkpoint 2FA", cooldown_seconds=1800, blocking=True
            )
            self.assertTrue(other)
            self.assertEqual(mock_post.call_count, 2)

            # Sau khi nick1 đăng nhập lại thành công -> xoá cooldown, lần out tiếp sẽ gửi lại
            telegram_notifier.mark_account_logged_in("nick1")
            re_alert = telegram_notifier.notify_account_logged_out(
                "nick1", "Bị out lại", cooldown_seconds=1800, blocking=True
            )
            self.assertTrue(re_alert)
            self.assertEqual(mock_post.call_count, 3)

    def test_config_masks_telegram_token_and_preserves_on_save(self):
        client = TestClient(app, client=("127.0.0.1", 50000))
        store = {
            "tyra_email": "a@b.com",
            "tyra_password": "secret",
            "telegram_bot_token": "999:REAL_SECRET_TOKEN",
            "telegram_chat_id": "555111",
            "telegram_enabled": True,
        }

        def _fake_save(cfg):
            store.clear()
            store.update(cfg)

        with patch("server.load_app_config", side_effect=lambda: dict(store)), patch(
            "server.save_app_config", side_effect=_fake_save
        ):
            r_get = client.get("/api/config")
            self.assertEqual(r_get.status_code, 200)
            data = r_get.json()
            self.assertEqual(data["telegram_bot_token"], PASSWORD_MASK)
            self.assertEqual(data["telegram_chat_id"], "555111")
            self.assertTrue(data["telegram_enabled"])

            # Lưu lại với token đang là PASSWORD_MASK -> phải giữ nguyên token thật
            r_post = client.post(
                "/api/config",
                json={
                    "telegram_bot_token": PASSWORD_MASK,
                    "telegram_chat_id": "777222",
                    "telegram_enabled": False,
                },
            )
            self.assertEqual(r_post.status_code, 200)
            self.assertEqual(store["telegram_bot_token"], "999:REAL_SECRET_TOKEN")
            self.assertEqual(store["telegram_chat_id"], "777222")
            self.assertFalse(store["telegram_enabled"])

    def test_telegram_test_endpoint_uses_saved_token_when_masked(self):
        client = TestClient(app, client=("127.0.0.1", 50000))
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"ok": True}

        with patch.object(
            telegram_notifier,
            "get_telegram_settings",
            return_value={"enabled": True, "bot_token": "111:SAVED_TOKEN", "chat_id": "222"},
        ), patch("telegram_notifier.requests.post", return_value=mock_resp) as mock_post:
            r = client.post(
                "/api/telegram/test",
                json={"bot_token": PASSWORD_MASK, "chat_id": "333"},
            )
            self.assertEqual(r.status_code, 200)
            called_url = mock_post.call_args.args[0]
            self.assertIn("111:SAVED_TOKEN", called_url)
            self.assertEqual(mock_post.call_args.kwargs["json"]["chat_id"], "333")


if __name__ == "__main__":
    unittest.main()
