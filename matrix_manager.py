"""
Module Ma Trận Tiếp Thị Đa Tài Khoản & Lập Lịch Khung Giờ Vàng (Enterprise Matrix Campaign)

Quy mô & Chiến lược:
1. 4 Khung giờ vàng mỗi ngày:
   - Sáng: 09:00 - 10:30 (30 bài: 10 Q1, 10 Q3, 10 Q10)
   - Trưa: 11:45 - 13:15 (30 bài: 10 Q3, 10 Q10, 10 Q1)
   - Chiều: 15:00 - 16:30 (30 bài: 10 Q10, 10 Q1, 10 Q3)
   - Tối: 19:30 - 21:00 (30 bài: 10 Q1, 10 Q3, 10 Q10)
   => Tổng 1 ngày: 120 bài đăng, tiếp cận hàng triệu thành viên Facebook.
   => Mỗi khung giờ là bộ 3 căn hộ hoàn toàn mới (12 căn hộ/ngày).

2. Phân bổ 3 Nick & Đảo Chéo Quận:
   - Sáng: Nick 1 (Q1) - Nick 2 (Q3) - Nick 3 (Q10)
   - Trưa: Nick 1 (Q3) - Nick 2 (Q10) - Nick 3 (Q1)
   - Chiều: Nick 1 (Q10) - Nick 2 (Q1) - Nick 3 (Q3)
   - Tối: Nick 1 (Q1) - Nick 2 (Q3) - Nick 3 (Q10)
   => Mỗi nick chỉ đăng 10 bài/khung (40 bài/ngày), nằm trong ngưỡng an toàn tuyệt đối của Meta.

3. Kỹ thuật Chống Spam Cuốn Chiếu (Interleaved Execution):
   - Đăng xoay vòng: N1 -> N2 -> N3 -> N1...
   - Tự tạo độ trễ 1-2 phút tự nhiên cho mỗi nick mà không mất thời gian chờ không (zero idle time).
   - Biến thiên ảnh tự động (AI Anti-Fingerprint): Crop 1%, Xóa EXIF, Đổi MD5, Đảo ảnh bìa.
"""

from __future__ import annotations

import datetime
import json
import os
import random
from typing import Dict, List, Optional
from district_helper import is_group_in_district, load_groups_cache

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MATRIX_CONFIG_FILE = os.path.join(BASE_DIR, "matrix_config.json")
TEMPLATES_FILE = os.path.join(BASE_DIR, "templates_config.json")

DEFAULT_SLOTS = [
    {
        "id": "morning",
        "time": "09:00",
        "label": "🌅 Sáng (09:00)",
        "name": "Khung Giờ Vàng Buổi Sáng",
        "enabled": True,
        "rotations": [
            {"district": "Quận 1", "nick_id": "nick1", "template_name": "", "max_groups": 10},
            {"district": "Quận 3", "nick_id": "nick2", "template_name": "", "max_groups": 10},
            {"district": "Quận 10", "nick_id": "nick3", "template_name": "", "max_groups": 10}
        ]
    },
    {
        "id": "noon",
        "time": "11:45",
        "label": "☀️ Trưa (11:45)",
        "name": "Khung Giờ Vàng Buổi Trưa",
        "enabled": True,
        "rotations": [
            {"district": "Quận 3", "nick_id": "nick1", "template_name": "", "max_groups": 10},
            {"district": "Quận 10", "nick_id": "nick2", "template_name": "", "max_groups": 10},
            {"district": "Quận 1", "nick_id": "nick3", "template_name": "", "max_groups": 10}
        ]
    },
    {
        "id": "afternoon",
        "time": "15:00",
        "label": "☕ Chiều (15:00)",
        "name": "Khung Giờ Vàng Buổi Chiều",
        "enabled": True,
        "rotations": [
            {"district": "Quận 10", "nick_id": "nick1", "template_name": "", "max_groups": 10},
            {"district": "Quận 1", "nick_id": "nick2", "template_name": "", "max_groups": 10},
            {"district": "Quận 3", "nick_id": "nick3", "template_name": "", "max_groups": 10}
        ]
    },
    {
        "id": "evening",
        "time": "19:30",
        "label": "🌙 Tối (19:30)",
        "name": "Khung Giờ Vàng Buổi Tối",
        "enabled": True,
        "rotations": [
            {"district": "Quận 1", "nick_id": "nick1", "template_name": "", "max_groups": 10},
            {"district": "Quận 3", "nick_id": "nick2", "template_name": "", "max_groups": 10},
            {"district": "Quận 10", "nick_id": "nick3", "template_name": "", "max_groups": 10}
        ]
    }
]


