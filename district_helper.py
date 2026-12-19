"""
Module Nhận diện & Lọc Nhóm theo Quận / Khu vực cho Căn Hộ Dịch Vụ (CHDV)
Kèm Quản lý Cấu hình & Tài khoản đăng nhập tự động Tyrahome
"""

from __future__ import annotations

import json
import os
import random
import re
from typing import Dict, List, Optional, Set, Tuple

DISTRICT_KEYWORDS: Dict[str, List[str]] = {
    "Quận 1": [
        r"\bq1\b", r"\bq\.1\b", r"\bquan\s*1\b", r"\bquận\s*1\b", r"quan1", r"\bd1\b", r"\bdistrict\s*1\b",
        r"q-1", r"q_1", r"quan-1", r"\btân định\b", r"\btan dinh\b", r"tandinh", r"\bđa kao\b",
        r"\bda kao\b", r"\bbến nghé\b", r"\bben nghe\b", r"\bbến thành\b", r"\bben thanh\b", r"\bcầu kiệu\b"
    ],
    "Quận 3": [
        r"\bq3\b", r"\bq\.3\b", r"\bquan\s*3\b", r"\bquận\s*3\b", r"quan3", r"\bd3\b", r"\bdistrict\s*3\b",
        r"q-3", r"q_3", r"quan-3"
    ],
    "Bình Thạnh": [
        r"\bbình thạnh\b", r"\bbinh thanh\b", r"binhthanh", r"\bhàng xanh\b", r"\bhang xanh\b",
        r"\bthanh đa\b", r"\bthanh da\b", r"\bbạch đằng\b"
    ],
    "Phú Nhuận": [
        r"\bphú nhuận\b", r"\bphu nhuan\b", r"phunhuan", r"\bpn\b", r"\bphan xích long\b", r"phanxichlong"
    ],
    "Quận 4": [
        r"\bq4\b", r"\bq\.4\b", r"\bquan\s*4\b", r"\bquận\s*4\b", r"quan4", r"\bd4\b", r"\bdistrict\s*4\b"
    ],
    "Quận 7": [
        r"\bq7\b", r"\bq\.7\b", r"\bquan\s*7\b", r"\bquận\s*7\b", r"quan7", r"\bd7\b", r"\bdistrict\s*7\b",
        r"\bphú mỹ hưng\b", r"\bphu my hung\b", r"phumyhung", r"\bsunrise city\b", r"\bhim lam\b"
    ],
    "Nhà Bè": [
        r"\bnhà bè\b", r"\bnha be\b", r"nhabe"
    ],
    "Quận 10": [
        r"\bq10\b", r"\bq\.10\b", r"\bquan\s*10\b", r"\bquận\s*10\b", r"quan10", r"\bd10\b", r"\bdistrict\s*10\b",
        r"q-10", r"q_10", r"quan-10"
    ],
    "Tân Bình": [
        r"\btân bình\b", r"\btan binh\b", r"tanbinh", r"\bsân bay\b", r"\bsan bay\b", r"\bcộng hòa\b"
    ],
    "Tân Phú": [
        r"\btân phú\b", r"\btan phu\b", r"tanphu"
    ],
    "Gò Vấp": [
        r"\bgò vấp\b", r"\bgo vap\b", r"govap", r"\bquang trung\b"
    ],
    "TP. Thủ Đức (Q2, Q9, TĐ)": [
        r"\bthủ đức\b", r"\bthu duc\b", r"thuduc", r"\bq2\b", r"\bq\.2\b", r"\bquan\s*2\b", r"\bquận\s*2\b",
        r"quan2", r"\bd2\b", r"\bthảo điền\b", r"\bthao dien\b", r"thaodien", r"\ban phú\b", r"\ban phu\b",
        r"\bq9\b", r"\bq\.9\b", r"\bquan\s*9\b", r"\bquận\s*9\b", r"quan9", r"\bd9\b"
    ],
    "Quận 8": [
        r"\bq8\b", r"\bq\.8\b", r"\bquan\s*8\b", r"\bquận\s*8\b", r"quan8"
    ],
    "Quận 5": [
        r"\bq5\b", r"\bq\.5\b", r"\bquan\s*5\b", r"\bquận\s*5\b", r"quan5", r"\bchợ lớn\b"
    ],
    "Quận 6": [
        r"\bq6\b", r"\bq\.6\b", r"\bquan\s*6\b", r"\bquận\s*6\b", r"quan6"
    ],
    "Quận 11": [
        r"\bq11\b", r"\bq\.11\b", r"\bquan\s*11\b", r"\bquận\s*11\b", r"quan11"
    ],
    "Quận 12": [
        r"\bq12\b", r"\bq\.12\b", r"\bquan\s*12\b", r"\bquận\s*12\b", r"quan12"
    ],
    "Bình Tân": [
        r"\bbình tân\b", r"\bbinh tan\b", r"binhtan"
    ]
}

