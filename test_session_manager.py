"""
Test cho Session Keeper - Kiểm tra cơ chế giữ phiên đăng nhập bền vững.
Chạy: .venv/bin/python3 test_session_manager.py
"""

import json
import os
import shutil
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import session_manager as sm

PASSED = 0
FAILED = 0


def check(label, condition, detail=""):
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"  ✅ {label}")
    else:
        FAILED += 1
        print(f"  ❌ {label} {detail}")


def test_save_load():
    print("\n[1] Lưu & đọc cache phiên")
    cookies = [
        {"name": "c_user", "value": "12345678901", "domain": ".facebook.com", "path": "/"},
        {"name": "xs", "value": "abc123", "domain": ".facebook.com", "path": "/"},
    ]
    ok = sm.save_session("test_nick", cookies, c_user="12345678901")
    check("save_session trả về True", ok)

    loaded = sm.load_session("test_nick")
    check("load_session trả về dữ liệu", loaded is not None)
    check("c_user đúng", loaded and loaded.get("c_user") == "12345678901")
    check("số cookie đúng", loaded and len(loaded.get("cookies", [])) == 2)

    legacy = sm.get_legacy_cookie_file("test_nick")
    check("file cookie kiểu cũ cũng được ghi", os.path.exists(legacy))

    cks = sm.load_session_cookies("test_nick")
    check("load_session_cookies trả về 2 cookie", len(cks) == 2)

    info = sm.get_session_info("test_nick")
    check("has_session = True", info.get("has_session") is True)
    check("age_minutes không None", info.get("age_minutes") is not None)

    sm.clear_session("test_nick")
    check("clear_session xoá file cache", not os.path.exists(sm.get_session_file("test_nick")))
    check("clear_session xoá file legacy", not os.path.exists(legacy))


def test_stale():
    print("\n[2] Phát hiện phiên cũ (stale)")
    cookies = [
        {"name": "c_user", "value": "999", "domain": ".facebook.com", "path": "/"},
        {"name": "xs", "value": "dummy_xs", "domain": ".facebook.com", "path": "/"}
    ]
    sm.save_session("test_stale", cookies, c_user="999")

    # Giả lập cache cũ 2 tiếng bằng cách sửa saved_at_ts
    path = sm.get_session_file("test_stale")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["saved_at_ts"] = time.time() - (7200)  # 2 giờ trước
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)

    check("cache > 45 phút bị coi là stale", sm.load_session("test_stale", max_age_minutes=45) is None)
    check("cache vẫn load được nếu không giới hạn tuổi", sm.load_session("test_stale") is not None)
    check("is_stale = True", sm.get_session_info("test_stale").get("is_stale") is True)

    sm.clear_session("test_stale")


def test_login_guard():
    print("\n[3] Login Guard - chống checkpoint")
    sm.reset_login_guard("test_guard")

    allowed, reason = sm.can_attempt_login("test_guard")
    check("lần đầu được phép", allowed is True)
    check("reason có nhắc số lần", "0/" in reason)

    for i in range(sm.MAX_LOGIN_ATTEMPTS_24H):
        sm.record_login_attempt("test_guard")
        time.sleep(0.05)

    check("đếm đúng số lần thử", sm.get_login_attempts("test_guard") == sm.MAX_LOGIN_ATTEMPTS_24H)

    allowed, reason = sm.can_attempt_login("test_guard")
    check("chạm trần -> bị chặn", allowed is False)
    check("reason giải thích lý do", "checkpoint" in reason.lower())

    sm.reset_login_guard("test_guard")
    allowed, _ = sm.can_attempt_login("test_guard")
    check("reset guard -> được phép lại", allowed is True)


def test_backoff():
    print("\n[4] Backoff delay")
    check("lần 0 -> 30s", sm.get_backoff_delay(0) == 30)
    check("lần 1 -> 60s", sm.get_backoff_delay(1) == 60)
    check("lần 2 -> 120s", sm.get_backoff_delay(2) == 120)
    check("lần 5 -> giữ nguyên 120s", sm.get_backoff_delay(5) == 120)


def test_bot_integration():
    print("\n[5] Tích hợp với bot_engine")
    import bot_engine
    check("bot_engine có import json", hasattr(bot_engine, "json"))
    check("bot_engine có _persist_session", hasattr(bot_engine.TyraFacebookBot, "_persist_session"))
    check("bot_engine có _restore_session", hasattr(bot_engine.TyraFacebookBot, "_restore_session"))
    check("bot_engine có _probe_session_alive", hasattr(bot_engine.TyraFacebookBot, "_probe_session_alive"))

    import district_helper as dh
    check("district_helper có import random", hasattr(dh, "random"))


def test_random_bug():
    print("\n[6] Bug 'random' NameError đã được sửa")
    import district_helper as dh
    orig = dh.TEMPLATES_CONFIG_FILE
    bak = open(orig, "r", encoding="utf-8").read() if os.path.exists(orig) else None
    try:
        tpls = [{"name": "TEST_TPL_X", "full_text": "x" * 100,
                 "spin_variants": ["a" * 50, "b" * 50]}]
        with open(orig, "w", encoding="utf-8") as f:
            json.dump(tpls, f)
        r = dh.get_template_clean_content("TEST_TPL_X")
        check("random.choice hoạt động (trả về biến thể)", r in ["a" * 50, "b" * 50], f"got={r[:20]!r}")
        r2 = dh.get_template_clean_content("TEST_TPL_X", variant_index=1)
        check("biến thể có index vẫn đúng", r2 == "b" * 50)
    finally:
        if bak is not None:
            with open(orig, "w", encoding="utf-8") as f:
                f.write(bak)


def cleanup():
    for t in ["test_nick", "test_stale", "test_guard"]:
        sm.clear_session(t)
        sm.reset_login_guard(t)


if __name__ == "__main__":
    print("=" * 60)
    print("TEST SESSION KEEPER - Tyra Facebook Performance Assistant")
    print("=" * 60)
    try:
        test_save_load()
        test_stale()
        test_login_guard()
        test_backoff()
        test_bot_integration()
        test_random_bug()
    finally:
        cleanup()
    print("\n" + "=" * 60)
    print(f"KẾT QUẢ: ✅ {PASSED} passed | ❌ {FAILED} failed")
    print("=" * 60)
    sys.exit(1 if FAILED else 0)
