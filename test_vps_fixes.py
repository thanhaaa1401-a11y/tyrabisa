"""
Test tích hợp: xác minh các fix quan trọng cho VPS.
Chạy: .venv/bin/python3 test_vps_fixes.py
"""

import ast
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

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


def read(path):
    with open(os.path.join(BASE_DIR, path), "r", encoding="utf-8") as f:
        return f.read()


def test_missing_imports():
    print("\n[1] Fix thiếu import (NameError âm thầm)")
    import bot_engine, district_helper
    check("bot_engine có import json", hasattr(bot_engine, "json"))
    check("district_helper có import random", hasattr(district_helper, "random"))

    src = read("bot_engine.py")
    check("bot_engine không còn 'import json' bị thiếu", "\nimport json\n" in src)
    src2 = read("district_helper.py")
    check("district_helper có 'import random'", "\nimport random\n" in src2)


def test_source_is_custom():
    print("\n[2] Fix NameError 'source_is_custom'")
    src = read("bot_engine.py")
    check("có khởi tạo source_is_custom = False", "source_is_custom = False" in src)
    check("có gán source_is_custom từ find_canonical_template",
          "source_is_custom = find_canonical_template" in src)
    # Đảm bảo dùng trước khi gán
    first_use = src.find("if not source_is_custom:")
    first_assign = src.find("source_is_custom = False")
    check("khởi tạo xảy ra TRƯỚC khi sử dụng", 0 <= first_assign < first_use,
          f"assign={first_assign}, use={first_use}")


def test_circuit_breaker():
    print("\n[3] Fix Circuit Breaker NEEDS_CHECK")
    src = read("bot_engine.py")
    check("không còn check creds.get('status')", "creds.get(\"status\") == \"NEEDS_CHECK\"" not in src)
    check("có đọc status từ load_accounts_config", "load_accounts_config()" in src and "_acc_entry" in src)
    check("có kiểm tra NEEDS_CHECK qua _acc_entry",
          '_acc_entry.get("status") == "NEEDS_CHECK"' in src)


def test_vm_flags():
    print("\n[4] Hardening cho VPS (Linux/root)")
    src = read("bot_engine.py")
    check("s_args có --no-sandbox",
          "--no-sandbox" in src)
    check("có --disable-dev-shm-usage", "--disable-dev-shm-usage" in src)
    # Đếm số lần xuất hiện
    n_nosandbox = src.count('"--no-sandbox"')
    check(f"--no-sandbox xuất hiện >= 3 chỗ (thực tế: {n_nosandbox})", n_nosandbox >= 3)

    src_srv = read("server.py")
    check("server.py có fallback channel='chrome'", "launch_kwargs" in src_srv and "channel=\"chrome\"" in src_srv)
    check("server.py thêm --no-sandbox", "--no-sandbox" in src_srv)

    src_lcl = read("launch_chrome_login.py")
    check("launch_chrome_login.py thêm --no-sandbox", "--no-sandbox" in src_lcl)


def test_session_persistence():
    print("\n[5] Session Persistence (Session Keeper)")
    src = read("bot_engine.py")
    check("có import từ session_manager", "from session_manager import" in src)
    check("có _persist_session", "async def _persist_session" in src)
    check("có _restore_session", "async def _restore_session" in src)
    check("có _probe_session_alive", "async def _probe_session_alive" in src)
    check("gọi _persist_session sau login thành công",
          "await self._persist_session(active_ctx, account_id, log)" in src)
    check("gọi _restore_session khi khôi phục phiên",
          "await self._restore_session(active_ctx, account_id, log)" in src)
    check("gọi _restore_session trong run_matrix_slot",
          "await self._restore_session(ctx, n_id, log)" in src)

    # Cookie backup không được nuốt lỗi im lặng
    check("không còn json.dump cookie bị nuốt trong except: pass",
          'json.dump(all_cookies, ck_f, ensure_ascii=False, indent=2)\n                except Exception:\n                    pass' not in src)
    check("_persist_session ghi file cookie kiểu cũ",
          "get_legacy_cookie_file" in read("session_manager.py"))