GENERAL_KEYWORDS: List[str] = [
    r"\bho chi minh\b", r"\bhồ chí minh\b", r"\bhcmc\b", r"\bhcm\b",
    r"\bsài gòn\b", r"\bsaigon\b", r"\bexpat\b", r"\bexpats\b", r"\btoàn thành phố\b"
]

NON_RENTAL_LABEL = "Không phải nhóm cho thuê phòng"

RENTAL_GROUP_KEYWORDS: List[str] = [
    r"phòng\s*trọ", r"phong\s*tro", r"thuê\s*phòng", r"thue\s*phong",
    r"cho\s*thuê", r"cho\s*thue", r"căn\s*hộ", r"can\s*ho", r"\bchdv\b",
    r"chung\s*cư", r"chung\s*cu", r"nhà\s*trọ", r"nha\s*tro",
    r"nhà\s*nguyên\s*căn", r"nha\s*nguyen\s*can", r"ở\s*ghép", r"o\s*ghep",
    r"ký\s*túc\s*xá", r"ky\s*tuc\s*xa", r"\bktx\b", r"sleepbox",
    r"homestay", r"\bstudio\b", r"\bduplex\b", r"mini\s*house", r"apartment",
    r"for\s*rent", r"\brent\b", r"tìm\s*trọ", r"tim\s*tro",
    r"tìm\s*phòng", r"tim\s*phong", r"sang\s*phòng", r"nhượng\s*phòng",
    r"nguyên\s*căn", r"nguyen\s*can", r"mặt\s*bằng", r"mat\s*bang",
    r"bất\s*động\s*sản", r"bat\s*dong\s*san", r"\bbđs\b", r"nhà\s*đất"
]

NON_RENTAL_EXCLUDE_KEYWORDS: List[str] = [
    r"việc\s*làm", r"viec\s*lam", r"tuyển\s*dụng", r"tuyen\s*dung",
    r"tìm\s*việc", r"shipper", r"thanh\s*lý\s*đồ", r"đồ\s*cũ", r"chợ\s*tốt",
    r"ăn\s*vặt", r"ẩm\s*thực", r"review\s*đồ\s*ăn", r"quán\s*ngon",
    r"xe\s*máy", r"ô\s*tô", r"mua\s*bán\s*xe", r"\bgame\b", r"liên\s*quân",
    r"\bpubg\b", r"free\s*fire", r"tâm\s*sự", r"hẹn\s*hò", r"kết\s*bạn",
    r"đồng\s*hương", r"bóng\s*đá", r"câu\s*cá", r"thú\s*cưng", r"mẹ\s*và\s*bé",
    r"làm\s*đẹp", r"mỹ\s*phẩm", r"quần\s*áo", r"thời\s*trang", r"điện\s*thoại",
    r"\blaptop\b", r"tài\s*liệu", r"học\s*tiếng\s*anh"
]

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
GROUPS_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "groups_config.json")


def load_app_config() -> dict:
    """Đọc cấu hình chung và tài khoản Tyrahome lưu trên máy"""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_app_config(cfg: dict):
    """Lưu cấu hình chung và tài khoản Tyrahome vào file máy Mac"""
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Lỗi khi lưu config.json: {e}")


def is_group_in_district(group_name: str, district: str) -> bool:
    """Kiểm tra xem tên nhóm có thuộc một quận cụ thể hay không"""
    patterns = DISTRICT_KEYWORDS.get(district, [])
    clean_name = group_name.lower()
    for pat in patterns:
        if re.search(pat, clean_name):
            return True
    return False


