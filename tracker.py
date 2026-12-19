"""
Module theo dõi tiến trình (Progress Tracker) chi tiết từng bước
Hỗ trợ hiển thị vị trí (Tại Tyrahome hay Facebook) và các bước thao tác cụ thể
"""

from __future__ import annotations

import datetime
import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple
try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

POST_HISTORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "post_history.json")
VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh") if ZoneInfo else None


def _get_vn_now(now_dt: Optional[datetime.datetime] = None) -> datetime.datetime:
    if now_dt is not None:
        return now_dt
    if VN_TZ is not None:
        return datetime.datetime.now(VN_TZ)
    return datetime.datetime.now()


def _extract_item_datetime(item: dict) -> Optional[datetime.datetime]:
    ts = item.get("posted_at_ts")
    if ts is not None:
        try:
            ts_val = float(ts)
            if ts_val > 0:
                if VN_TZ is not None:
                    return datetime.datetime.fromtimestamp(ts_val, VN_TZ)
                return datetime.datetime.fromtimestamp(ts_val)
        except (TypeError, ValueError):
            pass

    for key in ("created_at", "Thời gian"):
        raw = str(item.get(key) or "").strip()
        if not raw:
            continue
        m_dmy = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", raw)
        if m_dmy:
            try:
                return datetime.datetime(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
            except ValueError:
                pass
        m_ymd = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw)
        if m_ymd:
            try:
                return datetime.datetime(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
            except ValueError:
                pass
    return None


def prune_history_to_current_month(
    items: List[dict],
    now_dt: Optional[datetime.datetime] = None,
) -> Tuple[List[dict], bool]:
    """Chỉ giữ lại dữ liệu bài đăng thuộc tháng hiện tại; qua tháng mới xóa hết tháng cũ."""
    ref = _get_vn_now(now_dt)
    cur_ym = (ref.year, ref.month)
    kept: List[dict] = []
    changed = False
    for item in items or []:
        if not isinstance(item, dict):
            changed = True
            continue
        dt = _extract_item_datetime(item)
        if dt is not None and (dt.year, dt.month) == cur_ym:
            kept.append(item)
        else:
            changed = True
    return kept, changed


def _write_history_file_atomic(history: List[dict]) -> None:
    parent = os.path.dirname(POST_HISTORY_FILE) or "."
    tmp_path = os.path.join(parent, f".post_history.tmp.{os.getpid()}")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, POST_HISTORY_FILE)


def load_pruned_post_history(now_dt: Optional[datetime.datetime] = None) -> List[dict]:
    """Đọc post_history.json và tự động xóa sạch dữ liệu các tháng trước."""
    if not os.path.exists(POST_HISTORY_FILE):
        return []
    try:
        with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, list):
            raw = []
    except Exception:
        return []

    kept, changed = prune_history_to_current_month(raw, now_dt=now_dt)
    if changed:
        try:
            _write_history_file_atomic(kept)
        except Exception as e:
            print(f"Lỗi khi dọn post_history.json theo tháng: {e}")
    return kept


def sync_tracker_with_history():
    """Đồng bộ trạng thái từ post_history.json vào GLOBAL_TRACKER['results'] trong RAM"""
    try:
        hist = load_pruned_post_history()
        kept_results, results_pruned = prune_history_to_current_month(GLOBAL_TRACKER.get("results", []))
        if results_pruned:
            GLOBAL_TRACKER["results"] = kept_results
        if not hist:
            if results_pruned:
                notify_subscribers()
            return
        hist_map = {}
        for h in hist:
            key = (h.get("nick_id"), h.get("clean_group_url"), h.get("template_name"))
            hist_map[key] = h
            if h.get("url"):
                hist_map[h.get("url")] = h

        updated = results_pruned
        for r in GLOBAL_TRACKER.get("results", []):
            key = (r.get("nick_id"), r.get("clean_group_url"), r.get("Mẫu bài viết"))
            matched = hist_map.get(key) or hist_map.get(r.get("url"))
            if matched and matched.get("post_type") == "approved" and r.get("post_type") != "approved":
                r["post_type"] = "approved"
                r["Trạng thái"] = matched.get("status", "✅ Đã duyệt tự động & Tính KPI")
                r["url"] = matched.get("url", "")
                r["Liên kết bài viết"] = matched.get("url", "")
                if matched.get("post_id"):
                    r["post_id"] = matched.get("post_id")
                updated = True

        if updated:
            notify_subscribers()
    except Exception as e:
        print(f"Error syncing tracker with history: {e}")


