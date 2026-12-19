"""
Posting Guard - Bao ve tai khoan khoi thiet bi bi Facebook danh dau spam.

Ba co che bao ve:

1. GIOI HAN BAI/NGAY (mien cap do)
   Facebook cho phep mot tai khoan post trong gioi han nhat dinh. Post qua
   nhieu se bien thanh "posting behavior anomaly" -> checkpoint.

2. PHAT HIEN NHIP POST MACHINE-LIKE
   Chung ta da bi Facebook phat hien vi 17 bai duoc dang trong 30 phut voi
   khoang cach chinh xac 1.6-2.1 phut/lan. Ban nay can nghien de quy tac
   (giua cac dot ngan cach gan nhao). Guard nay do do lech thoi gian giua cac
   lan post va canh bao khi nhip qua quay.

3. HANH DONG KHI BI CHECKPOINT
   Khi mot tai khoan bi Facebook yeu cau xac minh, dung ngay, khong thu
   lai lien tuc (se lam checkpoint nang hon).
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
POST_HISTORY_FILE = os.path.join(BASE_DIR, "post_history.json")

# Gioi han mac dinh moi tai khoan
DEFAULT_MAX_POSTS_PER_DAY = 12

# Khoang cach toi thieu giua 2 lan post cung mot tai khoan (giay)
MIN_GAP_SECONDS = 150

# Neu 5 lan post lien tiep co lech chuan < nguong -> canh bao "nhip may"
RHYTHM_WINDOW = 5
RHYTHM_STD_THRESHOLD = 35.0


def _load_history() -> List[dict]:
    if not os.path.exists(POST_HISTORY_FILE):
        return []
    try:
        with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _today_key(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def count_posts_today(nick_id: str) -> int:
    """Dem so bai da dang hom nay cua 1 tai khoan."""
    today = _today_key(datetime.datetime.now().timestamp())
    n = 0
    for h in _load_history():
        if h.get("nick_id") != nick_id:
            continue
        ts = h.get("posted_at_ts")
        if not ts:
            created = h.get("created_at", "")
            if created.startswith(today):
                n += 1
            continue
        if _today_key(float(ts)) == today:
            n += 1
    return n


def get_post_timestamps(nick_id: str, limit: int = 20) -> List[float]:
    """Lay danh sach timestamp (moi nhat truoc) cua cac bai da dang."""
    out = []
    for h in _load_history():
        if h.get("nick_id") != nick_id:
            continue
        ts = h.get("posted_at_ts")
        if ts:
            out.append(float(ts))
    out.sort(reverse=True)
    return out[:limit]


def analyze_rhythm(nick_id: str) -> Dict:
    """
    Phan tich nhip post gan nhat cua 1 tai khoan.

    Tra ve:
      gaps            : list khoang cach (giay) giua cac lan post lien tiep
      std             : do lech chuan cua cac khoang cach
      is_machine_like : bool (nhip qua quay)
      sample_size     : int
    """
    ts = get_post_timestamps(nick_id, limit=RHYTHM_WINDOW + 1)
    gaps: List[float] = []
    for i in range(len(ts) - 1):
        gaps.append(ts[i] - ts[i + 1])

    if len(gaps) < 2:
        return {"gaps": gaps, "std": 0.0, "is_machine_like": False, "sample_size": len(gaps)}

    mean = sum(gaps) / len(gaps)
    variance = sum((g - mean) ** 2 for g in gaps) / len(gaps)
    std = variance ** 0.5

    # Nhip may = khoang cach qua deu (std thap) VA nhip nhanh (trung binh < 10 phut)
    is_machine_like = std < RHYTHM_STD_THRESHOLD and mean < 600

    return {
        "gaps": [round(g, 1) for g in gaps],
        "std": round(std, 1),
        "mean": round(mean, 1),
        "is_machine_like": is_machine_like,
        "sample_size": len(gaps),
    }


def check_daily_limit(nick_id: str, max_per_day: int = DEFAULT_MAX_POSTS_PER_DAY) -> Dict:
    """
    Kiem tra gioi han bai/ngay cho 1 tai khoan.

    Tra ve:
      allowed  : bool
      count    : int so bai da dang hom nay
      limit    : int gioi han
      message  : str ly do (neu khong duoc phep)
    """
    count = count_posts_today(nick_id)
    if count >= max_per_day:
        return {
            "allowed": False,
            "count": count,
            "limit": max_per_day,
            "message": (
                f"Da dang {count}/{max_per_day} bai hom nay. "
                f"Facebook se danh dau tai khoan lam spam neu post them. "
                f"Hay dung lai den ngay mai."
            ),
        }
    return {
        "allowed": True,
        "count": count,
        "limit": max_per_day,
        "message": f"Da dang {count}/{max_per_day} bai hom nay.",
    }


def check_min_gap(nick_id: str, min_gap: int = MIN_GAP_SECONDS) -> Dict:
    """
    Kiem tra khoang cach toi thieu giua 2 lan post lien tiep.

    Tra ve:
      allowed : bool
      wait_seconds : int so giay can cho them
    """
    ts = get_post_timestamps(nick_id, limit=1)
    if not ts:
        return {"allowed": True, "wait_seconds": 0, "last_post_at": ""}

    elapsed = datetime.datetime.now().timestamp() - ts[0]
    if elapsed >= min_gap:
        return {"allowed": True, "wait_seconds": 0, "last_post_at": ts[0]}

    wait = int(min_gap - elapsed)
    return {"allowed": False, "wait_seconds": wait, "last_post_at": ts[0]}
