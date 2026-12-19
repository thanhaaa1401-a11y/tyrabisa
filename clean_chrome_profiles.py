#!/usr/bin/env python3
"""
Script dọn dẹp các hồ sơ Chrome thừa trên macOS, chỉ giữ lại Nick 1 và Nick 3.
"""
import os
import sys
import json
import shutil
import subprocess

CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome")
LOCAL_STATE = os.path.join(CHROME_DIR, "Local State")

KEEP_PROFILES = {"Default", "Profile 3"}
REMOVE_PROFILES = {"Profile 2", "Profile 4", "Profile 5", "Profile 6"}

def is_chrome_running():
    try:
        out = subprocess.check_output(["pgrep", "-x", "Google Chrome"], text=True).strip()
        return bool(out)
    except Exception:
        return False

def clean_profiles():
    if not os.path.exists(LOCAL_STATE):
        print("❌ Không tìm thấy thư mục Google Chrome!")
        return False

    if is_chrome_running():
        print("⚠️ Google Chrome đang mở. Vui lòng đóng hoàn toàn Chrome (nhấn phím Cmd + Q) rồi chạy lại lệnh!")
        return False

    print("🛡️ Đang sao lưu tệp cấu hình Local State...")
    shutil.copy2(LOCAL_STATE, LOCAL_STATE + ".bak")

    with open(LOCAL_STATE, "r", encoding="utf-8") as f:
        data = json.load(f)

    profile_data = data.get("profile", {})
    info_cache = profile_data.get("info_cache", {})

    removed_names = []
    for p in list(REMOVE_PROFILES):
        # 1. Xoá trong info_cache
        if p in info_cache:
            name = info_cache[p].get("name", p)
            removed_names.append(f"{name} ({p})")
            del info_cache[p]
        
        # 2. Xoá thư mục profile
        p_path = os.path.join(CHROME_DIR, p)
        if os.path.exists(p_path):
            try:
                shutil.rmtree(p_path)
                print(f"   🗑️ Đã xoá thư mục: {p}")
            except Exception as e:
                print(f"   ⚠️ Lỗi xoá thư mục {p}: {e}")

    # Cập nhật lại Local State
    with open(LOCAL_STATE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    print("\n✅ ĐÃ DỌN DẸP THÀNH CÔNG!")
    print("   Các hồ sơ thừa đã xoá:", ", ".join(removed_names))
    print("   Các hồ sơ được GIỮ NGUYÊN:")
    print("     - Nick 1 (Chính): 'Ngọc thanh' / 'Cá nhân 1' (Default)")
    print("     - Nick 3 (Vệ tinh): 'Nick 3' (Profile 3)")
    return True

if __name__ == "__main__":
    clean_profiles()
