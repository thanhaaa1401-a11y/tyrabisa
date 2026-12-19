import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import bot_engine
import multi_account_manager


def _make_mock_page(body_text="Phòng trọ Quận 10", button_texts=None):
    page = MagicMock()
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.inner_text = AsyncMock(return_value=body_text)

    class _Loc:
        def __init__(self, count_val=0, text_val="", visible=True):
            self._count = count_val
            self._text = text_val
            self._visible = visible
            self.first = self

        async def count(self):
            return self._count

        async def all(self):
            return [self] if self._count > 0 else []

        async def inner_text(self):
            return self._text

        async def get_attribute(self, _name):
            return self._text

        async def is_visible(self):
            return self._visible

    def locator(sel):
        if "Đã tham gia" in sel or "Joined" in sel or "Đã yêu cầu" in sel or "Pending" in sel or "Hủy yêu cầu" in sel or "Viết gì đó" in sel or "Tạo bài viết" in sel:
            return _Loc(0)
        if sel == "div[role='button']" and button_texts:
            return _Loc(1, button_texts[0], True)
        if sel == "div[role='dialog']":
            return _Loc(0)
        return _Loc(0)

    page.locator = locator
    return page


def test_check_and_join_group_uses_human_click_and_detects_spam():
    bot = bot_engine.TyraFacebookBot()
    bot.human_agent.human_pause = AsyncMock()
    bot.human_agent.human_click_locator = AsyncMock(return_value=True)

    spam_page = _make_mock_page(body_text="Bạn tạm thời bị hạn chế sử dụng tính năng này")
    res_spam = asyncio.run(bot._check_and_join_group(spam_page, account_id="nick3"))
    assert res_spam == "Cảnh báo spam"
    assert bot.human_agent.human_click_locator.await_count == 0

    clean_page = _make_mock_page(body_text="Nhóm Phòng Trọ Quận 10", button_texts=["Tham gia nhóm"])
    res_join = asyncio.run(bot._check_and_join_group(clean_page, account_id="nick3"))
    assert res_join == "Đã gửi yêu cầu tham gia"
    assert bot.human_agent.human_click_locator.await_count == 1


def test_auto_join_uses_warmup_scroll_skip_already_and_human_cooldown():
    bot = bot_engine.TyraFacebookBot()
    fake_page = _make_mock_page(body_text="Nhóm Phòng Trọ", button_texts=["Tham gia nhóm"])
    fake_ctx = MagicMock()
    fake_ctx.pages = [fake_page]

    async def fake_connect(log_callback=None, headless=True, account_id="nick1"):
        bot.context = fake_ctx
        return True

    async def fake_disconnect():
        bot.context = None

    bot.connect = AsyncMock(side_effect=fake_connect)
    bot.disconnect = AsyncMock(side_effect=fake_disconnect)
    bot.human_agent.warmup_home_feed = AsyncMock()
    bot.human_agent.human_wheel_scroll = AsyncMock()
    bot.human_agent.human_pause = AsyncMock()
    bot.human_agent.human_click_locator = AsyncMock(return_value=True)

    already = {"groups": [{"url": "https://facebook.com/groups/already1"}]}
    added = []

    with patch.object(bot_engine, "check_account_facebook_status", new=AsyncMock(return_value={"is_logged_in": True})), \
         patch.object(multi_account_manager, "load_account_joined_groups", return_value=already), \
         patch.object(multi_account_manager, "add_account_joined_group", side_effect=lambda acc, url: added.append((acc, url))), \
         patch.object(bot_engine, "compute_human_cooldown", return_value=0), \
         patch("asyncio.sleep", new=AsyncMock()):
        summary = asyncio.run(bot.auto_join_groups_for_sub_accounts(
            target_account_ids=["nick3"],
            group_urls=[
                "https://facebook.com/groups/already1",
                "https://facebook.com/groups/newgroup2",
                "https://facebook.com/groups/newgroup3",
            ],
            delay_min=25,
            delay_max=55,
            max_groups=8,
            headless=True,
        ))

    assert bot.connect.await_count == 1
    assert bot.connect.await_args.kwargs["account_id"] == "nick3"
    assert bot.connect.await_args.kwargs["headless"] is True
    bot.human_agent.warmup_home_feed.assert_awaited_once()
    assert bot.human_agent.human_wheel_scroll.await_count >= 4
    assert bot.human_agent.human_click_locator.await_count == 2
    assert summary["already_member"] == 1
    assert summary["joined"] == 2
    assert added == [
        ("nick3", "https://facebook.com/groups/newgroup2"),
        ("nick3", "https://facebook.com/groups/newgroup3"),
    ]
