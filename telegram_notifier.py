"""
telegram_notifier.py - Gửi cảnh báo qua Telegram khi tài khoản Facebook bị đăng xuất / checkpoint.

Cấu hình lưu trong config.json (qua API /api/config hoặc modal Cấu hình trên Dashboard):
  - telegram_bot_token: Token bot từ @BotFather
  - telegram_chat_id: Chat ID (cá nhân hoặc nhóm)
  - telegram_enabled: True/False (mặc định True nếu đã điền token + chat_id)

Hoặc đặt biến môi trường:
  - TYRA_TELEGRAM_BOT_TOKEN
  - TYRA_TELEGRAM_CHAT_ID
"""

from __future__ import annotations

import datetime
import html
import logging
import os
import threading
import time
from typing import Dict, Optional, Tuple

import requests

logger = logging.getLogger("tyra_telegram")

DEFAULT_COOLDOWN_SECONDS = 1800  # 30 phút không gửi trùng cho cùng 1 nick (trừ khi nick vừa login lại)
_ALERT_LOCK = threading.Lock()
_LAST_ALERT_BY_ACCOUNT: Dict[str, float] = {}


def get_telegram_settings() -> dict:
    """Đọc cấu hình Telegram từ config.json (ưu tiên env var nếu có)."""
    cfg = {}
    try:
        from district_helper import load_app_config
        cfg = load_app_config() or {}
    except Exception:
        cfg = {}

    token = str(os.environ.get("TYRA_TELEGRAM_BOT_TOKEN") or cfg.get("telegram_bot_token") or "").strip()
    chat_id = str(os.environ.get("TYRA_TELEGRAM_CHAT_ID") or cfg.get("telegram_chat_id") or "").strip()
    enabled_raw = cfg.get("telegram_enabled")
    enabled = True if enabled_raw is None else bool(enabled_raw)
    return {
        "enabled": enabled,
        "bot_token": token,
        "chat_id": chat_id,
    }


def send_telegram_message(
    text: str,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    parse_mode: str = "HTML",
    timeout: float = 8.0,
) -> Tuple[bool, str]:
    """Gửi 1 tin nhắn đồng bộ tới Telegram Bot API."""
    settings = get_telegram_settings()
    token = (bot_token if bot_token is not None else settings["bot_token"]).strip()
    cid = (chat_id if chat_id is not None else settings["chat_id"]).strip()

    if not token or not cid:
        return False, "Chưa cấu hình Telegram Bot Token hoặc Chat ID."

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("ok"):
                return True, "Đã gửi thông báo Telegram thành công!"
            return False, f"Telegram API từ chối: {data.get('description', resp.text[:150])}"
        return False, f"Telegram HTTP {resp.status_code}: {resp.text[:150]}"
    except Exception as exc:
        logger.warning(f"Lỗi gửi Telegram: {exc}")
        return False, f"Lỗi kết nối Telegram: {exc}"


def mark_account_logged_in(account_id: str) -> None:
    """Xoá cooldown cảnh báo khi nick đã xác thực đăng nhập lại thành công."""
    clean = (account_id or "nick1").lower().strip()
    with _ALERT_LOCK:
        _LAST_ALERT_BY_ACCOUNT.pop(clean, None)


def _lookup_account_display(account_id: str) -> Tuple[str, str]:
    clean = (account_id or "nick1").lower().strip()
    try:
        from multi_account_manager import load_accounts_config
        acc = next((a for a in load_accounts_config() if (a.get("id") or "").lower().strip() == clean), None)
        if acc:
            name = str(acc.get("name") or clean.upper())
            uid = str(acc.get("c_user") or "").strip()
            return name, uid
    except Exception:
        pass
    return clean.upper(), ""


def build_logout_alert_text(
    account_id: str,
    reason: str,
    group_name: str = "",
    district: str = "",
    dashboard_url: str = "",
) -> str:
    """Định dạng nội dung cảnh báo HTML gửi về Telegram."""
    clean = (account_id or "nick1").lower().strip()
    acc_name, uid = _lookup_account_display(clean)
    now_str = datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y")

    lines = [
        f"🚨 <b>TYRABISA CẢNH BÁO: {html.escape(clean.upper())} BỊ OUT / CẦN ĐĂNG NHẬP THỦ CÔNG</b>",
        "",
        f"👤 <b>Tài khoản:</b> {html.escape(acc_name)} (<code>{html.escape(clean)}</code>)",
    ]
    if uid:
        lines.append(f"🆔 <b>UID Facebook:</b> <code>{html.escape(uid)}</code>")
    lines.append(f"⚠️ <b>Nguyên nhân:</b> {html.escape(reason or 'Phiên đăng nhập đã hết hạn')}")
    if group_name or district:
        loc = " · ".join(x for x in [district, group_name] if x)
        lines.append(f"📍 <b>Thời điểm đăng:</b> {html.escape(loc)}")
    lines.append(f"🕒 <b>Thời gian:</b> {now_str}")
    lines.extend([
        "",
        f"👉 <b>Cách xử lý:</b> Mở Chrome của <b>{html.escape(clean.upper())}</b> trên máy Mac để đăng nhập lại, sau đó bấm Extension <i>RevidAPI Social</i> chọn nhãn <code>{html.escape(clean)}</code> để đồng bộ.",
    ])
    if dashboard_url:
        lines.append(f"🔗 Dashboard: {html.escape(dashboard_url)}")
    return "\n".join(lines)


def notify_account_logged_out(
    account_id: str,
    reason: str,
    group_name: str = "",
    district: str = "",
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS,
    blocking: bool = False,
) -> bool:
    """
    Gửi cảnh báo Telegram khi phát hiện nick bị out / checkpoint trong lúc đăng bài.
    Có chống spam theo nick (mặc định 30 phút/lần) và chạy nền không làm treo bot.
    """
    settings = get_telegram_settings()
    if not settings["enabled"] or not settings["bot_token"] or not settings["chat_id"]:
        return False

    clean = (account_id or "nick1").lower().strip()
    now = time.time()
    with _ALERT_LOCK:
        last_ts = _LAST_ALERT_BY_ACCOUNT.get(clean, 0.0)
        if cooldown_seconds > 0 and (now - last_ts) < cooldown_seconds:
            return False
        _LAST_ALERT_BY_ACCOUNT[clean] = now

    dashboard_url = os.environ.get("TYRA_DASHBOARD_URL", "http://165.101.46.97:8501").strip()
    msg = build_logout_alert_text(
        account_id=clean,
        reason=reason,
        group_name=group_name,
        district=district,
        dashboard_url=dashboard_url,
    )

    if blocking:
        ok, _ = send_telegram_message(msg, bot_token=settings["bot_token"], chat_id=settings["chat_id"])
        return ok

    def _worker():
        ok, err = send_telegram_message(msg, bot_token=settings["bot_token"], chat_id=settings["chat_id"])
        if not ok:
            logger.warning(f"Không gửi được cảnh báo Telegram cho {clean}: {err}")

    threading.Thread(target=_worker, daemon=True).start()
    return True
