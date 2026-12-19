#!/usr/bin/env python3
"""
Kiểm tra & sửa ánh xạ phiên ↔ nick.

Vấn đề: file cookie backup / session cache có thể chứa phiên của nick khác
(ví dụ nick1_cookies.json lại chứa UID của nick2) -> Facebook thấy cùng 1 phiên
đăng nhập/đăng xuất liên tục dưới nhiều nick -> tài khoản bị đá.

Công cụ này:
  1. Báo cáo UID thực tế của từng nick (đọc từ Chrome profile + cookie cache)
  2. So sánh với UID khai báo trong accounts_config.json
  3. Dọn file cookie/session cache bị lẫn
  4. Cập nhật lại UID khai báo cho khớp thực tế (nếu bạn xác nhận)

Cách chạy:  .venv/bin/python3 fix_session_mapping.py --report
            .venv/bin/python3 fix_session_mapping.py --clean
            .venv/bin/python3 fix_session_mapping.py --accept-actual
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from session_manager import clear_session, get_session_file, load_session
from multi_account_manager import load_accounts_config, get_account_profile_path


def read_profile_cuser(profile_dir: str) -> str:
    """Đọc c_user trực tiếp từ Chrome Cookies SQLite của profile"""
    for cand in ["Default/Cookies", "Default/Network/Cookies"]:
        p = os.path.join(profile_dir, cand)
        if not os.path.exists(p):
            continue
        tmp = "/tmp/_ck_probe.db"
        try:
            shutil.copy(p, tmp)
            con = sqlite3.connect(tmp)
            try:
                rows = con.execute(
                    "SELECT value FROM cookies WHERE name='c_user' AND host_key LIKE '%facebook%'"
                ).fetchall()
                for (v,) in rows:
                    if v:
                        return str(v)
            finally:
                con.close()
        except Exception:
            pass
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return ""


def read_cache_cuser(account_id: str) -> str:
    d = load_session(account_id)
    if not d:
        return ""
    return next((str(c.get("value", "")) for c in d.get("cookies", []) if c.get("name") == "c_user"), "")


def read_legacy_cuser(account_id: str) -> str:
    p = os.path.join(BASE_DIR, f"{account_id}_cookies.json")
    if not os.path.exists(p):
        return ""
    try:
        cks = json.load(open(p, encoding="utf-8"))
        return next((str(c.get("value", "")) for c in cks if c.get("name") == "c_user"), "")
    except Exception:
        return ""


def collect():
    rows = []
    for a in load_accounts_config():
        aid = a.get("id", "")
        prof = get_account_profile_path(aid)
        rows.append({
            "id": aid,
            "name": a.get("name", aid),
            "fb_account": a.get("fb_account", ""),
            "declared_uid": str(a.get("c_user", "") or ""),
            "profile_uid": read_profile_cuser(prof),
            "cache_uid": read_cache_cuser(aid),
            "legacy_uid": read_legacy_cuser(aid),
        })
    return rows


def report(rows):
    print("=" * 96)
    print("📋 BÁO CÁO ÁNH XẠ PHIÊN ↔ NICK")
    print("=" * 96)
    print(f"{'NICK':7s} {'UID khai báo':17s} {'UID profile':17s} {'UID cache':17s} {'UID legacy':17s}  TRẠNG THÁI")
    print("-" * 96)
    for r in rows:
        def fmt(u):
            return u if u else "-"
        seen = {r["profile_uid"], r["cache_uid"], r["legacy_uid"]} - {""}
        if len(seen) > 1:
            status = "🚨 LẪN NHIỀU UID"
        elif r["declared_uid"] and seen and r["declared_uid"] not in seen:
            status = "⚠️  KHÁC UID KHAI BÁO"
        elif seen:
            status = "✅ OK"
        else:
            status = "⚪ CHƯA ĐĂNG NHẬP"
        print(f"{r['id']:7s} {fmt(r['declared_uid']):17s} {fmt(r['profile_uid']):17s} "
              f"{fmt(r['cache_uid']):17s} {fmt(r['legacy_uid']):17s}  {status}")
    print("=" * 96)


def clean(rows):
    """Xoá cache/legacy cookie bị lẫn (chỉ xoá khi UID khác UID khai báo)"""
    print("\n🧹 DỌN PHIÊN BỊ LẪN...")
    for r in rows:
        declared = r["declared_uid"]
        if not declared:
            continue
        for label, uid in [("cache", r["cache_uid"]), ("legacy", r["legacy_uid"])]:
            if uid and uid != declared:
                if label == "cache":
                    clear_session(r["id"])
                else:
                    p = os.path.join(BASE_DIR, f"{r['id']}_cookies.json")
                    if os.path.exists(p):
                        os.remove(p)
                print(f"  ✅ Đã xoá {label} cookie của {r['id'].upper()} (UID {uid} ≠ {declared})")
            elif uid and uid == declared:
                print(f"  ℹ️  {r['id'].upper()} {label}: UID khớp ({uid}) - giữ nguyên")
    print("\n💡 Bây giờ bot sẽ đăng nhập lại bằng đúng tài khoản của từng nick.")


def accept_actual(rows):
    """Lấy UID thực tế (từ profile) làm UID khai báo qua transaction an toàn"""
    from multi_account_manager import modify_accounts_config
    print("\n✅ CẬP NHẬT UID KHAI BÁO THEO THỰC TẾ...")
    updates = {}
    for r in rows:
        actual = r["profile_uid"] or r["cache_uid"] or r["legacy_uid"]
        if not actual:
            print(f"  ⚪ {r['id'].upper()}: chưa có UID thực tế - bỏ qua")
            continue
        if r["declared_uid"] == actual:
            print(f"  ℹ️  {r['id'].upper()}: đã khớp ({actual})")
            continue
        updates[r["id"]] = actual

    if not updates:
        print("  ℹ️  Không có thay đổi UID")
        print()
        return

    def _updater(accounts):
        for acc_id, actual in updates.items():
            for a in accounts:
                if a.get("id") == acc_id:
                    print(f"  🔄 {acc_id.upper()}: {a.get('c_user') or '(trống)'} → {actual}")
                    a["c_user"] = actual
                    break
        return accounts

    modify_accounts_config(_updater)
    print("  💾 Đã lưu accounts_config.json qua modify_accounts_config")
    print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--accept-actual", action="store_true")
    args = ap.parse_args()

    rws = collect()
    if args.clean:
        clean(rws)
    if args.accept_actual:
        accept_actual(rws)
    if not args.clean and not args.accept_actual:
        report(rws)