def load_saved_template_names() -> List[str]:
    """Lấy danh sách tên mẫu hiện có trên máy"""
    if os.path.exists(TEMPLATES_FILE):
        try:
            with open(TEMPLATES_FILE, "r", encoding="utf-8") as f:
                templates = json.load(f)
                return [t.get("name", "").strip() for t in templates if t.get("name")]
        except Exception:
            pass
    return []


def auto_assign_default_templates(slots: List[dict]) -> List[dict]:
    """Gợi ý gắn mẫu phù hợp với quận nếu slot chưa được gắn mẫu"""
    tpls = load_saved_template_names()
    if not tpls:
        return slots

    def find_best_tpl(district: str) -> str:
        d_clean = district.lower().replace("quận ", "q")
        for t in tpls:
            t_low = t.lower()
            if district.lower() in t_low or d_clean in t_low:
                return t
        return tpls[0] if tpls else ""

    for slot in slots:
        for rot in slot.get("rotations", []):
            if not rot.get("template_name"):
                rot["template_name"] = find_best_tpl(rot.get("district", "Quận 1"))
    return slots


def load_matrix_config() -> dict:
    """Tải cấu hình ma trận từ matrix_config.json"""
    default_config = {
        "is_active": False,
        "auto_cron_enabled": False,
        "enable_anti_fingerprint": True,
        "enable_backup_nick_fallback": False,
        "delay_interleaved_min": 25,
        "delay_interleaved_max": 45,
        "max_posts_per_day_per_nick": 12,
        "min_post_gap_seconds": 150,
        "target_groups_per_district": 10,
        "slots": DEFAULT_SLOTS
    }

    if os.path.exists(MATRIX_CONFIG_FILE):
        try:
            with open(MATRIX_CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                # Gộp default keys
                for k, v in default_config.items():
                    if k not in saved:
                        saved[k] = v
                # Đảm bảo các slot có đủ mẫu gợi ý
                saved["slots"] = auto_assign_default_templates(saved.get("slots", DEFAULT_SLOTS))
                return saved
        except Exception:
            pass

    default_config["slots"] = auto_assign_default_templates(DEFAULT_SLOTS)
    save_matrix_config(default_config)
    return default_config


def save_matrix_config(cfg: dict):
    """Lưu cấu hình ma trận vào matrix_config.json"""
    try:
        # Đồng bộ hóa label với time nếu time thay đổi
        if "slots" in cfg and isinstance(cfg["slots"], list):
            for s in cfg["slots"]:
                t = s.get("time", "").strip()
                lbl = s.get("label", "").strip()
                if "undefined" in lbl:
                    lbl = lbl.replace("undefined", "").strip()
                if t and "(" in lbl:
                    prefix = lbl.split("(")[0].strip() or "⏰ Khung"
                    s["label"] = f"{prefix} ({t})"
                elif t and not lbl:
                    s["label"] = f"⏰ Khung ({t})"

        with open(MATRIX_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Lỗi khi lưu matrix_config.json: {e}")


def reset_matrix_to_defaults() -> dict:
    """Khôi phục ma trận về 4 khung giờ vàng chuẩn"""
    cfg = {
        "is_active": False,
        "auto_cron_enabled": False,
        "enable_anti_fingerprint": True,
        "enable_backup_nick_fallback": False,
        "delay_interleaved_min": 25,
        "delay_interleaved_max": 45,
        "max_posts_per_day_per_nick": 12,
        "min_post_gap_seconds": 150,
        "target_groups_per_district": 10,
        "slots": auto_assign_default_templates(DEFAULT_SLOTS)
    }
    save_matrix_config(cfg)
    return cfg


def get_slot_by_id(slot_id: str) -> Optional[dict]:
    """Lấy thông tin một slot theo ID ('morning', 'noon', 'afternoon', 'evening')"""
    cfg = load_matrix_config()
    for s in cfg.get("slots", []):
        if s.get("id") == slot_id:
            return s
    return None


def calculate_next_matrix_slot() -> dict:
    """Xác định khung giờ chạy tiếp theo trong ngày theo giờ hiện tại"""
    cfg = load_matrix_config()
    slots = cfg.get("slots", DEFAULT_SLOTS)
    now = datetime.datetime.now()
    current_minutes = now.hour * 60 + now.minute

    # Sắp xếp các slot theo thời gian trong ngày
    parsed_slots = []
    for s in slots:
        if not s.get("enabled", True):
            continue
        try:
            h, m = map(int, s.get("time", "09:00").split(":"))
            slot_min = h * 60 + m
            parsed_slots.append((slot_min, s))
        except Exception:
            pass

    parsed_slots.sort(key=lambda x: x[0])

    if not parsed_slots:
        return {"next_slot": None, "label": "Chưa kích hoạt khung giờ nào", "time": ""}

    # Tìm slot sắp diễn ra trong ngày
    for slot_min, slot in parsed_slots:
        if slot_min > current_minutes:
            diff = slot_min - current_minutes
            hours_left = diff // 60
            mins_left = diff % 60
            return {
                "next_slot": slot,
                "label": slot.get("label", ""),
                "time": slot.get("time", ""),
                "countdown_text": f"Sau {hours_left}h {mins_left}m ({slot.get('time')})"
            }

    # Nếu đã qua hết các slot trong ngày -> Slot đầu tiên của ngày mai
    first_slot_min, first_slot = parsed_slots[0]
    diff = (24 * 60 - current_minutes) + first_slot_min
    hours_left = diff // 60
    mins_left = diff % 60
    return {
        "next_slot": first_slot,
        "label": first_slot.get("label", ""),
        "time": first_slot.get("time", ""),
        "countdown_text": f"Sáng mai lúc {first_slot.get('time')} (còn {hours_left}h {mins_left}m)"
    }


def build_slot_interleaved_plan(slot_id: str) -> List[dict]:
    """
    Xây dựng kế hoạch đăng bài Cuốn Chiếu (Interleaved) cho một khung giờ:
    - 3 Nick chạy luân phiên: N1 -> N2 -> N3 -> N1...
    - Mỗi nick phụ trách 1 quận riêng biệt (Top 10 nhóm đông thành viên nhất).
    - Tạo danh sách 30 bài đăng xen kẽ hoàn hảo.
    """
    slot = get_slot_by_id(slot_id)
    if not slot:
        return []

    groups = load_groups_cache()
    rotations = slot.get("rotations", [])

    # Chuẩn bị danh sách nhóm cho từng nhánh (quận)
    branch_candidates = []
    for rot in rotations:
        dist = rot.get("district", "")
        nick_id = rot.get("nick_id", "nick1")
        tpl_name = rot.get("template_name", "")
        max_g = int(rot.get("max_groups", 10))

        # Lọc các nhóm thuộc quận này, ưu tiên thành viên đông nhất
        matched = [g for g in groups if is_group_in_district(g.get("name", ""), dist)]
        matched.sort(key=lambda x: x.get("members_count", 0), reverse=True)

        # Giới hạn số nhóm tối đa cho quận này (mặc định 10 nhóm), sau đó xáo trộn tự nhiên
        # để mỗi lần chạy không lặp y chang thứ tự Top 1 -> Top 10 cứng nhắc.
        selected_groups = list(matched[:max_g])
        random.shuffle(selected_groups)

        branch_candidates.append({
            "district": dist,
            "nick_id": nick_id,
            "template_name": tpl_name,
            "groups": selected_groups
        })

    # Đan xen tự nhiên giữa các nhánh: giữ luân phiên theo vòng nhưng xáo nhẹ thứ tự nhánh
    # trong từng vòng để nhịp giữa N1/N2/N3 không rập khuôn tuyệt đối.
    execution_plan = []
    max_len = max((len(b["groups"]) for b in branch_candidates), default=0)

    for round_idx in range(max_len):
        round_branches = list(enumerate(branch_candidates))
        if len(round_branches) > 1 and round_idx > 0:
            random.shuffle(round_branches)
        for b_idx, branch in round_branches:
            if round_idx < len(branch["groups"]):
                grp = branch["groups"][round_idx]
                execution_plan.append({
                    "round": round_idx + 1,
                    "branch_index": b_idx,
                    "district": branch["district"],
                    "nick_id": branch["nick_id"],
                    "template_name": branch["template_name"],
                    "group_name": grp.get("name", ""),
                    "group_url": grp.get("url", ""),
                    "group_members": grp.get("members_text", ""),
                    "group_fb_id": grp.get("fb_id", "")
                })

    return execution_plan