def load_post_history(nick_id: Optional[str] = None, slot_id: Optional[str] = None) -> List[dict]:
    """Tải lịch sử bài viết trong tháng hiện tại từ file post_history.json"""
    history = load_pruned_post_history()
    kept_results, _ = prune_history_to_current_month(GLOBAL_TRACKER.get("results", []))

    # Ghép thêm các bài mới đăng trong phiên hiện tại nếu có
    existing_urls = {h.get("url") for h in history if h.get("url")}
    for r in kept_results:
        r_url = r.get("url")
        if r_url and r_url not in existing_urls and r.get("post_type") in ["approved", "pending"]:
            item = {
                "id": f"post_{int(r.get('posted_at_ts', time.time()))}",
                "nick_id": r.get("nick_id", "nick1"),
                "slot_id": r.get("slot_id", ""),
                "group_name": r.get("Tên nhóm", ""),
                "clean_group_url": r.get("clean_group_url", ""),
                "district": r.get("Khu vực", ""),
                "template_name": r.get("Mẫu bài viết", ""),
                "status": r.get("Trạng thái", ""),
                "post_type": r.get("post_type", "approved"),
                "url": r_url,
                "created_at": r.get("Thời gian", ""),
                "posted_at_ts": r.get("posted_at_ts", time.time())
            }
            history.insert(0, item)
            existing_urls.add(r_url)

    # Sắp xếp mới nhất lên đầu
    history.sort(key=lambda x: x.get("posted_at_ts", 0), reverse=True)

    if nick_id:
        history = [h for h in history if h.get("nick_id") == nick_id]
    if slot_id:
        history = [
            h for h in history
            if h.get("slot_id") == slot_id
            or slot_id in h.get("slot_id", "")
            or h.get("slot_id", "").startswith(f"matrix_{slot_id}")
        ]

    return history


def save_single_post_to_history(post_item: dict):
    """Lưu bài viết đã đăng vào post_history.json (chỉ giữ dữ liệu trong tháng hiện tại)"""
    try:
        history = load_pruned_post_history()

        target_url = post_item.get("url", "").strip()
        if not target_url:
            return

        for idx, h in enumerate(history):
            if h.get("url") == target_url:
                history[idx] = post_item
                break
        else:
            history.insert(0, post_item)

        history, _ = prune_history_to_current_month(history)
        if len(history) > 2000:
            history = history[:2000]

        _write_history_file_atomic(history)
    except Exception as e:
        print(f"Lỗi khi lưu post_history.json: {e}")

# Các bước trong quy trình đăng bài
PIPELINE_STEPS = [
    {"id": 1, "name": "🏢 Chuẩn bị Tyra", "desc": "Nạp bài & ảnh vào bộ nhớ"},
    {"id": 2, "name": "🌐 Mở Nhóm FB", "desc": "Mở tab nhóm Facebook"},
    {"id": 3, "name": "📷 Đính Kèm Ảnh", "desc": "Tải & biến thiên ảnh chống AI"},
    {"id": 4, "name": "✍️ Dán Bài Viết", "desc": "Dán nội dung spin vào khung"},
    {"id": 5, "name": "🚀 Đăng & Chờ Load", "desc": "Bấm đăng và chờ nạp bài"},
    {"id": 6, "name": "📊 Báo Bài KPI", "desc": "Lưu vết bài viết vào Tyrahome"},
    {"id": 7, "name": "😴 Nghỉ An Toàn", "desc": "Giãn cách chống Facebook quét spam"}
]


