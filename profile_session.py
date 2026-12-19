"""
Profile Session Reader - Doc trang thai phien that tu Chrome Cookie DB.

Muc dich:
  1. Doc c_user / xs / wd / datr truc tiep tu SQLite Cookies cua Chrome profile.
  2. Tinh han su (expires_utc) va do tuoi truy cap (last_access_utc).
  3. Phat hien profile co phien THAT hay khong (khong tin cookie file backup).

Luu y quan trong:
  - tren macOS, gia tri cookie duoc ma hoa bang Keychain (os_crypt v10).
    Cot `value` trong SQLite LUON RONG. Do do chi doc duoc:
      * su ton tai + han su + lan truy cap cuoi (qua DB)
      *gia tri that (qua Playwright/CDP) - xem launch_chrome_login.py
  - `wd` (watchdog) la cookie FB dung de phat hien phien bi dung tu nhieu
    thiet bi / IP khac nhau. Thieu `wd` => FB danh dau phien la bi lan.
"""

from __future__ import annotations

import datetime
import os
import shutil
import sqlite3
import tempfile
from typing import Dict, List, Optional

# Epoch cua Chrome (1601-01-01) - dung de quy doi sang datetime
_CHROME_EPOCH = datetime.datetime(1601, 1, 1)

# Cac cookie FB quan trong cho phien dang nhap
SESSION_COOKIE_NAMES = ("c_user", "xs", "wd", "datr", "sb", "fr", "ps_l", "ps_n")

# Cookie FB quan trọng cho phien dang nhap
# Ten file Cookies co the ton tai trong profile Chrome
_COOKIE_DB_PATHS = (
    os.path.join("Default", "Cookies"),
    os.path.join("Default", "Network", "Cookies"),
    "Cookies",
)

# Cookie RANG BUOC THIET BI: gia tri gan 1 phien voi dung fingerprint + IP.
# Nhap cookie nay tu may/profile nao sang may/profile khac se khien Facebook
# phat hien "phien bi dung o nhieu thiet bi" -> thu hoi xs (sau ~2-7 ngay).
DEVICE_BOUND_COOKIES = ("wd", "datr", "sb", "fr", "dpr", "ps_l", "ps_n", "locale")


def _chrome_ts_to_datetime(us: int) -> Optional[datetime.datetime]:
    """Quy doi microseconds tu Chrome epoch sang datetime."""
    if not us:
        return None
    try:
        return _CHROME_EPOCH + datetime.timedelta(microseconds=int(us))
    except Exception:
        return None


def _copy_db(path: str) -> Optional[str]:
    """Copy SQLite Cookies sang file tam de tranh lock Chrome."""
    tmp_dir = tempfile.mkdtemp(prefix="tyra_ck_")
    tmp_path = os.path.join(tmp_dir, "Cookies")
    try:
        shutil.copy2(path, tmp_path)
        for suffix in ("-journal", "-wal"):
            if os.path.exists(path + suffix):
                shutil.copy2(path + suffix, tmp_path + suffix)
        return tmp_path
    except Exception:
        return None


def find_cookie_db(profile_dir: str) -> Optional[str]:
    """Tra ve duong dan file Cookies SQLite cua profile (neu ton tai)."""
    if not profile_dir:
        return None
    for rel in _COOKIE_DB_PATHS:
        p = os.path.join(profile_dir, rel)
        if os.path.exists(p):
            return p
    return None