def test_resilient_login():
    print("\n[6] Auto-Login Resilient (retry + backoff + guard)")
    src = read("bot_engine.py")
    check("retry loop 3 lần trong _post_single_group",
          "for attempt in range(3):" in src)
    check("dùng get_backoff_delay", "get_backoff_delay(attempt)" in src)
    check("có can_attempt_login", "can_attempt_login(account_id)" in src)
    check("có record_login_attempt", "record_login_attempt(account_id)" in src)
    check("có reset_login_guard sau login thành công", "reset_login_guard(account_id)" in src)
    check("probe thực tế thay vì chỉ check c_user",
          "really_alive" in src)
    check("xoá cache phiên hỏng", "clear_session(account_id)" in src)
    # Không còn retry cứng 10 giây
    check("không còn sleep(10) cứng cho retry",
          "đang thử lại lần 2 sau 10 giây" not in src)


def test_nick_context_bug():
    print("\n[7] Fix context nhầm giữa các nick trong Ma Trận")
    src = read("bot_engine.py")
    check("pages_before dùng active_ctx", "pages_before = set(active_ctx.pages)" in src)
    check("pages_after dùng active_ctx", "pages_after = set(active_ctx.pages)" in src)
    check("không còn pages_before = set(self.context.pages)",
          "pages_before = set(self.context.pages)" not in src)
    check("không còn pages_after = set(self.context.pages)",
          "pages_after = set(self.context.pages)" not in src)


def test_tyra_page_none():
    print("\n[8] Fix crash khi dùng Kho Mẫu Nội Bộ (tyra_page = None)")
    src = read("bot_engine.py")
    check("có nhánh xử lý buttons is None", "if buttons is not None:" in src)
    check("không gọi buttons.nth(i) khi buttons None",
          "btn = buttons.nth(i) if buttons is not None else None" in src)
    check("có target_group_url cho chế độ kho nội bộ",
          'target_group_url=(g_meta.get("url", "") if btn is None else "")' in src)


def test_tracker_dup():
    print("\n[9] Fix notify_subscribers trùng lặp")
    src = read("tracker.py")
    # Trong add_tracker_result chỉ được có ĐÚNG 1 lời gọi notify_subscribers()
    start = src.find("def add_tracker_result(")
    end = src.find("def update_tracker_result_to_approved(")
    body = src[start:end]
    check("add_tracker_result gọi notify_subscribers đúng 1 lần",
          body.count("notify_subscribers()") == 1, f"thực tế={body.count('notify_subscribers()')}")
    check("không còn 2 lời gọi liên tiếp",
          "notify_subscribers()\n\n    notify_subscribers()" not in src)


def test_dead_code():
    print("\n[10] Fix dead code sau return")
    src = read("multi_account_manager.py")
    check("check_account_facebook_status không còn return sớm",
          "return check_account_facebook_status_sync(account_id)\n\n    # Cập nhật" not in src)


def test_endpoints():
    print("\n[11] API Session Keeper")
    src = read("server.py")
    check("có GET /api/sessions/status", '@app.get("/api/sessions/status")' in src)
    check("có POST /api/sessions/reset-guard", '@app.post("/api/sessions/reset-guard")' in src)
    check("có POST /api/sessions/clear", '@app.post("/api/sessions/clear")' in src)


def test_security():
    print("\n[12] Hardening bảo mật (deploy)")
    src = read("deploy_vps.sh")
    check("server bind 127.0.0.1 (KHÔNG public)", "Environment=HOST=127.0.0.1" in src)
    check("không còn bind 0.0.0.0", "Environment=HOST=0.0.0.0" not in src)
    check("có cảnh báo bảo mật", "LƯU Ý BẢO MẬT" in src)


def test_gitignore():
    print("\n[13] .gitignore bảo vệ secrets")
    src = read(".gitignore")
    for pat in ["config.json", "accounts_config.json", "*_cookies.json", "session_cache/"]:
        check(f".gitignore chặn {pat}", pat in src)


if __name__ == "__main__":
    print("=" * 66)
    print("TEST VPS FIXES - Tyra Facebook Performance Assistant")
    print("=" * 66)
    for fn in [test_missing_imports, test_source_is_custom, test_circuit_breaker,
               test_vm_flags, test_session_persistence, test_resilient_login,
               test_nick_context_bug, test_tyra_page_none, test_tracker_dup,
               test_dead_code, test_endpoints, test_security, test_gitignore]:
        fn()
    print("\n" + "=" * 66)
    print(f"KẾT QUẢ: ✅ {PASSED} passed | ❌ {FAILED} failed")
    print("=" * 66)
    sys.exit(1 if FAILED else 0)