def load_all_history_as_results() -> List[dict]:
    """Tải bài viết trong tháng hiện tại từ post_history.json và định dạng cho bảng KPI"""
    history = load_pruned_post_history()

    results = []
    for h in history:
        r = {
            "Thời gian": h.get("created_at") or (datetime.datetime.fromtimestamp(h.get("posted_at_ts", time.time())).strftime("%H:%M:%S %d/%m/%Y") if h.get("posted_at_ts") else ""),
            "Tên nhóm": h.get("group_name", ""),
            "clean_group_url": h.get("clean_group_url", ""),
            "Trạng thái": h.get("status", "✅ Đã duyệt tự động & Tính KPI"),
            "post_type": h.get("post_type", "approved"),
            "url": h.get("url", ""),
            "Liên kết bài viết": h.get("url", ""),
            "post_id": h.get("post_id") or h.get("id", ""),
            "Mẫu bài viết": h.get("template_name", ""),
            "Khu vực": h.get("district", ""),
            "posted_at_ts": h.get("posted_at_ts", 0),
            "duration_sec": 0,
            "duration_str": "-",
            "nick_id": h.get("nick_id", "nick1"),
            "slot_id": h.get("slot_id", ""),
            "rechecked_at": None
        }
        results.append(r)
    return results


GLOBAL_TRACKER: Dict = {
    "is_running": False,
    "status_text": "Chưa có chiến dịch nào đang chạy",
    "location": "Sẵn sàng",                     # "🏢 Tại Tyrahome", "🌐 Tại Facebook", "😴 Nghỉ an toàn"
    "current_step_id": 0,                      # 1 đến 7
    "current_step_name": "Sẵn sàng",
    "action_detail": "Bấm nút bắt đầu để chạy chiến dịch",
    "posted_count": 0,
    "total_target": 30,
    "current_group": "",
    "current_template": "",
    "current_district": "",
    "last_spun_content": "",                   # Lưu bài viết AI vừa spin để người dùng đọc trực tiếp trên màn hình
    "countdown": 0,
    "need_fb_login": False,
    "current_step_start_time": 0.0,
    "group_start_time": 0.0,
    "step_durations": {},                      # {"1": 1.8, "2": 3.2, ...}
    "failed_at_step": None,                    # ID bước bị lỗi (nếu có)
    "last_group_duration": 0.0,
    "avg_group_duration": 0.0,
    "logs": [],
    "results": load_all_history_as_results()
}

TRACKER_SUBSCRIBERS = []


def subscribe_tracker(callback):
    if callback not in TRACKER_SUBSCRIBERS:
        TRACKER_SUBSCRIBERS.append(callback)


def unsubscribe_tracker(callback):
    if callback in TRACKER_SUBSCRIBERS:
        TRACKER_SUBSCRIBERS.remove(callback)


def notify_subscribers():
    for cb in list(TRACKER_SUBSCRIBERS):
        try:
            cb(GLOBAL_TRACKER)
        except Exception:
            pass


def stop_tracker(reason: str = "Đã dừng chiến dịch", is_done: bool = False):
    GLOBAL_TRACKER["is_running"] = False
    GLOBAL_TRACKER["status_text"] = reason
    GLOBAL_TRACKER["action_detail"] = reason
    GLOBAL_TRACKER["location"] = "✅ Hoàn tất" if is_done else "🛑 Đã dừng"
    GLOBAL_TRACKER["countdown"] = 0
    GLOBAL_TRACKER["current_step_start_time"] = 0.0
    notify_subscribers()


def reset_tracker(total_target: int = 30):
    now = time.time()
    GLOBAL_TRACKER["is_running"] = True
    GLOBAL_TRACKER["status_text"] = "Đang khởi động chiến dịch..."
    GLOBAL_TRACKER["location"] = "🏢 Tại Tyrahome"
    GLOBAL_TRACKER["current_step_id"] = 1
    GLOBAL_TRACKER["current_step_name"] = "🏢 Chuẩn bị Tyra"
    GLOBAL_TRACKER["action_detail"] = "Đang mở trang Trợ lý Facebook trên Tyrahome..."
    GLOBAL_TRACKER["posted_count"] = 0
    GLOBAL_TRACKER["total_target"] = total_target
    GLOBAL_TRACKER["current_group"] = ""
    GLOBAL_TRACKER["countdown"] = 0
    GLOBAL_TRACKER["need_fb_login"] = False
    GLOBAL_TRACKER["current_step_start_time"] = now
    GLOBAL_TRACKER["group_start_time"] = now
    GLOBAL_TRACKER["step_durations"] = {}
    GLOBAL_TRACKER["failed_at_step"] = None
    GLOBAL_TRACKER["last_group_duration"] = 0.0
    GLOBAL_TRACKER["avg_group_duration"] = 0.0
    GLOBAL_TRACKER["logs"] = []
    GLOBAL_TRACKER["results"] = load_all_history_as_results()
    notify_subscribers()