def identify_districts(group_name: str, url: str = "", description: str = "") -> List[str]:
    combined = f"{group_name} {url} {description}".lower()
    matched = []

    for district, patterns in DISTRICT_KEYWORDS.items():
        for pat in patterns:
            if re.search(pat, combined):
                matched.append(district)
                break

    if "Quận 10" in matched and "Quận 1" in matched:
        if not re.search(r"(?:quận|quan|q\.?|d)\s*1(?!\d)", combined):
            matched.remove("Quận 1")

    if not matched:
        for pat in GENERAL_KEYWORDS:
            if re.search(pat, combined):
                matched.append("Nhóm chung TP.HCM")
                break

    if "Quận 10" in matched and "Quận 1" in matched:
        if not re.search(r"(?:quận|quan|q\.?|d)\s*1(?!\d)", combined):
            matched.remove("Quận 1")

    if not matched:
        matched.append("Chưa phân loại (Khác)")

    return matched


def is_rental_room_group(
    group_name: str,
    url: str = "",
    known_rental_urls: Optional[Set[str]] = None,
) -> bool:
    """Xác định nhóm có phải nhóm cho thuê phòng/trọ/căn hộ hay không."""
    combined = f"{group_name or ''} {url or ''}".lower()
    for pat in RENTAL_GROUP_KEYWORDS:
        if re.search(pat, combined):
            return True
    for pat in NON_RENTAL_EXCLUDE_KEYWORDS:
        if re.search(pat, combined):
            return False
    clean_url = (url or "").rstrip("/").lower()
    if known_rental_urls and clean_url in known_rental_urls:
        return True
    return False


def classify_group_for_master(
    group_name: str,
    url: str = "",
    known_rental_urls: Optional[Set[str]] = None,
) -> dict:
    """Phân loại 1 nhóm thành từng quận (nếu cho thuê phòng) hoặc nhóm không phải cho thuê phòng."""
    is_rental = is_rental_room_group(group_name, url, known_rental_urls=known_rental_urls)
    if not is_rental:
        return {"is_rental": False, "districts": [NON_RENTAL_LABEL]}
    return {"is_rental": True, "districts": identify_districts(group_name, url)}


def is_group_suitable(
    group_name: str,
    target_districts: List[str],
    allow_general: bool = True,
    is_mandatory: bool = False,
    mandatory_always: bool = True
) -> Tuple[bool, str]:
    if not is_rental_room_group(group_name) and not is_mandatory:
        return False, NON_RENTAL_LABEL

    if is_mandatory and mandatory_always:
        return True, "Nhóm bắt buộc của Team (KPI cứng)"

    detected_districts = identify_districts(group_name)
    if NON_RENTAL_LABEL in detected_districts:
        return False, NON_RENTAL_LABEL

    if "Nhóm chung TP.HCM" in detected_districts:
        if allow_general:
            return True, "Nhóm chung toàn TP.HCM (Chấp nhận mọi quận)"
        else:
            return False, "Bỏ qua nhóm chung TP.HCM theo cài đặt"

    for d in target_districts:
        if d in detected_districts:
            return True, f"Khớp khu vực: {d}"

    return False, f"Không thuộc quận mục tiêu (Nhóm: {', '.join(detected_districts)})"


def load_groups_cache() -> List[dict]:
    if os.path.exists(GROUPS_CACHE_FILE):
        try:
            with open(GROUPS_CACHE_FILE, "r", encoding="utf-8") as f:
                groups = json.load(f)
                groups.sort(key=lambda x: x.get("members_count", 0), reverse=True)
                return groups
        except Exception:
            return []
    return []


