"""
Test tự động các lớp bảo vệ của _find_verified_approved_post
Mô phỏng các tình huống thực tế để kiểm tra logic đúng/sai
"""
import re
import json
import os
from collections import Counter

def simulate_find_verified_post(
    group_slug, clean_group_url, card_text, card_links,
    keywords=None, snippet=None, allow_hours=False, recheck_mode=False
):
    clean_kws = [k.strip().lower() for k in (keywords or []) if len(k.strip()) >= 4]
    clean_snip = (snippet or "").strip().lower()[:35]
    clean_card = re.sub(r'[\u200B-\u200D\uFEFF\u034F\xa0]', ' ', card_text.lower())

    if not recheck_mode:
        is_definitely_old = any(t in clean_card for t in [
            "ngày trước", "hôm qua", "tuần trước", "tháng trước", "năm trước",
            "thg ", "tháng ", "yesterday", "days ago", "weeks ago", "months ago"
        ])
        if is_definitely_old and not any(f in clean_card for f in ["vừa xong", "just now", "1 phút", "2 phút"]):
            return None, "BỎ QUA: Bài cũ"
        if allow_hours:
            is_fresh = any(f in clean_card for f in [
                "vừa xong", "vài giây", "just now", "phút", "mins", "min",
                "1 giờ", "2 giờ", "3 giờ", "4 giờ", "5 giờ", "6 giờ",
                "1h", "2h", "3h", "4h", "5h", "6h", "hôm nay", "today"
            ])
        else:
            is_fresh = any(f in clean_card for f in [
                "vừa xong", "vài giây", "just now",
                "1 phút", "2 phút", "3 phút", "4 phút", "5 phút", "10 phút",
                "1m", "2m", "3m", "4m", "5m"
            ])
        if not is_fresh:
            return None, "BỎ QUA: Không đủ mới"
    else:
        is_very_old = any(t in clean_card for t in [
            "tuần trước", "tháng trước", "năm trước",
            "weeks ago", "months ago", "years ago"
        ])
        if is_very_old:
            return None, "BỎ QUA: Quá cũ"

    matched_content = False
    if clean_snip and len(clean_snip) >= 12 and clean_snip in clean_card:
        matched_content = True
    elif clean_kws and any(k in clean_card for k in clean_kws):
        matched_content = True
    if not matched_content:
        return None, "BỎ QUA: Nội dung không khớp"

    for href in card_links:
        if not href: continue
        if "facebook.com/groups/" in href and group_slug not in href.lower():
            continue
        m = re.search(r'(?:multi_permalinks=|/posts/|/permalink/|pcb\.)(\d+)', href)
        if m:
            post_id = m.group(1)
            return f"{clean_group_url}/posts/{post_id}/", "✅ KHỚP"
    return None, "BỎ QUA: Không tìm thấy link"

passed = 0; failed = 0; total = 0

def test(name, result_url, result_reason, expected_match, expected_id=None):
    global passed, failed, total
    total += 1
    ok = True
    if expected_match:
        if result_url is None: ok = False
        elif expected_id and expected_id not in result_url: ok = False
    else:
        if result_url is not None: ok = False
    status = "✅ PASS" if ok else "❌ FAIL"
    if ok: passed += 1
    else: failed += 1
    print(f"  {status} | {name}")
    if not ok:
        print(f"         Kỳ vọng: match={expected_match}, id={expected_id}")
        print(f"         Thực tế: url={result_url}, reason={result_reason}")

# ========= TEST 1: BẢO VỆ CHỐNG BÀI CŨ =========
print("=" * 70)
print("TEST 1: BẢO VỆ CHỐNG LẤY BÀI CŨ")
print("=" * 70)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · 2 tuần trước\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/thuephongquan01/posts/9999000001/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Bài 2 tuần trước (strict) → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · hôm qua\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/thuephongquan01/posts/9999000002/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Bài hôm qua (strict) → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · hôm qua\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/thuephongquan01/posts/9999000003/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Bài hôm qua (recheck) → ✅ CHẤP NHẬN", url, r, True, "9999000003")

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · 2 tháng trước\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/thuephongquan01/posts/9999000004/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Bài 2 tháng trước (recheck) → BỎ QUA", url, r, False)

# ========= TEST 2: BẢO VỆ CHỐNG BÀI NGƯỜI KHÁC =========
print()
print("=" * 70)
print("TEST 2: BẢO VỆ CHỐNG BÀI NGƯỜI KHÁC")
print("=" * 70)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Nguyễn Văn A · vừa xong\n📍 Cho thuê phòng Nguyễn Thị Minh Khai Q3\nLH: 0909.123.456",
    ["https://www.facebook.com/groups/thuephongquan01/posts/8888000001/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Bài người khác (nội dung khác) → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · vừa xong\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/thuephongquan01/posts/7777000001/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Bài đúng nội dung, đúng nhóm, vừa xong → ✅", url, r, True, "7777000001")

# ========= TEST 3: BẢO VỆ CROSS-GROUP =========
print()
print("=" * 70)
print("TEST 3: BẢO VỆ CROSS-GROUP (link nhóm khác)")
print("=" * 70)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · vừa xong\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/phongtroquan3giare/posts/6666000001/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Link Q3 khi kiểm Q1 → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "thuephongquan01", "https://www.facebook.com/groups/thuephongquan01",
    "Đoàn Ngọc Thanh · vừa xong\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/phongtroquan3giare/posts/6666000001/",
     "https://www.facebook.com/groups/thuephongquan01/posts/5555000001/"],
    keywords=["ĐỖ QUANG ĐẨU"])
