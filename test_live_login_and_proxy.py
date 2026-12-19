"""Tests for cloud Live Browser Login (noVNC), proxy masking, and per-account proxy persistence."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import live_browser_session
import multi_account_manager
import server


def test_mask_proxy_url_hides_password_keeps_host():
    assert multi_account_manager.mask_proxy_url("http://user1:SuperSecret@103.1.2.3:8080") == "http://user1:***@103.1.2.3:8080"
    assert multi_account_manager.mask_proxy_url("14.187.141.217:30568:isa01:pass:word") == "http://isa01:***@14.187.141.217:30568"
    assert multi_account_manager.mask_proxy_url("socks5://127.0.0.1:9050") == "socks5://127.0.0.1:9050"
    assert multi_account_manager.mask_proxy_url("") == ""


def test_parse_home_proxy_ip_port_user_pass_format():
    parsed = multi_account_manager.parse_proxy_url("14.187.141.217:30568:isa_user:pw@123:4")
    assert parsed == {
        "server": "http://14.187.141.217:30568",
        "username": "isa_user",
        "password": "pw@123:4",
    }
    dom_parsed = multi_account_manager.parse_proxy_url("proxy07009.jproxy.id.vn:30568:u1:p1")
    assert dom_parsed == {
        "server": "http://proxy07009.jproxy.id.vn:30568",
        "username": "u1",
        "password": "p1",
    }


def test_accounts_api_proxy_mask_and_save(tmp_path):
    cfg_file = tmp_path / "accounts_config.json"
    cfg_file.write_text(
        json.dumps([
            {"id": "nick1", "name": "Nick 1", "profile_dir": ".chrome_user_data", "proxy": ""},
        ]),
        encoding="utf-8",
    )

    def fake_save(accs):
        cfg_file.write_text(json.dumps(accs), encoding="utf-8")
        return True

    def fake_load():
        return json.loads(cfg_file.read_text(encoding="utf-8"))

    with patch.object(multi_account_manager, "ACCOUNTS_CONFIG_FILE", str(cfg_file)), \
         patch.object(multi_account_manager, "load_accounts_config", side_effect=fake_load), \
         patch.object(multi_account_manager, "save_accounts_config", side_effect=fake_save):

        multi_account_manager.update_account_credentials("nick1", proxy="http://myu:myp@14.1.2.3:8888")
        saved = fake_load()
        assert saved[0]["proxy"] == "http://myu:myp@14.1.2.3:8888"

        # Sending masked preview must not overwrite the real proxy password
        multi_account_manager.update_account_credentials("nick1", proxy="http://myu:***@14.1.2.3:8888")
        assert fake_load()[0]["proxy"] == "http://myu:myp@14.1.2.3:8888"

        import session_manager
        client = TestClient(server.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8501")
        with patch.object(session_manager, "get_session_info", return_value={"has_session": False, "age_minutes": 0}), \
             patch.object(multi_account_manager, "check_account_facebook_status_sync", return_value={"is_logged_in": False, "status": "not_logged_in", "status_label": "Chưa đăng nhập"}), \
             patch.object(multi_account_manager, "check_duplicate_accounts", return_value={"has_duplicates": False}):
            res = client.get("/api/accounts")
            assert res.status_code == 200
            acc = res.json()["accounts"][0]
            assert acc["has_proxy"] is True
            assert acc["proxy_preview"] == "http://myu:***@14.1.2.3:8888"
            assert "proxy" not in acc


def test_live_login_save_and_finish_saves_session():
    async def _run():
        mgr = live_browser_session.LiveBrowserSessionManager()
        mgr.active_account_id = "nick3"
        mgr.context = MagicMock()
        mgr.context.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "61578548979537", "domain": ".facebook.com", "path": "/"},
            {"name": "xs", "value": "abc%3A123", "domain": ".facebook.com", "path": "/"},
        ])
        mgr.context.close = AsyncMock()
        mgr.page = MagicMock()
        mgr.page.is_closed.return_value = False
        mgr.page.url = "https://www.facebook.com/"

        with patch.object(live_browser_session, "save_session", autospec=True, return_value=True) as mock_save, \
             patch.object(live_browser_session, "reset_login_guard", autospec=True), \
             patch.object(live_browser_session, "modify_accounts_config", return_value=True), \
             patch.object(live_browser_session, "clean_singleton_lock_for_dir"):
            status = await mgr.get_status()
            assert status["active"] is True
            assert status["logged_in"] is True
            assert status["auto_saved"] is True
            assert status["c_user"] == "61578548979537"
            assert mock_save.call_count == 1

            res = await mgr.save_and_finish()
            assert res["status"] == "ok"
            assert res["c_user"] == "61578548979537"
            assert res["cookie_count"] == 2
            assert mock_save.call_count == 2
            assert mgr.active_account_id == ""

    asyncio.run(_run())


def test_live_login_stop_session_autosaves_when_logged_in():
    async def _run():
        mgr = live_browser_session.LiveBrowserSessionManager()
        mgr.active_account_id = "nick1"
        mgr.context = MagicMock()
        mgr.context.cookies = AsyncMock(return_value=[
            {"name": "c_user", "value": "61579087191602", "domain": ".facebook.com", "path": "/"},
            {"name": "xs", "value": "xyz%3A999", "domain": ".facebook.com", "path": "/"},
        ])
        mgr.context.close = AsyncMock()
        mgr.page = MagicMock()
        mgr.page.is_closed.return_value = False
        mgr.page.url = "https://m.facebook.com/"

        with patch.object(live_browser_session, "save_session", autospec=True, return_value=True) as mock_save, \
             patch.object(live_browser_session, "reset_login_guard", autospec=True), \
             patch.object(live_browser_session, "modify_accounts_config", return_value=True), \
             patch.object(live_browser_session, "clean_singleton_lock_for_dir"):
            res = await mgr.stop_session()
            assert res["status"] == "ok"
            assert res["auto_saved"] is True
            assert res["c_user"] == "61579087191602"
            mock_save.assert_called_once()
            assert mgr.active_account_id == ""

    asyncio.run(_run())


def test_accounts_check_syncs_live_profile_when_probe_dead():
    client = TestClient(server.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8501")
    accs_state = [{"id": "nick1", "name": "Nick 1", "status": "needs_login", "is_logged_in": False}]

    def fake_modify(fn):
        fn(accs_state)
        return True

    probe_mock = MagicMock(side_effect=[
        {"account_id": "nick1", "alive": False, "c_user": "61579087191602", "reason": "expired"},
        {"account_id": "nick1", "alive": True, "c_user": "61579087191602", "reason": "🟢 Đang hoạt động (Đã xác minh Live)"},
    ])

    with patch("multi_account_manager.load_accounts_config", return_value=accs_state), \
         patch("multi_account_manager.modify_accounts_config", side_effect=fake_modify), \
         patch.object(server, "probe_facebook_session", probe_mock), \
         patch("live_browser_session.should_sync_live_profile", return_value=True), \
         patch("live_browser_session.sync_live_profile_session", new=AsyncMock(return_value={"account_id": "nick1", "c_user": "61579087191602"})), \
         patch("session_manager.reset_login_guard"):
        res = client.post("/api/accounts/check", json={"account_id": "nick1"})
        assert res.status_code == 200
        body = res.json()
        assert body["alive_count"] == 1
        assert body["results"][0]["alive"] is True
        assert accs_state[0]["is_logged_in"] is True
        assert accs_state[0]["status"] == "ready"
        assert accs_state[0]["c_user"] == "61579087191602"


def test_live_login_api_routes_roundtrip():
    client = TestClient(server.app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1:8501")
    with patch("live_browser_session.live_session_manager.start_session", new=AsyncMock(return_value={
        "status": "ok",
        "account_id": "nick3",
        "has_proxy": True,
        "proxy_server": "http://14.1.2.3:8888",
        "novnc_url": "/novnc/vnc.html?autoconnect=1&resize=scale&reconnect=1&path=novnc/websockify",
    })), patch("live_browser_session.live_session_manager.get_status", new=AsyncMock(return_value={
        "active": True,
        "account_id": "nick3",
        "logged_in": False,
        "c_user": "",
    })), patch("live_browser_session.live_session_manager.stop_session", new=AsyncMock(return_value={
        "status": "ok",
        "message": "Đã đóng trình duyệt Live.",
    })):
        r1 = client.post("/api/accounts/live-login/start", json={"account_id": "nick3"})
        assert r1.status_code == 200
        assert "/novnc/vnc.html" in r1.json()["novnc_url"]

        r2 = client.get("/api/accounts/live-login/status")
        assert r2.status_code == 200
        assert r2.json()["active"] is True

        r3 = client.post("/api/accounts/live-login/stop")
        assert r3.status_code == 200

        # Mobile mode parameter must forward cleanly without altering desktop posting fingerprint
        with patch("live_browser_session.live_session_manager.start_session", new=AsyncMock(return_value={
            "status": "ok",
            "account_id": "nick1",
            "mobile_mode": True,
            "target_url": "https://m.facebook.com/",
            "novnc_url": "/novnc/vnc_lite.html?scale=true&path=novnc/websockify",
        })) as mock_start:
            r4 = client.post("/api/accounts/live-login/start", json={"account_id": "nick1", "mobile_mode": True})
            assert r4.status_code == 200
            assert r4.json()["mobile_mode"] is True
            mock_start.assert_awaited_once_with(account_id="nick1", target_url="", mobile_mode=True)

        import anti_detect
        desk_opts = anti_detect.get_context_options("nick1")
        assert desk_opts["is_mobile"] is False

        with patch("live_browser_session.live_session_manager.send_text_or_key", new=AsyncMock(return_value={
            "status": "ok",
            "message": "Đã gửi nội dung tới trình duyệt Live.",
        })) as mock_send:
            r5 = client.post("/api/accounts/live-login/send-text", json={"text": "0912345678", "press_enter": True})
            assert r5.status_code == 200
            mock_send.assert_awaited_once_with(text="0912345678", press_enter=True, backspace_count=0)

        with patch("live_browser_session.live_session_manager.scroll_page", new=AsyncMock(return_value={
            "status": "ok",
            "direction": "down",
            "delta_y": 460,
        })) as mock_scroll:
            r6 = client.post("/api/accounts/live-login/scroll", json={"direction": "down", "amount": 460})
            assert r6.status_code == 200
            mock_scroll.assert_awaited_once_with(direction="down", amount=460)


def test_fetch_and_cache_fb_profile_saves_name_and_avatar(tmp_path):
    accs_state = [{"id": "nick1", "name": "Nick 1 (Chính)", "user_name": "", "avatar_url": ""}]

    def fake_modify(fn):
        fn(accs_state)
        return True

    html_resp = MagicMock(
        status_code=200,
        url="https://www.facebook.com/profile.php?id=61579087191602",
        text='"NAME":"\\u0110o\\u00e0n Ng\\u1ecdc Thanh" "profilePicLarge":{"uri":"https:\\/\\/scontent.example.com\\/a.jpg"}',
    )
    img_resp = MagicMock(
        status_code=200,
        headers={"Content-Type": "image/jpeg"},
        content=b"\xff\xd8\xff" + (b"0" * 600),
    )

    with patch("session_manager.load_session", return_value={"cookies": [{"name": "c_user", "value": "61579087191602"}, {"name": "xs", "value": "x"}]}), \
         patch.object(multi_account_manager, "BASE_DIR", str(tmp_path)), \
         patch.object(multi_account_manager, "get_account_proxy", return_value={}), \
         patch.object(multi_account_manager, "modify_accounts_config", side_effect=fake_modify), \
         patch("anti_detect.load_fingerprint", return_value={"user_agent": "Mozilla/5.0"}), \
         patch("requests.get", side_effect=[html_resp, img_resp]):
        res = multi_account_manager.fetch_and_cache_fb_profile("nick1")
        assert res["user_name"] == "Đoàn Ngọc Thanh"
        assert res["avatar_url"].startswith("/static/avatars/nick1.jpg")
        assert (tmp_path / "static" / "avatars" / "nick1.jpg").exists()
        assert accs_state[0]["user_name"] == "Đoàn Ngọc Thanh"


def test_start_session_requires_proxy_for_unlogged_account():
    import asyncio
    import live_browser_session

    mgr = live_browser_session.LiveBrowserSessionManager()
    unlogged_cfg = [{"id": "nick4", "status": "logged_out", "is_logged_in": False, "c_user": ""}]
    with patch.object(multi_account_manager, "load_accounts_config", return_value=unlogged_cfg), \
         patch.object(live_browser_session, "get_proxy_options", return_value={}):
        res = asyncio.run(mgr.start_session("nick4"))
        assert res["status"] == "error"
        assert res["code"] == "PROXY_REQUIRED"

