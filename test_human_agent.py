"""Tests for Human-Behavior AI Agent, Organic Rewriter, Stealth Hardening, and Server API."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import ai_spin_helper
import anti_detect
import bot_engine
import human_agent
import server


def test_bezier_curve_and_personas():
    pts = human_agent._cubic_bezier_curve((100, 200), (220, 140), (380, 310), (500, 400), steps=12)
    assert len(pts) == 12
    assert pts[-1] == (500.0, 400.0)
    assert any(p != (500.0, 400.0) for p in pts[:-1])

    p1 = human_agent.get_account_persona("nick1")
    p2 = human_agent.get_account_persona("nick2")
    p3 = human_agent.get_account_persona("nick3")
    assert p1["account_id"] == "nick1"
    assert len({p1["wpm"], p2["wpm"], p3["wpm"]}) >= 2


def test_human_cooldown_and_start_jitter():
    cd = human_agent.compute_human_cooldown(25, 45, post_index=1, micro_break_every=4)
    assert 25 <= cd <= 60

    with patch("human_agent.random.random", return_value=0.1), patch("human_agent.random.randint", return_value=30):
        cd_break = human_agent.compute_human_cooldown(25, 45, post_index=4, micro_break_every=4)
        assert cd_break >= 55

    assert human_agent.compute_human_start_jitter(180, remaining_sec=30) == 0
    jitter = human_agent.compute_human_start_jitter(180, remaining_sec=1500)
    assert 8 <= jitter <= 180


def test_organic_human_post_rewriter_preserves_facts_and_avoids_spam():
    raw = (
        "Cống Quỳnh, Quận 1\n"
        "- Ban công thoáng sáng, máy giặt riêng\n"
        "- Full nội thất giường tủ, bếp riêng\n"
        "- Giờ giấc tự do 24/7, không chung chủ\n"
        "LH Zalo: 0767.440.729"
    )
    outputs = {
        ai_spin_helper.generate_organic_human_post(
            raw, template_name="Cống Quỳnh", district="Quận 1", account_id="nick1", variant_index=i
        )
        for i in range(8)
    }
    assert len(outputs) >= 3
    for out in outputs:
        assert "0767.440.729" in out
        assert "SIÊU PHẨM" not in out
        assert len(out) >= 60


def test_anti_detect_js_closes_headless_leaks():
    js = anti_detect.build_anti_detect_js({"platform": "Linux x86_64", "canvas_seed": 42})
    assert "window.chrome" in js
    assert "outerHeight" in js
    assert "PDF Viewer" in js
    assert "42" in js


def test_human_agent_async_interactions():
    async def _run():
        page = MagicMock()
        page.is_closed.return_value = False
        page.viewport_size = {"width": 1366, "height": 768}
        page.mouse = MagicMock()
        page.mouse.move = AsyncMock()
        page.mouse.down = AsyncMock()
        page.mouse.up = AsyncMock()
        page.mouse.wheel = AsyncMock()
        page.keyboard = MagicMock()
        page.keyboard.type = AsyncMock()
        page.keyboard.press = AsyncMock()
        page.keyboard.insert_text = AsyncMock()
        page.locator = MagicMock()
        see_more_loc = MagicMock()
        see_more_loc.count = AsyncMock(return_value=0)
        page.locator.return_value = see_more_loc
        page.wait_for_timeout = AsyncMock()
        page.goto = AsyncMock()
        page.close = AsyncMock()

        locator = MagicMock()
        locator.scroll_into_view_if_needed = AsyncMock()
        locator.bounding_box = AsyncMock(return_value={"x": 400, "y": 300, "width": 120, "height": 40})
        locator.dispatch_event = AsyncMock()
        locator.inner_text = AsyncMock(return_value="Chào mọi người, mình còn phòng trống ở Quận 1\nLiên hệ 0767.440.729")

        agent = human_agent.HumanAgentSession(settings={
            "enabled": True,
            "human_mouse": True,
            "human_typing": True,
            "pre_post_browse": True,
            "post_publish_linger": True,
            "warmup_enabled": True,
            "organic_like_prob": 0.0,
        })

        with patch("human_agent.asyncio.sleep", new=AsyncMock()):
            ok = await agent.human_click_locator(page, locator, account_id="nick1")
            assert ok is True
            assert page.mouse.move.await_count >= 10
            page.mouse.down.assert_awaited_once()
            page.mouse.up.assert_awaited_once()

            await agent.human_wheel_scroll(page, 450, account_id="nick1", allow_read_back=False)
            assert page.mouse.wheel.await_count >= 2

            typed = await agent.human_type_composer(
                page,
                locator,
                "Chào mọi người, phòng đẹp Quận 1\n\nFull đồ, giờ giấc tự do.\nLH: 0767.440.729",
                account_id="nick1",
            )
            assert "0767.440.729" in typed
            assert page.keyboard.type.await_count >= 8

            await agent.browse_group_before_post(page, "Thuê Phòng Quận 1", account_id="nick1")
            await agent.linger_after_post(page, account_id="nick1")
            assert isinstance(agent.should_write_text_first(), bool)

            # Check default HUD does NOT inject into Facebook DOM
            page.evaluate = AsyncMock()
            bot = bot_engine.TyraFacebookBot()
            with patch("bot_engine.load_agent_settings", return_value={"show_inpage_hud": False}):
                await bot._show_page_hud(page, "SHOULD NOT INJECT")
            page.evaluate.assert_not_awaited()

    asyncio.run(_run())


def test_agent_api_settings_and_test_rewrite(tmp_path):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{}", encoding="utf-8")

    with patch.object(human_agent, "CONFIG_FILE", str(cfg_file)):
        client = TestClient(server.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8501")
        res = client.post(
            "/api/agent/settings",
            json={"enabled": True, "llm_provider": "gemini", "llm_api_key": "AIzaSecret123456"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["settings"]["llm_api_key"] == server.PASSWORD_MASK
        assert body["settings"]["has_llm_api_key"] is True

        # Saving PASSWORD_MASK must keep existing secret untouched
        res2 = client.post(
            "/api/agent/settings",
            json={"llm_api_key": server.PASSWORD_MASK, "warmup_enabled": True},
        )
        assert res2.status_code == 200
        stored = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert stored["ai_agent"]["llm_api_key"] == "AIzaSecret123456"

        # Offline test-llm endpoint
        res3 = client.post("/api/agent/test-llm", json={"llm_provider": "offline"})
        assert res3.status_code == 200
        data3 = res3.json()
        assert data3["source"] == "organic_rewriter"
        assert "0767.440.729" in data3["rewritten"]