test("Link Q3 + link Q1 đúng → lấy link đúng", url, r, True, "5555000001")

# ========= TEST 4: RECHECK MODE =========
print()
print("=" * 70)
print("TEST 4: CHẾ ĐỘ RECHECK")
print("=" * 70)

url, r = simulate_find_verified_post(
    "q1.phongtro.club", "https://www.facebook.com/groups/q1.phongtro.club",
    "Đoàn Ngọc Thanh · 5 giờ\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/q1.phongtro.club/posts/4444000001/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Bài 5 giờ trước (recheck) → ✅", url, r, True, "4444000001")

url, r = simulate_find_verified_post(
    "q1.phongtro.club", "https://www.facebook.com/groups/q1.phongtro.club",
    "Đoàn Ngọc Thanh · 1 ngày trước\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/q1.phongtro.club/posts/3333000001/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Bài 1 ngày trước (recheck) → ✅", url, r, True, "3333000001")

url, r = simulate_find_verified_post(
    "q1.phongtro.club", "https://www.facebook.com/groups/q1.phongtro.club",
    "Đoàn Ngọc Thanh · 3 tuần trước\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/q1.phongtro.club/posts/2222000001/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Bài 3 tuần trước (recheck) → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "q1.phongtro.club", "https://www.facebook.com/groups/q1.phongtro.club",
    "Trần Văn B · hôm qua\n📍 Cho thuê nhà nguyên căn Quận 7\nLH: 0912.345.678",
    ["https://www.facebook.com/groups/q1.phongtro.club/posts/1111000001/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Recheck nhưng nội dung khác → BỎ QUA", url, r, False)

url, r = simulate_find_verified_post(
    "q1.phongtro.club", "https://www.facebook.com/groups/q1.phongtro.club",
    "Đoàn Ngọc Thanh · hôm qua\n📍 ĐỖ QUANG ĐẨU, QUẬN 1\nZalo: 0767.440.729",
    ["https://www.facebook.com/groups/phongtroquan10giare/posts/1010000001/"],
    keywords=["ĐỖ QUANG ĐẨU"], recheck_mode=True)
test("Recheck + link nhóm khác → BỎ QUA", url, r, False)

# ========= TEST 5: DỮ LIỆU post_history.json =========
print()
print("=" * 70)
print("TEST 5: KIỂM TRA DỮ LIỆU post_history.json")
print("=" * 70)

if os.path.exists("post_history.json"):
    with open("post_history.json", "r", encoding="utf-8") as f:
        history = json.load(f)

    # 5a: Không trùng post ID trong cùng nhóm
    seen = {}
    dup_same = False
    for item in history:
        url = item.get("url", "")
        group = item.get("clean_group_url", "")
        if "/posts/" in url:
            pid = url.split("/posts/")[-1].strip("/")
            key = f"{group}|{pid}"
            if key in seen:
                dup_same = True
                print(f"  ❌ FAIL | Trùng post ID {pid} trong nhóm {group}")
            seen[key] = True
    total += 1
    if not dup_same:
        passed += 1
        print(f"  ✅ PASS | Không trùng post ID trong cùng nhóm")
    else: failed += 1

    # 5b: Không có post ID chéo nhóm
    pid_groups = {}
    for item in history:
        url = item.get("url", "")
        if "/posts/" in url:
            pid = url.split("/posts/")[-1].strip("/")
            g = item.get("clean_group_url", "")
            pid_groups.setdefault(pid, set()).add(g)
    cross = False
    for pid, gs in pid_groups.items():
        if len(gs) > 1:
            cross = True
            print(f"  ❌ FAIL | Post ID {pid} ở {len(gs)} nhóm: {gs}")
    total += 1
    if not cross:
        passed += 1
        print(f"  ✅ PASS | Mỗi post ID thuộc duy nhất 1 nhóm")
    else: failed += 1

    # 5c: Mẫu Q10 không bị gắn Q1
    q10_q1 = False
    for item in history:
        if "QUẬN 10" in (item.get("template_name","")).upper() and item.get("district") == "Quận 1":
            q10_q1 = True
            print(f"  ❌ FAIL | Mẫu Q10 '{item['template_name']}' bị gắn Q1")
    total += 1
    if not q10_q1:
        passed += 1
        print(f"  ✅ PASS | Mẫu Quận 10 không bị gắn nhầm Quận 1")
    else: failed += 1

    # 5d: Pending không có /posts/
    bad_pending = 0
    for item in history:
        if item.get("post_type") == "pending" and "/posts/" in item.get("url",""):
            bad_pending += 1
    total += 1
    if bad_pending == 0:
        passed += 1
        print(f"  ✅ PASS | Bài pending đều trỏ my_pending_content")
    else:
        failed += 1
        print(f"  ❌ FAIL | {bad_pending} bài pending có link /posts/ giả")

    # 5e: Tổng số bài
    total_entries = len(history)
    approved = sum(1 for h in history if 'approved' in h.get('post_type',''))
    pending = sum(1 for h in history if h.get('post_type') == 'pending')
    fail_count = sum(1 for h in history if h.get('post_type') == 'failed')
    print(f"\n  📊 Tổng: {total_entries} | Approved: {approved} | Pending: {pending} | Failed: {fail_count}")

print()
print("=" * 70)
print(f"KẾT QUẢ TỔNG: {passed}/{total} PASS, {failed}/{total} FAIL")
print("=" * 70)
if failed == 0:
    print("🎉 TẤT CẢ CÁC TEST ĐỀU PASS! Logic bảo vệ hoạt động chính xác.")
else:
    print(f"⚠️ Có {failed} test FAIL cần kiểm tra lại.")