def update_tracker(
    status_text: str = None,
    location: str = None,
    current_step_id: int = None,
    current_step_name: str = None,
    action_detail: str = None,
    posted_count: int = None,
    current_group: str = None,
    current_template: str = None,
    current_district: str = None,
    last_spun_content: str = None,
    countdown: int = None,
    need_fb_login: bool = None,
    is_running: bool = None,
    **kwargs
):
    now = time.time()

    # Tự động tính toán thời gian thực hiện của bước vừa hoàn thành khi chuyển bước
    if current_step_id is not None and current_step_id != GLOBAL_TRACKER.get("current_step_id", 0):
        prev_step_id = GLOBAL_TRACKER.get("current_step_id", 0)
        start_t = GLOBAL_TRACKER.get("current_step_start_time", 0.0)
        if prev_step_id > 0 and start_t > 0:
            elapsed = round(max(0.1, now - start_t), 1)
            if "step_durations" not in GLOBAL_TRACKER or not isinstance(GLOBAL_TRACKER["step_durations"], dict):
                GLOBAL_TRACKER["step_durations"] = {}
            GLOBAL_TRACKER["step_durations"][str(prev_step_id)] = elapsed

        GLOBAL_TRACKER["current_step_id"] = current_step_id
        GLOBAL_TRACKER["current_step_start_time"] = now

        # Nếu bắt đầu bước 1 của một nhóm mới, reset bộ đếm các bước
        if current_step_id == 1:
            GLOBAL_TRACKER["step_durations"] = {}
            GLOBAL_TRACKER["failed_at_step"] = None
            GLOBAL_TRACKER["group_start_time"] = now

    if status_text is not None:
        GLOBAL_TRACKER["status_text"] = status_text
    if location is not None:
        GLOBAL_TRACKER["location"] = location
    if current_step_name is not None:
        GLOBAL_TRACKER["current_step_name"] = current_step_name
    if action_detail is not None:
        GLOBAL_TRACKER["action_detail"] = action_detail
    if posted_count is not None:
        GLOBAL_TRACKER["posted_count"] = posted_count
    if current_group is not None:
        GLOBAL_TRACKER["current_group"] = current_group
    if current_template is not None:
        GLOBAL_TRACKER["current_template"] = current_template
    if current_district is not None:
        GLOBAL_TRACKER["current_district"] = current_district
    if last_spun_content is not None:
        GLOBAL_TRACKER["last_spun_content"] = last_spun_content
    if countdown is not None:
        GLOBAL_TRACKER["countdown"] = countdown
    if need_fb_login is not None:
        GLOBAL_TRACKER["need_fb_login"] = need_fb_login
    if is_running is not None:
        GLOBAL_TRACKER["is_running"] = is_running
    for k, v in kwargs.items():
        GLOBAL_TRACKER[k] = v
    notify_subscribers()


def add_tracker_log(msg: str):
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    msg_str = str(msg).strip()
    if not msg_str:
        return
    # Tránh lặp lại log giống hệt liên tiếp
    if GLOBAL_TRACKER["logs"]:
        last_log = GLOBAL_TRACKER["logs"][-1]
        # So sánh nội dung phía sau timestamp
        if last_log.endswith(f"] {msg_str}"):
            return
    GLOBAL_TRACKER["logs"].append(f"[{timestamp}] {msg_str}")
    if len(GLOBAL_TRACKER["logs"]) > 200:
        GLOBAL_TRACKER["logs"].pop(0)
    notify_subscribers()


