#!/usr/bin/env python3
"""
Test cho các sửa đổi kiến trúc đăng nhập tự động:
  1. Session Keeper: lọc cookie domain, max_age, dedupe attempt
  2. check_duplicate_accounts(): phát hiện trùng UID thật
  3. Anti-detect: fingerprint ổn định, proxy parse
  4. bot_engine: không đếm trùng login guard, chặn trùng UID, backup fallback tắt mặc định
"""

import os
import sys
import json
import shutil
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

PASS = 0
FAIL = 0


def check(desc, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ {desc}")
    else:
        FAIL += 1
        print(f"  ❌ {desc}")


print("\n" + "=" * 62)
print("🧪 TEST KIẾN TRÚC ĐĂNG NHẬP TỰ ĐỘNG (v2)")
print("=" * 62)

# ---------------------------------------------------------------- [1]
print("\n[1] Session Keeper - lọc cookie theo domain")
import session_manager as sm

mixed = [
    {"name": "c_user", "value": "123", "domain": ".facebook.com"},
    {"name": "xs", "value": "abc", "domain": ".facebook.com"},
    {"name": "session", "value": "xyz", "domain": ".tyrahome.win"},
    {"name": "empty", "value": "", "domain": ".facebook.com"},
    {"name": "", "value": "v", "domain": ".facebook.com"},
    {"value": "v2", "domain": ".facebook.com"},
]
filtered = sm.filter_session_cookies(mixed)
names = sorted(c["name"] for c in filtered)
check("chỉ giữ cookie facebook", set(names) == {"c_user", "xs"})
check("loại cookie rỗng giá trị", all(c["value"] for c in filtered))
check("loại cookie thiếu tên", all(c.get("name") for c in filtered))

# ---------------------------------------------------------------- [2]
print("\n[2] Session Keeper - max_age hoạt động")
tmpdir = tempfile.mkdtemp()
try:
    sm.save_session("test_age", [
        {"name": "c_user", "value": "1", "domain": ".facebook.com"},
        {"name": "xs", "value": "valid_xs", "domain": ".facebook.com"}
    ], c_user="1")
    check("cookie mới -> load được", len(sm.load_session_cookies("test_age", max_age_minutes=30)) == 2)
    check("max_age=0 -> không load", len(sm.load_session_cookies("test_age", max_age_minutes=0)) == 0)
    check("không truyền max_age -> vẫn load", len(sm.load_session_cookies("test_age")) == 2)
finally:
    shutil.rmtree(tmpdir, ignore_errors=True)
    for p in [sm.get_session_file("test_age"), sm.get_legacy_cookie_file("test_age")]:
        if os.path.exists(p):
            os.remove(p)

# ---------------------------------------------------------------- [3]
print("\n[3] Login Guard - record & can_attempt")
sm.reset_login_guard("t_guard")
allowed, reason = sm.can_attempt_login("t_guard")
check("lần đầu được phép", allowed is True)
check("reason có số lần", "0/" in reason)
for _ in range(sm.MAX_LOGIN_ATTEMPTS_24H):
    sm.record_login_attempt("t_guard")
check("đếm đúng số lần", sm.get_login_attempts("t_guard") == sm.MAX_LOGIN_ATTEMPTS_24H)
allowed, reason = sm.can_attempt_login("t_guard")
check("chạm trần -> bị chặn", allowed is False)
check("reason nói về checkpoint", "checkpoint" in reason.lower())
sm.reset_login_guard("t_guard")
allowed, _ = sm.can_attempt_login("t_guard")
check("reset -> được phép lại", allowed is True)

# ---------------------------------------------------------------- [4]
print("\n[4] Anti-detect - fingerprint ổn định")
import anti_detect

fp1 = anti_detect.load_fingerprint("nick1")
fp2 = anti_detect.load_fingerprint("nick1")
check("fingerprint ổn định giữa 2 lần gọi", fp1 == fp2)
check("UA không chứa Headless", "Headless" not in fp1.get("user_agent", ""))
check("UA chứa Chrome", "Chrome/" in fp1.get("user_agent", ""))
check("có timezone", bool(fp1.get("timezone")))
check("có viewport", fp1.get("viewport", {}).get("width", 0) > 0)

opts = anti_detect.get_context_options("nick1")
check("context options có user_agent", bool(opts.get("user_agent")))
check("context options có locale", opts.get("locale") == "vi-VN")
check("context options có extra headers", "Accept-Language" in opts.get("extra_http_headers", {}))
check("anti-detect JS ẩn webdriver", "webdriver" in anti_detect.ANTI_DETECT_JS)

# ---------------------------------------------------------------- [5]
print("\n[5] Proxy parsing")
import multi_account_manager as mam

p = mam.parse_proxy_url("http://user:pass@1.2.3.4:8080")
check("parse server", p.get("server") == "http://1.2.3.4:8080")
check("parse username", p.get("username") == "user")
check("parse password", p.get("password") == "pass")

p2 = mam.parse_proxy_url("socks5://5.6.7.8:1080")
check("parse socks5", p2.get("server") == "socks5://5.6.7.8:1080")

p3 = mam.parse_proxy_url("")
check("proxy rỗng -> {}", p3 == {})

p4 = mam.parse_proxy_url("1.2.3.4:8080")
check("proxy không có scheme -> thêm http", p4.get("server") == "http://1.2.3.4:8080")

# ---------------------------------------------------------------- [6]
print("\n[6] check_duplicate_accounts - phát hiện trùng UID thật")
cfg_path = os.path.join(BASE_DIR, "accounts_config.json")
backup = None
if os.path.exists(cfg_path):
    backup = open(cfg_path, "r", encoding="utf-8").read()

try:
    test_cfg = [
        {"id": "nick1", "name": "N1", "profile_dir": ".t1", "fb_account": "a@x.com",
         "fb_password": "p", "c_user": "111", "auto_login_enabled": True, "two_factor_secret": "AA"},
        {"id": "nick2", "name": "N2", "profile_dir": ".t2", "fb_account": "b@x.com",
         "fb_password": "p", "c_user": "222", "auto_login_enabled": True, "two_factor_secret": "BB"},
    ]
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(test_cfg, f, ensure_ascii=False, indent=2)

    res = mam.check_duplicate_accounts()
    check("không trùng -> has_duplicates=False", res["has_duplicates"] is False)

    test_cfg[1]["c_user"] = "111"
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(test_cfg, f, ensure_ascii=False, indent=2)

    res = mam.check_duplicate_accounts()
    check("trùng UID -> has_duplicates=True", res["has_duplicates"] is True)
    check("báo chi tiết nick bị trùng", len(res["duplicates"]) >= 1)
    check("message cảnh báo", "trùng" in res["message"].lower())
finally:
    if backup is not None:
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(backup)

# ---------------------------------------------------------------- [7]
print("\n[7] bot_engine - kiểm tra mã nguồn")
src = open(os.path.join(BASE_DIR, "bot_engine.py"), "r", encoding="utf-8").read()

# record_login_attempt chỉ được gọi 1 chỗ duy nhất (ngay trước khi gửi form)
n_record = src.count("record_login_attempt(account_id)")
check("record_login_attempt chỉ gọi 1 lần (khi gửi form)", n_record == 1)

check("có apply_anti_detect", "apply_anti_detect" in src)
check("có get_context_options", "get_context_options" in src)
check("có get_proxy_options", "get_proxy_options" in src)
check("filter cookie domain trong _persist_session", "filter_session_cookies(all_cookies)" in src)
check("trùng UID -> chặn chiến dịch", "dup_pairs" in src and "return False" in src)
check("backup fallback theo config", "enable_backup_nick_fallback" in src)
check("xử lý NEEDS_VERIFICATION bảo vệ tài khoản", "NEEDS_VERIFICATION" in src)
check("selector 2FA chuẩn approvals_code", "approvals_code" in src)
check("khôi phục session qua load_session_cookies", "load_session_cookies" in src)

# ---------------------------------------------------------------- [8]
print("\n[8] matrix_manager - config mới")
import matrix_manager
mc = matrix_manager.load_matrix_config()
check("có enable_backup_nick_fallback", "enable_backup_nick_fallback" in mc)
check("backup fallback mặc định TẮT", mc.get("enable_backup_nick_fallback") is False)

print("\n" + "=" * 62)
print(f"📊 KẾT QUẢ: ✅ {PASS} passed | ❌ {FAIL} failed")
print("=" * 62)

sys.exit(1 if FAIL else 0)