def save_groups_cache(groups_list: List[dict]):
    try:
        groups_list.sort(key=lambda x: x.get("members_count", 0), reverse=True)
        for rank, g in enumerate(groups_list):
            g["rank"] = rank + 1
        with open(GROUPS_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(groups_list, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Lỗi khi lưu groups_config.json: {e}")


def update_group_district_in_cache(url: str, district: str) -> List[dict]:
    """Cập nhật quận thủ công cho một nhóm trong bộ nhớ đệm"""
    groups = load_groups_cache()
    clean_target = url.rstrip("/").lower()
    for g in groups:
        g_url = (g.get("url") or "").rstrip("/").lower()
        if g_url == clean_target or clean_target in g_url or (g.get("name") and g["name"].lower() == clean_target):
            g["districts"] = [district]
            g["is_rental"] = (district != NON_RENTAL_LABEL)
            g["manual_override"] = True
            break
    save_groups_cache(groups)
    # Đồng bộ lại danh sách chuẩn cho các nick phụ nếu đang dùng Nick chính làm chuẩn
    try:
        from multi_account_manager import save_account_joined_groups
        rental_master = [
            {
                "name": g.get("name", ""),
                "url": g.get("url", ""),
                "group_id": (g.get("url", "").rstrip("/").split("/groups/")[-1] if "/groups/" in g.get("url", "") else ""),
            }
            for g in groups
            if g.get("is_rental", True) and NON_RENTAL_LABEL not in g.get("districts", [])
        ]
        if rental_master:
            save_account_joined_groups(rental_master, account_id="nick1")
    except Exception:
        pass
    return groups


def build_and_save_master_groups_from_nick1(scraped_groups: List[dict]) -> dict:
    """
    Lấy toàn bộ nhóm Acc chính (nick1) đã tham gia làm danh sách chuẩn cho toàn hệ thống:
    - Bảo toàn metadata cũ (members_count, members_text, is_mandatory, manual_override).
    - Tự động phân loại theo từng quận hoặc 'Không phải nhóm cho thuê phòng'.
    - Lưu groups_config.json (toàn bộ) và nick1_groups.json (chỉ các nhóm cho thuê phòng để nick phụ tham gia).
    """
    existing = load_groups_cache()
    existing_by_url: Dict[str, dict] = {}
    known_rental_urls: Set[str] = set()
    for eg in existing:
        u = (eg.get("url") or "").rstrip("/").lower()
        if not u:
            continue
        existing_by_url[u] = eg
        eg_dists = eg.get("districts") or []
        if eg.get("is_rental", True) and NON_RENTAL_LABEL not in eg_dists:
            known_rental_urls.add(u)

    master_groups: List[dict] = []
    seen_urls: Set[str] = set()
    for sg in scraped_groups or []:
        raw_url = (sg.get("url") or "").strip().rstrip("/")
        if not raw_url:
            continue
        key_url = raw_url.lower()
        if key_url in seen_urls:
            continue
        seen_urls.add(key_url)

        old = existing_by_url.get(key_url, {})
        name = (sg.get("name") or old.get("name") or f"Nhóm {sg.get('group_id', '')}").strip()
        if old.get("manual_override") and old.get("districts"):
            districts = list(old.get("districts") or [])
            is_rental = bool(old.get("is_rental", NON_RENTAL_LABEL not in districts))
        else:
            cls = classify_group_for_master(name, raw_url, known_rental_urls=known_rental_urls)
            districts = cls["districts"]
            is_rental = cls["is_rental"]

        members_count = int(sg.get("members_count") or old.get("members_count") or 0)
        members_text = sg.get("members_text") or old.get("members_text") or "Chưa rõ"
        if members_count > 0 and (not members_text or members_text == "Chưa rõ"):
            members_text = f"{members_count / 1000:.1f}K TV".replace(".0K", "K") if members_count >= 1000 else f"{members_count} TV"

        master_groups.append({
            "index": len(master_groups) + 1,
            "name": name,
            "url": raw_url,
            "districts": districts,
            "is_rental": is_rental,
            "is_mandatory": bool(old.get("is_mandatory", False)),
            "is_master_nick1": True,
            "manual_override": bool(old.get("manual_override", False)),
            "members_count": members_count,
            "members_text": members_text,
            "join_status": "Đã là thành viên",
        })

    master_groups.sort(key=lambda x: (x.get("members_count", 0), 1 if x.get("is_rental") else 0), reverse=True)
    for idx, g in enumerate(master_groups):
        g["rank"] = idx + 1
        g["index"] = idx + 1

    save_groups_cache(master_groups)

    # Lưu riêng các nhóm cho thuê phòng làm danh sách chuẩn để các nick phụ tham gia theo
    rental_groups = [g for g in master_groups if g.get("is_rental", True) and NON_RENTAL_LABEL not in g.get("districts", [])]
    non_rental_groups = [g for g in master_groups if not g.get("is_rental", True) or NON_RENTAL_LABEL in g.get("districts", [])]

    try:
        from multi_account_manager import save_account_joined_groups
        nick1_payload = [
            {
                "name": g["name"],
                "url": g["url"],
                "group_id": g["url"].rstrip("/").split("/groups/")[-1] if "/groups/" in g["url"] else "",
            }
            for g in rental_groups
        ]
        save_account_joined_groups(nick1_payload, account_id="nick1")
    except Exception as e:
        print(f"Lỗi đồng bộ nick1_groups từ master scan: {e}")

    districts_summary: Dict[str, int] = {}
    for g in rental_groups:
        g_dists = g.get("districts") or ["Chưa phân loại (Khác)"]
        for d in g_dists:
            districts_summary[d] = districts_summary.get(d, 0) + 1

    return {
        "groups": master_groups,
        "total": len(master_groups),
        "rental_count": len(rental_groups),
        "non_rental_count": len(non_rental_groups),
        "districts_summary": districts_summary,
    }


TEMPLATES_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates_config.json")

def normalize_search_key(s: str) -> str:
    """Chuẩn hóa chuỗi tìm kiếm: không dấu, viết thường, chuẩn hóa q1/q.1 -> quan1"""
    if not s:
        return ""
    import unicodedata
    s1 = unicodedata.normalize('NFD', s.lower())
    s2 = ''.join(c for c in s1 if unicodedata.category(c) != 'Mn')
    s2 = re.sub(r'\bq([0-9]+)\b', r'quan\1', s2)
    s2 = re.sub(r'q\.?\s*([0-9]+)', r'quan\1', s2)
    return re.sub(r'[^a-z0-9]', '', s2)


def find_canonical_template(template_name: str) -> Optional[dict]:
    """Tìm mẫu bài viết chuẩn xác bằng cơ chế so khớp đa tầng thông minh (chính xác -> không dấu -> chứa từ khóa)"""
    if not os.path.exists(TEMPLATES_CONFIG_FILE) or not template_name:
        return None
    try:
        with open(TEMPLATES_CONFIG_FILE, "r", encoding="utf-8") as f:
            templates = json.load(f)
        
        target = template_name.strip()
        target_lower = target.lower()
        target_norm = normalize_search_key(target)

        # 1. So khớp chính xác 100%
        for t in templates:
            t_name = t.get("name", "").strip()
            if t_name == target:
                return t

        # 2. So khớp không phân biệt hoa thường
        for t in templates:
            t_name = t.get("name", "").strip()
            if t_name.lower() == target_lower:
                return t

        # 3. So khớp không dấu và bỏ ký tự đặc biệt
        for t in templates:
            t_name = t.get("name", "").strip()
            if normalize_search_key(t_name) == target_norm:
                return t

        # 4. So khớp chứa một phần (tên dài chứa tên ngắn)
        for t in templates:
            t_name = t.get("name", "").strip()
            t_norm = normalize_search_key(t_name)
            if (target_norm in t_norm) or (t_norm in target_norm):
                return t
    except Exception as e:
        print(f"Lỗi find_canonical_template: {e}")
    return None


def get_template_clean_content(template_name: str, variant_index: Optional[int] = None) -> str:
    """Trích xuất phần nội dung mô tả bài viết từ mẫu (ưu tiên các biến thể spin AI nếu có)"""
    canonical = find_canonical_template(template_name)
    if not canonical:
        return ""
    try:
        # 1. Ưu tiên biến thể spin AI (xoay vòng hoặc ngẫu nhiên)
        spin_variants = canonical.get("spin_variants") or []
        if spin_variants and len(spin_variants) > 0:
            if variant_index is not None:
                chosen = spin_variants[variant_index % len(spin_variants)]
            else:
                chosen = random.choice(spin_variants)
            if chosen and len(chosen.strip()) > 20:
                return chosen.strip()

        # 2. Nội dung gốc (full_text hoặc content)
        full_text = canonical.get("full_text") or canonical.get("content") or ""
        lines = full_text.splitlines()
        clean_lines = []
        t_name = canonical.get("name", "").strip().lower()
        for l in lines:
            s = l.strip()
            if not s:
                clean_lines.append("")
                continue
            if s.lower() == t_name:
                continue
            if "biến thể" in s.lower() and ("ảnh" in s.lower() or "của tôi" in s.lower()):
                continue
            clean_lines.append(l)
        res = "\n".join(clean_lines).strip()
        if len(res) > 20:
            return res
        return full_text.strip()
    except Exception as e:
        print(f"Lỗi đọc template_clean_content: {e}")
    return ""


TEMPLATE_IMAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template_images")
os.makedirs(TEMPLATE_IMAGES_DIR, exist_ok=True)


def get_template_folder(template_name: str) -> str:
    import hashlib
    canonical = find_canonical_template(template_name)
    target_name = canonical.get("name") if canonical else template_name

    clean_name = (target_name or "default").strip()
    h = hashlib.md5(clean_name.encode("utf-8")).hexdigest()[:12]
    clean_prefix = "".join([c if c.isalnum() else "_" for c in clean_name[:20]]).strip("_") or "tpl"
    folder_name = f"{clean_prefix}_{h}"
    folder_path = os.path.join(TEMPLATE_IMAGES_DIR, folder_name)

    # Nếu folder trực tiếp tồn tại và có file ảnh, trả về ngay
    if os.path.exists(folder_path):
        f_list = [f for f in os.listdir(folder_path) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
        if f_list:
            return folder_path

    # Fallback quét qua các folder hiện có trong TEMPLATE_IMAGES_DIR
    target_norm = normalize_search_key(clean_name)
    if os.path.exists(TEMPLATE_IMAGES_DIR):
        for existing in os.listdir(TEMPLATE_IMAGES_DIR):
            fpath = os.path.join(TEMPLATE_IMAGES_DIR, existing)
            if os.path.isdir(fpath):
                f_norm = normalize_search_key(existing)
                if (target_norm and target_norm in f_norm) or (f_norm and f_norm in target_norm):
                    f_list = [f for f in os.listdir(fpath) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
                    if f_list:
                        return fpath

    os.makedirs(folder_path, exist_ok=True)
    return folder_path


def get_photo_tier(filename: str) -> str:
    fn = filename.lower()
    if fn.startswith(("t1_", "tier1_")):
        return "tier1"
    elif fn.startswith(("t3_", "tier3_")):
        return "tier3"
    else:
        return "tier2"


def get_tier_label(tier: str) -> str:
    labels = {
        "tier1": "⭐ Ảnh Đẹp / Bìa",
        "tier2": "📸 Ảnh Chi Tiết",
        "tier3": "🚿 Ảnh WC / Tiện Ích"
    }
    return labels.get(tier, "📸 Ảnh Chi Tiết")


def list_template_photos(template_name: str) -> List[dict]:
    folder = get_template_folder(template_name)
    folder_basename = os.path.basename(folder)
    tier1_photos = []
    tier2_photos = []
    tier3_photos = []
    if os.path.exists(folder):
        for fname in sorted(os.listdir(folder)):
            if fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                fpath = os.path.join(folder, fname)
                t = get_photo_tier(fname)
                item = {
                    "filename": fname,
                    "filepath": fpath,
                    "url": f"/api/template-photo/{folder_basename}/{fname}",
                    "size": os.path.getsize(fpath),
                    "tier": t,
                    "tier_label": get_tier_label(t)
                }
                if t == "tier1":
                    tier1_photos.append(item)
                elif t == "tier3":
                    tier3_photos.append(item)
                else:
                    tier2_photos.append(item)
    return tier1_photos + tier2_photos + tier3_photos


def parse_member_count(text: str) -> Tuple[int, str]:
    """Phân tích chuỗi số lượng thành viên nhóm Facebook thành số nguyên và chuỗi định dạng gọn"""
    if not text:
        return 0, "Chưa rõ"
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([KkMm]?)\s*(?:thành viên|members?)", text, re.IGNORECASE)
    if not m:
        return 0, "Chưa rõ"
    num_str, unit = m.group(1), m.group(2).upper()
    if unit in ["K", "M"]:
        clean_num = num_str.replace(",", ".")
        try:
            val = float(clean_num)
            if unit == "K":
                val *= 1000
            elif unit == "M":
                val *= 1000000
            display = f"{num_str}{unit} TV"
            return int(val), display
        except Exception:
            return 0, text
    else:
        clean_num = num_str.replace(".", "").replace(",", "")
        try:
            val = int(clean_num)
            if val >= 1000:
                display = f"{val/1000:.1f}K TV".replace(".0K", "K")
            else:
                display = f"{val} TV"
            return val, display
        except Exception:
            return 0, text


def get_totp_code(secret: str) -> str:
    """Tạo mã xác thực 2 bước (TOTP 6 số - RFC 6238) từ Base32 Secret Key"""
    if not secret:
        return ""
    try:
        import base64
        import hashlib
        import hmac
        import struct
        import time

        clean_secret = secret.replace(" ", "").replace("-", "").strip().upper()
        missing_padding = len(clean_secret) % 8
        if missing_padding:
            clean_secret += "=" * (8 - missing_padding)

        key = base64.b32decode(clean_secret, casefold=True)
        counter = int(time.time() // 30)
        counter_bytes = struct.pack(">Q", counter)
        mac = hmac.new(key, counter_bytes, hashlib.sha1).digest()
        offset = mac[-1] & 0x0F
        code_int = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
        return str(code_int % 1000000).zfill(6)
    except Exception as e:
        print(f"Lỗi khi tạo mã TOTP: {e}")
        return ""