def add_tracker_result(
    group_name: str,
    status: str,
    url: str = "",
    post_type: str = "approved",
    duration_sec: Optional[float] = None,
    clean_group_url: str = "",
    post_id: Optional[str] = None,
    post_keywords: Optional[List[str]] = None,
    snippet: str = "",
    failed_step_id: Optional[int] = None,
    template_name: str = "",
    district: str = "",
    nick_id: str = "nick1",
    slot_id: str = ""
):
    now = time.time()
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")

    if post_type == "failed":
        GLOBAL_TRACKER["failed_at_step"] = failed_step_id or GLOBAL_TRACKER.get("current_step_id", 0)

    # Tính toán thời lượng đăng của nhóm này
    if duration_sec is None:
        group_t0 = GLOBAL_TRACKER.get("group_start_time", 0.0)
        if group_t0 > 0:
            duration_sec = round(max(0.5, now - group_t0), 1)
        else:
            d_dict = GLOBAL_TRACKER.get("step_durations", {})
            duration_sec = round(sum(d_dict.get(str(i), 0.0) for i in range(1, 7)), 1)
            if duration_sec <= 0:
                duration_sec = 0.0

    GLOBAL_TRACKER["last_group_duration"] = duration_sec

    result_item = {
        "Thời gian": timestamp,
        "Tên nhóm": group_name,
        "clean_group_url": clean_group_url,
        "Trạng thái": status,
        "post_type": post_type,  # "approved" | "pending" | "failed"
        "url": url,
        "Liên kết bài viết": url if url else "Đang cập nhật",
        "post_id": post_id or "",
        "Mẫu bài viết": template_name or GLOBAL_TRACKER.get("current_template", ""),
        "Khu vực": district or GLOBAL_TRACKER.get("current_district", ""),
        "post_keywords": post_keywords or [],
        "snippet": snippet or "",
        "posted_at_ts": now,
        "duration_sec": duration_sec,
        "duration_str": f"{duration_sec}s" if duration_sec > 0 else "-",
        "nick_id": nick_id,
        "slot_id": slot_id,
        "rechecked_at": None
    }
    kept_results, _ = prune_history_to_current_month(GLOBAL_TRACKER.get("results", []))
    GLOBAL_TRACKER["results"] = kept_results
    GLOBAL_TRACKER["results"].insert(0, result_item)

    # Lưu vĩnh viễn vào post_history.json nếu đăng thành công hoặc chờ duyệt có link
    if post_type in ["approved", "pending"] and url:
        date_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")
        history_entry = {
            "id": f"post_{int(now)}_{post_id or ''}",
            "nick_id": nick_id,
            "slot_id": slot_id,
            "group_name": group_name,
            "clean_group_url": clean_group_url,
            "district": district or GLOBAL_TRACKER.get("current_district", ""),
            "template_name": template_name or GLOBAL_TRACKER.get("current_template", ""),
            "status": status,
            "post_type": post_type,
            "url": url,
            "created_at": date_str,
            "posted_at_ts": now
        }
        save_single_post_to_history(history_entry)

    # Tính trung bình thời lượng các nhóm đã đăng
    valid_durations = [r.get("duration_sec", 0.0) for r in GLOBAL_TRACKER["results"] if r.get("duration_sec", 0.0) > 0]
    if valid_durations:
        GLOBAL_TRACKER["avg_group_duration"] = round(sum(valid_durations) / len(valid_durations), 1)

    notify_subscribers()


def update_tracker_result_to_approved(
    group_name: str,
    new_post_url: str,
    post_id: str = "",
    status_label: str = "✅ Đã duyệt (Admin vừa duyệt)",
    clean_group_url: str = "",
    nick_id: str = ""
) -> bool:
    """Tự động đổi trạng thái từ 'Chờ Admin duyệt' sang 'Đã được duyệt' khi Admin vừa duyệt bài, đồng bộ cả tracker và post_history.json"""
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    updated = False

    for r in GLOBAL_TRACKER.get("results", []):
        match_group = (r.get("Tên nhóm") == group_name)
        match_url = clean_group_url and (r.get("clean_group_url") == clean_group_url)
        match_post = (post_id and r.get("post_id") == post_id)
        match_nick = (not nick_id or r.get("nick_id") == nick_id)

        if (match_group or match_url or match_post) and match_nick and r.get("post_type") == "pending":
            r["post_type"] = "approved"
            r["Trạng thái"] = status_label
            r["url"] = new_post_url
            r["Liên kết bài viết"] = new_post_url
            if post_id:
                r["post_id"] = post_id
            r["rechecked_at"] = timestamp
            r["approved_at"] = timestamp
            updated = True
            break

    # Cập nhật vĩnh viễn vào post_history.json
    try:
        if os.path.exists(POST_HISTORY_FILE):
            with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
            hist_changed = False
            for h in history:
                match_h_group = (h.get("group_name") == group_name)
                match_h_url = clean_group_url and (h.get("clean_group_url") == clean_group_url)
                match_h_post = post_id and (h.get("post_id") == post_id or h.get("id") == post_id)
                match_h_nick = (not nick_id or h.get("nick_id") == nick_id)
                if (match_h_group or match_h_url or match_h_post) and match_h_nick and h.get("post_type") == "pending":
                    h["post_type"] = "approved"
                    h["status"] = status_label
                    h["url"] = new_post_url
                    h["rechecked_at"] = timestamp
                    h["approved_at"] = timestamp
                    if post_id:
                        h["post_id"] = post_id
                    hist_changed = True
                    updated = True
                    break
            if hist_changed:
                _write_history_file_atomic(history)
    except Exception as e:
        print(f"Lỗi khi cập nhật post_history.json: {e}")

    if updated:
        notify_subscribers()
    return updated