def read_profile_session(profile_dir: str) -> Dict:
    """
    Doc trang thai phien tu Chrome cookie DB cua profile.

    Tra ve dict:
      has_c_user, has_xs, has_wd  : bool
      c_user_expires_at          : str "YYYY-MM-DD HH:MM:SS" hoac ""
      days_until_expiry           : int (so ngay con lai, -1 neu khong ro)
      last_access_at             : str
      cookie_count                : int
      found                       : bool (da tim thay DB hay khong)
    """
    empty = {
        "has_c_user": False,
        "has_xs": False,
        "has_wd": False,
        "c_user_expires_at": "",
        "days_until_expiry": -1,
        "last_access_at": "",
        "cookie_count": 0,
        "found": False,
    }

    cdb = find_cookie_db(profile_dir)
    if not cdb:
        return empty

    tmp = _copy_db(cdb)
    if not tmp:
        return empty

    now = datetime.datetime.now()
    try:
        conn = sqlite3.connect(tmp)
        cur = conn.cursor()
        cur.execute(
            "SELECT name, expires_utc, last_access_utc FROM cookies "
            "WHERE host_key LIKE '%facebook%' AND is_persistent = 1"
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        rows = []
    finally:
        try:
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
        except Exception:
            pass

    result = dict(empty)
    result["found"] = True
    result["cookie_count"] = len(rows)

    names = {r[0] for r in rows}
    result["has_c_user"] = "c_user" in names
    result["has_xs"] = "xs" in names
    result["has_wd"] = "wd" in names

    for name, exp, last in rows:
        if name == "c_user":
            exp_dt = _chrome_ts_to_datetime(exp)
            if exp_dt:
                result["c_user_expires_at"] = exp_dt.strftime("%Y-%m-%d %H:%M:%S")
                result["days_until_expiry"] = (exp_dt - now).days
        if name == "xs":
            exp_dt = _chrome_ts_to_datetime(exp)
            if exp_dt and not result["c_user_expires_at"]:
                result["c_user_expires_at"] = exp_dt.strftime("%Y-%m-%d %H:%M:%S")
                result["days_until_expiry"] = (exp_dt - now).days
        last_dt = _chrome_ts_to_datetime(last)
        if last_dt and not result["last_access_at"]:
            result["last_access_at"] = last_dt.strftime("%Y-%m-%d %H:%M:%S")

    return result


def read_cookie_rows(profile_dir: str) -> Dict[str, Dict]:
    """
    Doc tat ca cookie cua Facebook trong profile -> {ten: {...}}.

    Moi phan tu gom:
      expires_at   : str "YYYY-MM-DD HH:MM:SS" (hoac "" neu session cookie)
      expired      : bool
      last_access  : str
    """
    out: Dict[str, Dict] = {}
    cdb = find_cookie_db(profile_dir)
    if not cdb:
        return out

    tmp = _copy_db(cdb)
    if not tmp:
        return out

    now = datetime.datetime.now()
    try:
        conn = sqlite3.connect(tmp)
        cur = conn.cursor()
        cur.execute(
            "SELECT name, expires_utc, last_access_utc FROM cookies "
            "WHERE host_key LIKE '%facebook%' AND is_persistent = 1"
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        rows = []
    finally:
        try:
            shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
        except Exception:
            pass

    for name, exp, last in rows:
        exp_dt = _chrome_ts_to_datetime(exp)
        last_dt = _chrome_ts_to_datetime(last)
        expired = bool(exp_dt and exp_dt <= now)
        out[name] = {
            "expires_at": exp_dt.strftime("%Y-%m-%d %H:%M:%S") if exp_dt else "",
            "expired": expired,
            "last_access": last_dt.strftime("%Y-%m-%d %H:%M:%S") if last_dt else "",
        }
    return out


def profile_has_live_session(profile_dir: str) -> bool:
    """
    Profile co phien dang nhap THAT khong?

    Tieu chi (ca 3 deu phai dung):
      1. Co cookie c_user (dinh danh user)
      2. Co cookie xs (token phien)
      3. Ca hai chua het han

    Luu y: KHONG kiem tra `wd` o day - `wd` chi la chi bao chat luong phien.
    """
    st = read_profile_session(profile_dir)
    if not st.get("found"):
        return False
    if not st.get("has_c_user") or not st.get("has_xs"):
        return False
    days = st.get("days_until_expiry", -1)
    if days is not None and days < 0:
        return False
    return True


def describe_session(profile_dir: str) -> str:
    """Mo ta ngan gon trang thai phien ( dung cho log )."""
    st = read_profile_session(profile_dir)
    if not st.get("found"):
        return "khong tim thay Chrome cookie DB"
    bits = []
    bits.append("c_user OK" if st["has_c_user"] else "c_user THIEU")
    bits.append("xs OK" if st["has_xs"] else "xs THIEU")
    bits.append("wd OK" if st["has_wd"] else "wd THIEU")
    if st.get("days_until_expiry", -1) >= 0:
        bits.append(f"han {st['days_until_expiry']} ngay")
    if st.get("last_access_at"):
        bits.append(f"truy cap cuoi {st['last_access_at']}")
    return ", ".join(bits)
