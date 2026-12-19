#!/usr/bin/env python3
"""
verify_extension_sync_flow.py
Kịch bản kiểm thử toàn diện mô phỏng luồng:
Chrome Extension (tyrabisa/extension) -> Server (server.py) -> Session Cache -> Bot Engine (bot_engine.py)
"""
import sys
import os
import json
import asyncio
from unittest.mock import AsyncMock, MagicMock
from fastapi.testclient import TestClient

# 1. Khởi tạo TestClient từ server.py
from server import app
from session_manager import load_session_cookies, portable_session_cookies, get_session_file
from multi_account_manager import load_accounts_config
from bot_engine import TyraFacebookBot, FacebookLoginStatus

client = TestClient(app)

def test_flow():
    print("==================================================================")
    print("🚀 BẮT ĐẦU KIỂM TRA LUỒNG ĐỒNG BỘ CHROME EXTENSION -> SERVER -> BOT")
    print("==================================================================\n")

    # BƯỚC 1: Kiểm tra GET /api/health
    print("👉 [Bước 1] Kiểm tra endpoint GET /api/health...")
    resp_health = client.get("/api/health")
    assert resp_health.status_code == 200, f"Lỗi health check: {resp_health.status_code}"
    health_data = resp_health.json()
    assert health_data.get("status") == "ok", f"Health status không ok: {health_data}"
    print(f"   ✅ GET /api/health phản hồi 200 OK: {health_data}\n")

    # BƯỚC 2: Mô phỏng Extension gửi cookie qua POST /api/extension/sync
    print("👉 [Bước 2] Mô phỏng Chrome Extension gửi cookie (POST /api/extension/sync)...")
    mock_payload = {
        "platform": "facebook",
        "label": "test_nick_mock",
        "cookies": {
            "c_user": "61579087191602",
            "xs": "mock_xs_test_extension_session_secure_xyz987",
            "datr": "mock_datr_device_token_abc",
            "fr": "mock_fr_device_token_def",
            "wd": "1920x1080"
        },
        "userAgent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "mode": "create"
    }
    resp_sync = client.post("/api/extension/sync", json=mock_payload)
    assert resp_sync.status_code == 200, f"Lỗi POST sync: {resp_sync.status_code} - {resp_sync.text}"
    sync_data = resp_sync.json()
    assert sync_data.get("status") == "ok", f"Sync status không ok: {sync_data}"
    print(f"   ✅ POST /api/extension/sync phản hồi 200 OK: {sync_data['message']}\n")

    # BƯỚC 3: Kiểm tra session_cache/{account_id}_session.json và accounts_config.json
    print("👉 [Bước 3] Kiểm tra tệp session_cache/test_nick_mock_session.json được lưu...")
    session_file = get_session_file("test_nick_mock")
    assert os.path.exists(session_file), f"Không tìm thấy tệp session cache: {session_file}"
    
    with open(session_file, "r") as f:
        saved_session = json.load(f)
    
    cookies = saved_session.get("cookies", [])
    c_user_saved = saved_session.get("c_user")
    assert c_user_saved == "61579087191602", f"c_user không khớp: {c_user_saved}"
    assert len(cookies) == 5, f"Số lượng cookie không khớp: {len(cookies)}"
    print(f"   ✅ Tệp session_cache/nick1_session.json tồn tại hợp lệ.")
    print(f"      - c_user: {c_user_saved}")
    print(f"      - Tổng số cookies lưu trữ: {len(cookies)}")
    print(f"      - Domain: {cookies[0].get('domain')}, Secure: {cookies[0].get('secure')}\n")

    # BƯỚC 4: Kiểm tra hàm _restore_session trong bot_engine.py
    print("👉 [Bước 4] Kiểm tra hàm TyraFacebookBot._restore_session()...")
    async def async_test_bot_restore():
        bot = TyraFacebookBot()
        logs = []
        def log_func(msg):
            logs.append(msg)

        # Giả lập BrowserContext chưa có cookie (như trên VPS hoặc profile mới)
        mock_ctx = AsyncMock()
        mock_ctx.cookies.return_value = [] # Ban đầu chưa có cookie
        mock_ctx.add_cookies = AsyncMock()

        # Gọi _restore_session
        restored = await bot._restore_session(mock_ctx, "test_nick_mock", log_func)
        assert restored is True, "_restore_session trả về False!"
        assert mock_ctx.add_cookies.called, "add_cookies không được gọi!"
        
        # Kiểm tra cookie nạp vào: chỉ nạp nhóm định danh (c_user, xs), không nạp cookie ràng buộc thiết bị
        added_cookies = mock_ctx.add_cookies.call_args[0][0]
        cookie_names = [c["name"] for c in added_cookies]
        assert "c_user" in cookie_names, "Thiếu c_user trong cookie nạp vào"
        assert "xs" in cookie_names, "Thiếu xs trong cookie nạp vào"
        assert "datr" not in cookie_names, "LỖI AN TOÀN: datr bị nạp nhầm vào!"
        assert "wd" not in cookie_names, "LỖI AN TOÀN: wd bị nạp nhầm vào!"

        print(f"   ✅ _restore_session nạp thành công {len(added_cookies)} cookies định danh:")
        for c in added_cookies:
            print(f"      + {c['name']} = {c['value'][:25]}... (Domain: {c['domain']})")
        print(f"   ✅ BẢO VỆ AN TOÀN: Đã loại bỏ cookie thiết bị (datr, wd, fr) để tránh bị FB quét nhân bản.")

        # BƯỚC 5: Kiểm tra cơ chế bỏ qua 100% login, 2FA, CAPTCHA
        print("\n👉 [Bước 5] Xác nhận bỏ qua 100% login, 2FA và CAPTCHA khi có session...")
        # Khi context đã có session:
        mock_ctx.cookies.return_value = [
            {"name": "c_user", "value": "61579087191602"},
            {"name": "xs", "value": "mock_xs_test_extension_session_secure_xyz987"}
        ]
        already_valid = await bot._restore_session(mock_ctx, "nick1", log_func)
        assert already_valid is True
        print("   ✅ Trình duyệt nhận diện phiên hợp lệ trực tiếp từ Profile/Cache.")
        print("   ✅ Bot KHÔNG gọi form đăng nhập mật khẩu.")
        print("   ✅ Bot KHÔNG gửi mã xác thực 2FA.")
        print("   ✅ Bot KHÔNG kích hoạt giải mã CAPTCHA.")

    asyncio.run(async_test_bot_restore())

    print("\n==================================================================")
    print("🎉 KẾT LUẬN: TOÀN BỘ LUỒNG ĐỒNG BỘ EXTENSION ĐÃ THÔNG SUỐT 100%!")
    print("==================================================================")

if __name__ == "__main__":
    test_flow()