def update_tracker_result_status(
    group_name: str,
    status_label: str,
    new_post_type: str = "rejected",
    clean_group_url: str = "",
    nick_id: str = "",
    post_id: str = ""
) -> bool:
    """Cập nhật trạng thái bài viết khi bị Admin từ chối (rejected) hoặc hết hạn theo dõi (expired)"""
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    updated = False

    for r in GLOBAL_TRACKER.get("results", []):
        match_group = (r.get("Tên nhóm") == group_name)
        match_url = clean_group_url and (r.get("clean_group_url") == clean_group_url)
        match_post = (post_id and r.get("post_id") == post_id)
        match_nick = (not nick_id or r.get("nick_id") == nick_id)

        if (match_group or match_url or match_post) and match_nick and r.get("post_type") == "pending":
            r["post_type"] = new_post_type
            r["Trạng thái"] = status_label
            r["rechecked_at"] = timestamp
            updated = True
            break

    # Cập nhật vĩnh viễn vào post_history.json
    try:
        if os.path.exists(POST_HISTORY_FILE):
            with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
            hist_changed = False
            for h in history:
                match_h_group = (h.get("group_name") == group_name)
                match_h_url = clean_group_url and (h.get("clean_group_url") == clean_group_url)
                match_h_post = post_id and (h.get("post_id") == post_id or h.get("id") == post_id)
                match_h_nick = (not nick_id or h.get("nick_id") == nick_id)
                if (match_h_group or match_h_url or match_h_post) and match_h_nick and h.get("post_type") == "pending":
                    h["post_type"] = new_post_type
                    h["status"] = status_label
                    h["rechecked_at"] = timestamp
                    hist_changed = True
                    updated = True
                    break
            if hist_changed:
                _write_history_file_atomic(history)
    except Exception as e:
        print(f"Lỗi khi cập nhật post_history.json: {e}")

    if updated:
        notify_subscribers()
    return updated


def get_pending_tracker_results() -> List[dict]:
    """Lấy danh sách các bài viết đang ở trạng thái 'pending' để kiểm tra lại (kết hợp tracker và post_history.json)"""
    results_pending = [r for r in GLOBAL_TRACKER.get("results", []) if r.get("post_type") == "pending"]
    seen_keys = set()
    for r in results_pending:
        seen_keys.add((
            (r.get("nick_id") or "nick1").lower(),
            (r.get("clean_group_url") or r.get("Tên nhóm") or "").strip().lower(),
            r.get("post_id") or ""
        ))

    # Gộp thêm các bài pending trong post_history.json chưa có trong RAM
    try:
        if os.path.exists(POST_HISTORY_FILE):
            with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
            for h in history:
                if h.get("post_type") == "pending":
                    key = (
                        (h.get("nick_id") or "nick1").lower(),
                        (h.get("clean_group_url") or h.get("group_name") or "").strip().lower(),
                        h.get("post_id") or h.get("id") or ""
                    )
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    results_pending.append({
                        "Thời gian": h.get("created_at", ""),
                        "Tên nhóm": h.get("group_name", ""),
                        "clean_group_url": h.get("clean_group_url", ""),
                        "Trạng thái": h.get("status", "Chờ duyệt"),
                        "post_type": "pending",
                        "url": h.get("url", ""),
                        "Liên kết bài viết": h.get("url", ""),
                        "post_id": h.get("post_id") or h.get("id", ""),
                        "Mẫu bài viết": h.get("template_name", ""),
                        "Khu vực": h.get("district", ""),
                        "nick_id": h.get("nick_id", "nick1"),
                        "slot_id": h.get("slot_id", "")
                    })
    except Exception:
        pass
    return results_pending

