"""
Production FastAPI Server & WebSocket Hub cho Tyra Facebook Automation
Thay thế hoàn toàn Streamlit bằng kiến trúc Fullstack hiện đại, tốc độ cao và phản hồi tức thì
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import json
import logging
import os
import re

logger = logging.getLogger("tyra_server")
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

import hmac

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Body, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright
from pydantic import BaseModel

from bot_engine import TyraFacebookBot, clean_singleton_lock, CHROME_USER_DATA_DIR
from district_helper import (
    DISTRICT_KEYWORDS,
    find_canonical_template,
    identify_districts,
    is_group_suitable,
    load_app_config,
    load_groups_cache,
    save_app_config,
    save_groups_cache,
)
from tracker import (
    GLOBAL_TRACKER,
    PIPELINE_STEPS,
    add_tracker_log,
    get_pending_tracker_results,
    reset_tracker,
    stop_tracker,
    subscribe_tracker,
    update_tracker,
    update_tracker_result_to_approved,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="Tyra Performance Assistant", version="2.0.0")

# =========================================================================
# BẢO MẬT API
# 1. Chỉ trang chạy trên localhost (giao diện của tool) và extension được gọi API.
#    Trước đây allow_origins="*" cho phép BẤT KỲ trang web nào bạn mở trên máy
#    gọi vào localhost:8501 (đọc mật khẩu, khởi chạy bot...).
# 2. Truy cập từ máy khác (ví dụ VPS mở cổng 8501 ra Internet) bắt buộc có token
#    trong biến môi trường TYRA_API_TOKEN. Không đặt token = chặn mọi truy cập từ xa.
#    Dùng: header "X-Tyra-Token: <token>" hoặc mở 1 lần http://<ip>:8501/?token=<token>
#    (trình duyệt sẽ nhớ token bằng cookie).
# =========================================================================
_LOCAL_ORIGIN_RE = r"^https?://(localhost|127\.0\.0\.1|\[::1\]|165\.101\.46\.97)(:\d+)?$"
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _origin_allowed(origin: Optional[str]) -> bool:
    if not origin:
        return True  # Yêu cầu không đến từ trang web (curl, script nội bộ)
    return bool(re.match(_LOCAL_ORIGIN_RE, origin)) or origin.startswith("chrome-extension://")


def _remote_token_ok(headers, query_params, cookies) -> bool:
    expected = os.environ.get("TYRA_API_TOKEN", "").strip()
    if not expected:
        return False
    supplied = (headers.get("x-tyra-token") or query_params.get("token") or cookies.get("tyra_token") or "").strip()
    return bool(supplied) and hmac.compare_digest(supplied, expected)


app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_LOCAL_ORIGIN_RE + r"|^chrome-extension://[a-p]{32}$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_private_network=True,
)


@app.middleware("http")
async def security_guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if not _origin_allowed(origin):
        return JSONResponse(status_code=403, content={"status": "error", "message": "Origin không được phép."})

    client_host = (request.client.host if request.client else "") or ""
    is_local = client_host in _LOOPBACK_HOSTS
    if not is_local and not _remote_token_ok(request.headers, request.query_params, request.cookies):
        return JSONResponse(status_code=403, content={
            "status": "error",
            "message": "Truy cập từ xa cần token (đặt biến môi trường TYRA_API_TOKEN trên máy chủ)."
        })

    response = await call_next(request)

    if not is_local and request.query_params.get("token"):
        response.set_cookie("tyra_token", request.query_params.get("token"), httponly=True,
                            samesite="strict", max_age=30 * 86400)
    if request.headers.get("access-control-request-private-network") == "true" and origin and _origin_allowed(origin):
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response

# Quản lý WebSocket kết nối
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, data: dict):
        for connection in list(self.active_connections):
            try:
                await connection.send_json(data)
            except Exception:
                self.disconnect(connection)


manager = ConnectionManager()
loop_holder = {"loop": None}


def on_tracker_change(tracker_state):
    loop = loop_holder.get("loop")
    if loop and loop.is_running():
        asyncio.run_coroutine_threadsafe(
            manager.broadcast({"type": "tracker_update", "data": tracker_state}),
            loop
        )


subscribe_tracker(on_tracker_change)

ACTIVE_BOT_LOCK = threading.Lock()
ACTIVE_BOT: Optional[TyraFacebookBot] = None
CAMPAIGN_THREAD: Optional[threading.Thread] = None
SCHEDULE_STOPPED = threading.Event()
MATRIX_CONFIG_CHANGED = threading.Event()


class ConfigPayload(BaseModel):
    tyra_email: Optional[str] = ""
    tyra_password: Optional[str] = ""
    fb_account: Optional[str] = ""
    fb_password: Optional[str] = ""
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    telegram_enabled: Optional[bool] = None


class TelegramTestPayload(BaseModel):
    bot_token: Optional[str] = ""
    chat_id: Optional[str] = ""


class ImageUploadPayload(BaseModel):
    filename: str
    data_base64: str
    tier: Optional[str] = "tier2"


class AddGroupsPayload(BaseModel):
    group_urls: List[str]
    auto_classify: bool = True
    auto_join: bool = True
    auto_count_members: bool = True
    sync_tyrahome: bool = True
    force_district: Optional[str] = None


class SmartAddGroupsPayload(BaseModel):
    group_urls: List[str]


class ProcessAddGroupsPayload(BaseModel):
    group_urls: List[str]
    auto_classify: bool = True
    auto_join: bool = True
    auto_count_members: bool = True
    sync_tyrahome: bool = True
    force_district: Optional[str] = None


class UpdateGroupDistrictPayload(BaseModel):
    url: str
    district: str


class JoinSingleGroupPayload(BaseModel):
    url: str


class StartCampaignPayload(BaseModel):
    use_saved_template: bool = True
    selected_template_name: str = ""
    template_name: str = ""
    content: str = ""
    image_paths: List[str] = []
    spin_mode: str = "ai"
    target_districts: List[str] = ["Quận 1"]
    allow_general: bool = False
    mandatory_always: bool = False
    max_groups: int = 30
    delay_min: int = 60
    delay_max: int = 90
    headless: bool = False
    schedule_time: Optional[str] = None  # HH:MM or None
    schedule_times: Optional[List[str]] = None  # Multiple times: ["09:00", "11:45", "15:00", "19:30"]
    schedule_repeat: bool = True  # Lặp lại mỗi ngày
    selected_group_names: Optional[List[str]] = None
    selected_group_indices: Optional[List[int]] = None
    is_multi_template: bool = False
    district_template_map: Optional[Dict[str, str]] = None
    stages: Optional[List[Dict[str, Any]]] = None
    route_mode: str = "round_robin"  # 'round_robin' (xen kẽ) | 'sequential' (tuần tự)
    enable_anti_fingerprint: bool = True  # AI Anti-Fingerprint Bypass (Crop 1%, Strip EXIF, MD5, Rotate Cover)
    account_id: str = "nick1"  # Nick cụ thể chạy chiến dịch (nick1, nick2, nick3...)


LAST_RECHECK_SLOT = ""

async def periodic_pending_rechecker():
    """Tự động kiểm tra định kỳ các bài viết đang 'Chưa duyệt' vào 2 KHUNG GIỜ VÀNG:
    - Khung trưa: 12:30 (12:28 - 12:35) -> Admin thường duyệt giờ nghỉ trưa
    - Khung tối: 21:30 (21:28 - 21:35) -> Admin thường duyệt buổi tối trước khi nghỉ
    Tuyệt đối không quét dồn dập mỗi phút để bảo vệ tài khoản khỏi Action Block / Scraping Rate Limit của Facebook."""
    global LAST_RECHECK_SLOT
    while True:
        try:
            await asyncio.sleep(30)  # Thăm dò đồng hồ hệ thống mỗi 30 giây
            now = datetime.datetime.now()
            cur_slot = None

            # Nhận diện khung giờ vàng trưa (12:28 - 12:35) hoặc tối (21:28 - 21:35)
            if now.hour == 12 and (28 <= now.minute <= 35):
                cur_slot = f"{now.strftime('%Y-%m-%d')}_lunch"
            elif now.hour == 21 and (28 <= now.minute <= 35):
                cur_slot = f"{now.strftime('%Y-%m-%d')}_night"

            if cur_slot and cur_slot != LAST_RECHECK_SLOT:
                pending = get_pending_tracker_results()
                is_busy = bool(CAMPAIGN_THREAD and CAMPAIGN_THREAD.is_alive())
                with ACTIVE_BOT_LOCK:
                    if ACTIVE_BOT and getattr(ACTIVE_BOT, "is_running", False):
                        is_busy = True

                if pending and not is_busy:
                    LAST_RECHECK_SLOT = cur_slot
                    add_tracker_log(f"🕒 [Khung Giờ Vàng {now.strftime('%H:%M')}] Bắt đầu rà soát tự động {len(pending)} bài viết đang chờ duyệt (chia lô an toàn)...")
                    bot = TyraFacebookBot()
                    if await bot.connect(headless=True):
                        try:
                            await bot.recheck_pending_posts(quiet=False)
                        finally:
                            await bot.disconnect()
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Auto-Recheck Error]: {e}")


@app.on_event("startup")
async def startup_event():
    loop_holder["loop"] = asyncio.get_running_loop()
    bridge_only = os.environ.get("TYRA_BRIDGE_ONLY", "").strip() == "1"
    if not bridge_only:
        asyncio.create_task(periodic_pending_rechecker())

    # Chuẩn hoá cache phiên cũ (cookie session expires=-1/None -> hạn 30 ngày).
    # Nếu không migrate, mỗi lần restart bot sẽ phải đăng nhập lại từ đầu
    # -> tài khoản Facebook bị "out" liên tục.
    try:
        from session_manager import migrate_session_cache
        _migrated = migrate_session_cache()
        if _migrated:
            print(f"♻️ [Startup] Đã chuẩn hoá hạn cookie cho: {', '.join(_migrated)}")
    except Exception as ex:
        print(f"⚠️ [Startup Session Migration Error]: {ex}")

    if bridge_only:
        print("🌉 [Startup] Chế độ TYRA_BRIDGE_ONLY=1 (máy Mac): Chỉ chạy cầu nối mở Chrome & đồng bộ Extension, không chạy cron trùng với VPS.")
        return

    # Tự động kích hoạt lại chế độ 24/24 nếu trước đó đang bật
    try:
        from matrix_manager import load_matrix_config
        cfg = load_matrix_config()
        if cfg.get("auto_cron_enabled"):
            print("🕒 [Startup] Phát hiện auto_cron_enabled = True -> Tự động kích hoạt tiến trình 24/24...")
            start_matrix_cron_thread()
    except Exception as ex:
        print(f"⚠️ [Startup Cron Error]: {ex}")


# --- WEBSOCKET ENDPOINT ---
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    ws_origin = websocket.headers.get("origin")
    ws_host = (websocket.client.host if websocket.client else "") or ""
    if not _origin_allowed(ws_origin) or (
        ws_host not in _LOOPBACK_HOSTS
        and not _remote_token_ok(websocket.headers, websocket.query_params, websocket.cookies)
    ):
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    # Gửi trạng thái ban đầu ngay khi vừa kết nối
    try:
        await websocket.send_json({
            "type": "init",
            "data": {
                "tracker": GLOBAL_TRACKER,
                "pipeline_steps": PIPELINE_STEPS,
                "districts": list(DISTRICT_KEYWORDS.keys())
            }
        })
        while True:
            msg = await websocket.receive_text()
            # Có thể nhận lệnh ping hoặc lệnh tương tác từ client
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)


# --- REST API ENDPOINTS ---

PASSWORD_MASK = "********"


@app.get("/api/config")
def get_config():
    """Không bao giờ trả mật khẩu thật ra ngoài API, chỉ trả dấu che."""
    cfg = load_app_config()
    return {
        "tyra_email": cfg.get("tyra_email", ""),
        "tyra_password": PASSWORD_MASK if cfg.get("tyra_password") else "",
        "fb_account": cfg.get("fb_account", ""),
        "fb_password": PASSWORD_MASK if cfg.get("fb_password") else "",
        "telegram_bot_token": PASSWORD_MASK if cfg.get("telegram_bot_token") else "",
        "telegram_chat_id": cfg.get("telegram_chat_id", ""),
        "telegram_enabled": True if cfg.get("telegram_enabled") is None else bool(cfg.get("telegram_enabled")),
    }


@app.post("/api/config")
def update_config(payload: ConfigPayload):
    cfg = load_app_config()
    if payload.tyra_email is not None:
        cfg["tyra_email"] = payload.tyra_email.strip()
    # Giữ nguyên mật khẩu cũ nếu giao diện gửi lại dấu che
    if payload.tyra_password is not None and payload.tyra_password.strip() != PASSWORD_MASK:
        cfg["tyra_password"] = payload.tyra_password.strip()
    if payload.fb_account is not None:
        cfg["fb_account"] = payload.fb_account.strip()
    if payload.fb_password is not None and payload.fb_password.strip() != PASSWORD_MASK:
        cfg["fb_password"] = payload.fb_password.strip()
    if payload.telegram_bot_token is not None and payload.telegram_bot_token.strip() != PASSWORD_MASK:
        cfg["telegram_bot_token"] = payload.telegram_bot_token.strip()
    if payload.telegram_chat_id is not None:
        cfg["telegram_chat_id"] = payload.telegram_chat_id.strip()
    if payload.telegram_enabled is not None:
        cfg["telegram_enabled"] = bool(payload.telegram_enabled)
    save_app_config(cfg)
    return {"status": "ok", "message": "Đã lưu thông tin tài khoản và cấu hình thành công"}


@app.post("/api/telegram/test")
def test_telegram_endpoint(payload: Optional[TelegramTestPayload] = None):
    """Gửi tin nhắn kiểm tra kết nối Telegram Bot"""
    from telegram_notifier import get_telegram_settings, send_telegram_message

    saved = get_telegram_settings()
    raw_token = (payload.bot_token or "").strip() if payload else ""
    raw_chat_id = (payload.chat_id or "").strip() if payload else ""

    token = saved["bot_token"] if (not raw_token or raw_token == PASSWORD_MASK) else raw_token
    chat_id = raw_chat_id or saved["chat_id"]

    ok, msg = send_telegram_message(
        "🔔 <b>[Tyrabisa]</b> Kết nối cảnh báo Telegram thành công!\n"
        "Khi có nick Facebook bị out / checkpoint lúc đăng bài, bot sẽ nhắn ngay vào đây để bạn đăng nhập lại.",
        bot_token=token,
        chat_id=chat_id,
    )
    if ok:
        return {"status": "ok", "message": msg}
    return JSONResponse(status_code=400, content={"status": "error", "message": msg})


class AgentSettingsPayload(BaseModel):
    enabled: Optional[bool] = None
    warmup_enabled: Optional[bool] = None
    pre_post_browse: Optional[bool] = None
    post_publish_linger: Optional[bool] = None
    organic_like_prob: Optional[float] = None
    human_mouse: Optional[bool] = None
    human_typing: Optional[bool] = None
    organic_rewriter: Optional[bool] = None
    schedule_jitter_max_sec: Optional[int] = None
    micro_break_every: Optional[int] = None
    show_inpage_hud: Optional[bool] = None
    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None


@app.get("/api/agent/settings")
def get_agent_settings_endpoint():
    from human_agent import load_agent_settings
    s = dict(load_agent_settings())
    raw_key = s.get("llm_api_key") or ""
    s["has_llm_api_key"] = bool(raw_key)
    s["llm_api_key"] = PASSWORD_MASK if raw_key else ""
    return {"status": "ok", "settings": s}


@app.post("/api/agent/settings")
def update_agent_settings_endpoint(payload: AgentSettingsPayload):
    from human_agent import save_agent_settings
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "llm_api_key" in updates and str(updates["llm_api_key"]).strip() == PASSWORD_MASK:
        updates.pop("llm_api_key", None)
    saved = dict(save_agent_settings(updates))
    raw_key = saved.get("llm_api_key") or ""
    saved["has_llm_api_key"] = bool(raw_key)
    saved["llm_api_key"] = PASSWORD_MASK if raw_key else ""
    return {"status": "ok", "message": "Đã lưu cấu hình AI Agent mô phỏng người thật!", "settings": saved}


class AgentTestRewritePayload(BaseModel):
    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None
    sample_text: Optional[str] = ""


@app.post("/api/agent/test-llm")
async def test_agent_rewrite_endpoint(payload: Optional[AgentTestRewritePayload] = None):
    from human_agent import load_agent_settings, generate_agent_post_text
    cfg = dict(load_agent_settings())
    if payload:
        if payload.llm_provider:
            cfg["llm_provider"] = payload.llm_provider.strip().lower()
        if payload.llm_model is not None:
            cfg["llm_model"] = payload.llm_model.strip()
        raw_k = (payload.llm_api_key or "").strip()
        if raw_k and raw_k != PASSWORD_MASK:
            cfg["llm_api_key"] = raw_k
    cfg["enabled"] = True
    cfg["organic_rewriter"] = True
    sample = (payload.sample_text or "").strip() if payload else ""
    if not sample:
        sample = (
            "Cống Quỳnh, Quận 1\n"
            "- Studio ban công thoáng, máy giặt riêng\n"
            "- Full nội thất giường tủ, bếp riêng, WC vách kính\n"
            "- Giờ giấc tự do 24/7, khóa vân tay, không chung chủ\n"
            "LH Zalo: 0767.440.729"
        )
    text, src = await generate_agent_post_text(
        sample,
        template_name="Cống quỳnh quận 1",
        district="Quận 1",
        group_name="Thuê Phòng Trọ Quận 1",
        account_id="nick1",
        variant_index=int(time.time()) % 10,
        settings=cfg,
    )
    return {"status": "ok", "source": src, "rewritten": text}

# --- CẤU HÌNH SỐ LƯỢNG NHÓM & THỜI GIAN NGHỈ TỪNG QUẬN ---
@app.get("/api/settings/campaign")
def get_campaign_settings():
    from district_helper import load_app_config
    from matrix_manager import load_matrix_config
    cfg = load_app_config()
    matrix_cfg = load_matrix_config()
    
    district_targets = cfg.get("district_target_groups", {})
    if not district_targets:
        district_targets = {
            "Quận 1": 11,
            "Quận 3": 10,
            "Quận 10": 10,
            "Bình Thạnh": 10,
            "Phú Nhuận": 10,
            "Tân Bình": 10
        }
    
    return {
        "status": "ok",
        "district_target_groups": district_targets,
        "delay_min": cfg.get("delay_min", matrix_cfg.get("delay_interleaved_min", 60)),
        "delay_max": cfg.get("delay_max", matrix_cfg.get("delay_interleaved_max", 90)),
        "enable_anti_fingerprint": cfg.get("enable_anti_fingerprint", matrix_cfg.get("enable_anti_fingerprint", True)),
        "max_posts_per_day_per_nick": matrix_cfg.get("max_posts_per_day_per_nick", 12),
        "min_post_gap_seconds": matrix_cfg.get("min_post_gap_seconds", 150),
    }


class CampaignSettingsPayload(BaseModel):
    district_target_groups: Dict[str, int]
    delay_min: int = 60
    delay_max: int = 90
    enable_anti_fingerprint: bool = True
    max_posts_per_day_per_nick: int = 12
    min_post_gap_seconds: int = 150

@app.post("/api/settings/campaign")
def save_campaign_settings(payload: CampaignSettingsPayload):
    from district_helper import load_app_config, save_app_config
    from matrix_manager import load_matrix_config, save_matrix_config
    
    cfg = load_app_config()
    cfg["district_target_groups"] = payload.district_target_groups
    cfg["delay_min"] = payload.delay_min
    cfg["delay_max"] = payload.delay_max
    cfg["enable_anti_fingerprint"] = payload.enable_anti_fingerprint
    save_app_config(cfg)
    
    # Đồng bộ sang matrix_config.json
    try:
        matrix_cfg = load_matrix_config()
        matrix_cfg["delay_interleaved_min"] = payload.delay_min
        matrix_cfg["delay_interleaved_max"] = payload.delay_max
        matrix_cfg["enable_anti_fingerprint"] = payload.enable_anti_fingerprint
        matrix_cfg["max_posts_per_day_per_nick"] = payload.max_posts_per_day_per_nick
        matrix_cfg["min_post_gap_seconds"] = payload.min_post_gap_seconds
        
        # Cập nhật max_groups trong từng rotation của tất cả các slot
        for slot in matrix_cfg.get("slots", []):
            for rot in slot.get("rotations", []):
                dist = rot.get("district", "")
                if dist in payload.district_target_groups:
                    rot["max_groups"] = int(payload.district_target_groups[dist])
        save_matrix_config(matrix_cfg)
    except Exception as ex:
        print(f"Lỗi đồng bộ sang matrix_config: {ex}")
        
    return {"status": "ok", "message": "Đã lưu cấu hình số lượng nhóm và thời gian nghỉ thành công!"}


@app.get("/api/groups")
def get_groups():
    from district_helper import NON_RENTAL_LABEL
    groups = load_groups_cache()
    return {
        "groups": groups,
        "total": len(groups),
        "districts": list(DISTRICT_KEYWORDS.keys()),
        "non_rental_label": NON_RENTAL_LABEL,
    }


@app.post("/api/groups/scan-master")
async def scan_master_nick1_groups_endpoint():
    """Quét toàn bộ nhóm Acc chính (nick1) đã tham gia, phân loại theo quận & nhóm không phải cho thuê phòng, làm chuẩn cho toàn hệ thống."""
    global ACTIVE_BOT
    if GLOBAL_TRACKER.get("is_running"):
        return JSONResponse(
            status_code=409,
            content={"status": "error", "message": "Hệ thống đang chạy một phiên bot/quét khác. Vui lòng đợi hoàn tất rồi thử lại."},
        )

    bot = TyraFacebookBot()
    with ACTIVE_BOT_LOCK:
        ACTIVE_BOT = bot
    try:
        scraped = await bot.scan_joined_groups_from_facebook(
            account_id="nick1",
            max_scrolls=22,
            headless=True,
            set_as_master=True,
        )
        if not scraped:
            err_msg = getattr(bot, "last_scan_error", "") or "Không quét được nhóm nào từ Acc chính (Nick 1). Vui lòng kiểm tra đăng nhập Nick 1!"
            return JSONResponse(status_code=400, content={"status": "error", "message": err_msg})

        from district_helper import NON_RENTAL_LABEL
        groups = load_groups_cache()
        rental_count = sum(1 for g in groups if g.get("is_rental", True) and NON_RENTAL_LABEL not in (g.get("districts") or []))
        non_rental_count = len(groups) - rental_count
        return {
            "status": "ok",
            "groups": groups,
            "total": len(groups),
            "rental_count": rental_count,
            "non_rental_count": non_rental_count,
            "districts": list(DISTRICT_KEYWORDS.keys()),
            "message": f"✅ Đã quét {len(groups)} nhóm từ Acc chính: {rental_count} nhóm cho thuê phòng, {non_rental_count} nhóm không phải cho thuê phòng.",
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi quét nhóm Acc chính: {e}"})
    finally:
        with ACTIVE_BOT_LOCK:
            ACTIVE_BOT = None


@app.post("/api/groups/scan")
def scan_groups():
    """Chạy quét danh sách nhóm từ Tyrahome trong background và trả về kết quả"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_scan():
            await bot.connect(headless=True)
            res = await bot.fetch_groups_from_tyra()
            await bot.disconnect()
            return res

        groups = loop.run_until_complete(do_scan())
        return {"status": "ok", "groups": groups, "total": len(groups)}
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
    finally:
        loop.close()


@app.post("/api/groups/smart_add")
def smart_add_groups_endpoint(payload: SmartAddGroupsPayload):
    """Nạp nhóm thông minh: phân loại quận, xếp hạng Top 10, thay thế nhóm ít TV nhất và cho TẤT CẢ các nick tham gia"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_process():
            await bot.connect(headless=True)
            res = await bot.smart_add_rank_and_join_all(group_urls=payload.group_urls)
            await bot.disconnect()
            return res

        result = loop.run_until_complete(do_process())
        return result
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
    finally:
        loop.close()


@app.post("/api/groups/add_and_process")
@app.post("/api/groups/add_to_tyra")
def add_and_process_groups_endpoint(payload: ProcessAddGroupsPayload):
    """Xử lý thông minh danh sách link nhóm: Phân loại quận, tự động tham gia nhóm, đo thành viên & đồng bộ Tyrahome"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_process():
            await bot.connect(headless=True)
            res = await bot.smart_process_and_add_groups(
                group_urls=payload.group_urls,
                auto_classify=payload.auto_classify,
                auto_join=payload.auto_join,
                auto_count_members=payload.auto_count_members,
                sync_tyrahome=payload.sync_tyrahome,
                force_district=payload.force_district
            )
            await bot.disconnect()
            return res

        result = loop.run_until_complete(do_process())
        return result
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
    finally:
        loop.close()


@app.post("/api/groups/scan_members")
def scan_groups_members():
    """Chạy quét số lượng thành viên Facebook cho toàn bộ nhóm và sắp xếp theo thành viên cao nhất"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_scan():
            await bot.connect(headless=True)
            res = await bot.scan_facebook_group_members()
            await bot.disconnect()
            return res

        groups = loop.run_until_complete(do_scan())
        return {"status": "ok", "groups": groups, "total": len(groups)}
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
    finally:
        loop.close()


@app.post("/api/groups/update_district")
def update_group_district_endpoint(payload: UpdateGroupDistrictPayload):
    """Cập nhật quận trực tiếp cho 1 nhóm"""
    from district_helper import update_group_district_in_cache
    updated = update_group_district_in_cache(payload.url, payload.district)
    return {"status": "ok", "groups": updated}


@app.post("/api/groups/join_single")
def join_single_group_endpoint(payload: JoinSingleGroupPayload):
    """Bấm tham gia nhóm Facebook cho 1 nhóm cụ thể"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_join():
            await bot.connect(headless=True)
            status = await bot.join_single_group(payload.url)
            groups = load_groups_cache()
            await bot.disconnect()
            return status, groups

        status, groups = loop.run_until_complete(do_join())
        return {"status": "ok", "join_status": status, "groups": groups}
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})
    finally:
        loop.close()


TEMPLATES_CACHE_FILE = os.path.join(BASE_DIR, "templates_config.json")


def load_templates_cache() -> List[dict]:
    if os.path.exists(TEMPLATES_CACHE_FILE):
        try:
            with open(TEMPLATES_CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return [
        {"name": "ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1", "info": "1 biến thể"},
        {"name": "TEST_PLAYWRIGHT_01", "info": "Mẫu test"}
    ]


def save_templates_cache(templates: List[dict]):
    try:
        with open(TEMPLATES_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(templates, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving templates: {e}")


@app.get("/api/templates")
def get_templates():
    """Lấy danh sách các mẫu từ cache (phản hồi ngay lập tức) kèm số lượng ảnh thực tế"""
    templates = load_templates_cache()
    for t in templates:
        t_name = t.get("name", "")
        t["photo_count"] = len(list_template_photos(t_name))
    return {"status": "ok", "templates": templates}


@app.post("/api/templates/reload")
def reload_templates():
    """Tải lại danh sách mẫu trực tiếp từ Tyrahome và cập nhật cache"""
    clean_singleton_lock()
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_fetch():
            await bot.connect(headless=True)
            res = await bot.fetch_saved_templates_from_tyra()
            await bot.disconnect()
            return res

        templates = loop.run_until_complete(do_fetch())
        if templates:
            save_templates_cache(templates)
            return {"status": "ok", "templates": templates}
        return {"status": "ok", "templates": load_templates_cache()}
    except Exception as e:
        return {"status": "ok", "templates": load_templates_cache(), "warning": str(e)}
    finally:
        loop.close()


TEMPLATE_IMAGES_DIR = os.path.join(BASE_DIR, "template_images")
os.makedirs(TEMPLATE_IMAGES_DIR, exist_ok=True)


def get_template_folder(template_name: str) -> str:
    import hashlib
    clean_name = (template_name or "default").strip()
    h = hashlib.md5(clean_name.encode("utf-8")).hexdigest()[:12]
    clean_prefix = "".join([c if c.isalnum() else "_" for c in clean_name[:20]]).strip("_") or "tpl"
    folder_name = f"{clean_prefix}_{h}"
    folder_path = os.path.join(TEMPLATE_IMAGES_DIR, folder_name)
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


def normalize_filename_with_tier(filename: str, tier: str) -> str:
    clean_fn = re.sub(r'^(t[123]_|tier[123]_)', '', filename)
    prefix_map = {
        "tier1": "t1_",
        "tier2": "t2_",
        "tier3": "t3_",
    }
    prefix = prefix_map.get(tier, "t2_")
    return f"{prefix}{clean_fn}"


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
    # Sắp xếp đúng theo 3 tầng: Tầng 1 (Ảnh nổi bật) -> Tầng 2 (Ảnh chi tiết) -> Tầng 3 (Ảnh WC / phụ cuối)
    return tier1_photos + tier2_photos + tier3_photos


class TemplatePhotoUploadPayload(BaseModel):
    template_name: str
    images: List[ImageUploadPayload]
    tier: Optional[str] = "tier2"


class TemplatePhotoDeletePayload(BaseModel):
    template_name: str
    filename: str


class TemplatePhotoMoveTierPayload(BaseModel):
    template_name: str
    filename: str
    target_tier: str  # 'tier1', 'tier2', 'tier3'


class TemplateClearPhotosPayload(BaseModel):
    template_name: str


class SpinRequestPayload(BaseModel):
    content: str
    template_name: Optional[str] = ""
    district: Optional[str] = ""
    mode: Optional[str] = "ai"
    count: Optional[int] = 10


@app.post("/api/ai/spin")
def spin_content_endpoint(payload: SpinRequestPayload):
    """API sinh các biến thể spin câu từ tự nhiên bằng AI cho bài viết BĐS/CHDV (hỗ trợ tới 10 biến thể)"""
    from ai_spin_helper import generate_spin_variants
    content = (payload.content or "").strip()
    if len(content) < 10:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Nội dung bài viết quá ngắn, vui lòng nhập ít nhất 10 ký tự!"})

    variants = generate_spin_variants(
        content=content,
        template_name=payload.template_name or "",
        district=payload.district or "",
        mode=payload.mode or "ai",
        count=payload.count or 10
    )
    return JSONResponse(content={"status": "ok", "variants": variants})


class SaveCustomTemplatePayload(BaseModel):
    name: str
    district: Optional[str] = None
    content: str = ""
    images: Optional[List[ImageUploadPayload]] = None
    spin_variants: Optional[List[str]] = None


@app.post("/api/templates/create")
def create_custom_template_endpoint(payload: SaveCustomTemplatePayload):
    """Tạo mẫu bài viết mới kèm ảnh và lưu vĩnh viễn trên máy Mac"""
    clean_name = payload.name.strip()
    if not clean_name:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Vui lòng nhập tên mẫu bài viết"})

    district = (payload.district or "").strip()
    from district_helper import identify_districts
    detected = identify_districts(clean_name, "", payload.content)
    if detected:
        name_lower = clean_name.lower()
        matched_in_name = False
        for d in detected:
            d_short = d.lower().replace("quận", "q").replace(" ", "")
            if d.lower() in name_lower or d_short in name_lower or (d == "Quận 10" and ("q10" in name_lower or "quận 10" in name_lower)):
                district = d
                matched_in_name = True
                break
        if not matched_in_name and (not district or district == "Chưa phân loại"):
            district = detected[0]
    if not district:
        district = "Chưa phân loại"

    templates = load_templates_cache()
    existing_idx = None
    for idx, t in enumerate(templates):
        if t.get("name", "").strip().lower() == clean_name.lower():
            existing_idx = idx
            break

    spin_variants = payload.spin_variants or []
    if not spin_variants and len(payload.content.strip()) >= 10:
        try:
            from ai_spin_helper import generate_spin_variants
            gen_vars = generate_spin_variants(
                content=payload.content.strip(),
                template_name=clean_name,
                district=district,
                mode="ai",
                count=10
            )
            spin_variants = [v["text"] for v in gen_vars if isinstance(v, dict) and "text" in v]
        except Exception as e:
            print(f"Auto spin on template create error: {e}")

    template_entry = {
        "name": clean_name,
        "info": f"Tự tạo · {district}",
        "district": district,
        "full_text": payload.content.strip(),
        "spin_variants": spin_variants
    }

    if existing_idx is not None:
        templates.pop(existing_idx)
    templates.insert(0, template_entry)

    save_templates_cache(templates)

    # Lưu ảnh nếu có gửi kèm (thay thế sạch sẽ bộ ảnh cũ nếu là ghi đè mẫu, tránh cộng dồn)
    if payload.images:
        folder = get_template_folder(clean_name)
        if existing_idx is not None:
            for old_f in os.listdir(folder):
                old_path = os.path.join(folder, old_f)
                if os.path.isfile(old_path) and not old_f.startswith("."):
                    try:
                        os.remove(old_path)
                    except Exception:
                        pass
        saved_imgs_count = 0
        for item in payload.images:
            try:
                tier = getattr(item, "tier", None) or "tier2"
                fname = normalize_filename_with_tier(os.path.basename(item.filename), tier)
                save_path = os.path.join(folder, fname)
                b64_str = item.data_base64
                if "," in b64_str:
                    b64_str = b64_str.split(",")[1]
                with open(save_path, "wb") as f:
                    f.write(base64.b64decode(b64_str))
                saved_imgs_count += 1
            except Exception as e:
                print(f"Error saving image: {e}")
        print(f"--> [create_custom_template] Successfully saved {saved_imgs_count} images for '{clean_name}'")

    photos = list_template_photos(clean_name)
    return {
        "status": "ok",
        "message": f"🎉 Đã lưu thành công mẫu '{clean_name}' ({district}) kèm {len(photos)} ảnh!",
        "template": template_entry,
        "photos_count": len(photos),
        "photos": photos
    }


class UpdateTemplatePayload(BaseModel):
    old_name: str
    new_name: str
    district: Optional[str] = None
    content: str = ""
    spin_variants: Optional[List[str]] = None


@app.post("/api/templates/update")
def update_custom_template_endpoint(payload: UpdateTemplatePayload):
    """Cập nhật nội dung, tên, quận và danh sách biến thể spin của mẫu bài viết"""
    old_name = payload.old_name.strip()
    new_name = payload.new_name.strip()
    if not old_name:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Thiếu tên mẫu cần sửa!"})
    if not new_name:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Tên mẫu bài viết không được để trống!"})

    templates = load_templates_cache()
    target_idx = None
    for idx, t in enumerate(templates):
        if t.get("name", "").strip().lower() == old_name.lower():
            target_idx = idx
            break

    if target_idx is None:
        return JSONResponse(status_code=404, content={"status": "error", "message": f"Không tìm thấy mẫu '{old_name}'!"})

    district = (payload.district or "").strip()
    if not district:
        from district_helper import identify_districts
        detected = identify_districts(new_name, "", payload.content)
        district = detected[0] if detected else "Chưa phân loại"

    # Nếu đổi tên mẫu, đổi tên folder ảnh tương ứng
    if old_name.lower() != new_name.lower():
        old_folder = get_template_folder(old_name)
        new_folder = get_template_folder(new_name)
        if os.path.exists(old_folder) and not os.path.exists(new_folder):
            try:
                os.rename(old_folder, new_folder)
            except Exception as e:
                print(f"Error renaming template photo folder: {e}")

    cur_spin = payload.spin_variants if payload.spin_variants is not None else templates[target_idx].get("spin_variants", [])
    if not cur_spin and len(payload.content.strip()) >= 10:
        try:
            from ai_spin_helper import generate_spin_variants
            gen_vars = generate_spin_variants(
                content=payload.content.strip(),
                template_name=new_name,
                district=district,
                mode="ai",
                count=10
            )
            cur_spin = [v["text"] for v in gen_vars if isinstance(v, dict) and "text" in v]
        except Exception as e:
            print(f"Auto spin on template update error: {e}")

    updated_entry = {
        "name": new_name,
        "info": f"Tự tạo · {district}",
        "district": district,
        "full_text": payload.content.strip(),
        "spin_variants": cur_spin
    }
    templates[target_idx] = updated_entry
    save_templates_cache(templates)

    photos = list_template_photos(new_name)
    return {
        "status": "ok",
        "message": f"🎉 Đã cập nhật thành công mẫu '{new_name}'!",
        "template": updated_entry,
        "photos_count": len(photos),
        "photos": photos
    }


class DeleteTemplatePayload(BaseModel):
    name: str
    delete_images: bool = False


@app.post("/api/templates/delete")
def delete_custom_template_endpoint(payload: DeleteTemplatePayload):
    """Xóa mẫu bài viết và bộ ảnh tương ứng"""
    clean_name = payload.name.strip()
    templates = load_templates_cache()
    new_templates = [t for t in templates if t.get("name", "").strip().lower() != clean_name.lower()]
    save_templates_cache(new_templates)

    if payload.delete_images:
        import shutil
        folder = get_template_folder(clean_name)
        if os.path.exists(folder):
            try:
                shutil.rmtree(folder)
            except Exception as e:
                print(f"Error removing folder: {e}")

    return {
        "status": "ok",
        "message": f"🗑️ Đã xóa mẫu '{clean_name}' thành công!",
        "templates": new_templates
    }


@app.get("/api/templates/all-with-photos")
def get_all_templates_with_photos():
    """Lấy toàn bộ mẫu kèm danh sách ảnh đã lưu vĩnh viễn của từng mẫu"""
    from district_helper import identify_districts
    templates = load_templates_cache()
    result = []
    for t in templates:
        name = t["name"] if isinstance(t, dict) else str(t)
        info = t.get("info", "") if isinstance(t, dict) else ""
        content = t.get("full_text", "") if isinstance(t, dict) else ""
        district = t.get("district", "") if isinstance(t, dict) else ""
        if not district:
            detected = identify_districts(name, "", content)
            district = detected[0] if detected else "Chưa phân loại"
        photos = list_template_photos(name)
        spin_variants = t.get("spin_variants", []) if isinstance(t, dict) else []
        result.append({
            "name": name,
            "info": info,
            "district": district,
            "content": content,
            "spin_variants": spin_variants,
            "photos_count": len(photos),
            "photos": photos
        })
    return {"status": "ok", "templates": result}


@app.get("/api/template/photos")
def get_template_photos(name: str):
    photos = list_template_photos(name)
    return {
        "status": "ok",
        "template_name": name,
        "photos": photos,
        "count": len(photos),
        "tiered": {
            "tier1": [p for p in photos if p.get("tier") == "tier1"],
            "tier2": [p for p in photos if p.get("tier") == "tier2"],
            "tier3": [p for p in photos if p.get("tier") == "tier3"],
        }
    }


@app.post("/api/template/photos")
def save_template_photos(payload: TemplatePhotoUploadPayload):
    folder = get_template_folder(payload.template_name)
    default_tier = payload.tier or "tier2"
    for item in payload.images:
        try:
            tier = getattr(item, "tier", None) or default_tier
            fname = normalize_filename_with_tier(os.path.basename(item.filename), tier)
            save_path = os.path.join(folder, fname)
            b64_str = item.data_base64
            if "," in b64_str:
                b64_str = b64_str.split(",")[1]
            with open(save_path, "wb") as f:
                f.write(base64.b64decode(b64_str))
        except Exception as e:
            print(f"Error saving template photo: {e}")

    photos = list_template_photos(payload.template_name)
    return {
        "status": "ok",
        "photos": photos,
        "count": len(photos),
        "tiered": {
            "tier1": [p for p in photos if p.get("tier") == "tier1"],
            "tier2": [p for p in photos if p.get("tier") == "tier2"],
            "tier3": [p for p in photos if p.get("tier") == "tier3"],
        }
    }


@app.post("/api/template/photos/move-tier")
def move_template_photo_tier(payload: TemplatePhotoMoveTierPayload):
    folder = get_template_folder(payload.template_name)
    old_fname = os.path.basename(payload.filename)
    target_tier = payload.target_tier.lower()
    if target_tier not in ["tier1", "tier2", "tier3"]:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Target tier không hợp lệ (phải là tier1, tier2 hoặc tier3)"})

    old_path = os.path.join(folder, old_fname)
    if not os.path.exists(old_path):
        return JSONResponse(status_code=404, content={"status": "error", "message": f"Không tìm thấy ảnh '{old_fname}'"})

    new_fname = normalize_filename_with_tier(old_fname, target_tier)
    new_path = os.path.join(folder, new_fname)
    if old_path != new_path:
        try:
            os.rename(old_path, new_path)
        except Exception as e:
            return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi đổi nhóm ảnh: {e}"})

    photos = list_template_photos(payload.template_name)
    return {
        "status": "ok",
        "message": f"Đã chuyển ảnh sang {get_tier_label(target_tier)}!",
        "new_filename": new_fname,
        "photos": photos,
        "count": len(photos),
        "tiered": {
            "tier1": [p for p in photos if p.get("tier") == "tier1"],
            "tier2": [p for p in photos if p.get("tier") == "tier2"],
            "tier3": [p for p in photos if p.get("tier") == "tier3"],
        }
    }


@app.post("/api/template/photos/delete")
def delete_template_photo(payload: TemplatePhotoDeletePayload):
    folder = get_template_folder(payload.template_name)
    target = os.path.join(folder, os.path.basename(payload.filename))
    if os.path.exists(target):
        try:
            os.remove(target)
        except Exception as e:
            print(f"Error removing photo: {e}")
    photos = list_template_photos(payload.template_name)
    return {
        "status": "ok",
        "photos": photos,
        "count": len(photos),
        "tiered": {
            "tier1": [p for p in photos if p.get("tier") == "tier1"],
            "tier2": [p for p in photos if p.get("tier") == "tier2"],
            "tier3": [p for p in photos if p.get("tier") == "tier3"],
        }
    }


@app.post("/api/template/photos/clear")
def clear_template_photos(payload: TemplateClearPhotosPayload):
    folder = get_template_folder(payload.template_name)
    if os.path.exists(folder):
        for fname in os.listdir(folder):
            fpath = os.path.join(folder, fname)
            if os.path.isfile(fpath):
                try:
                    os.remove(fpath)
                except Exception:
                    pass
    return {"status": "ok", "message": f"Đã xóa toàn bộ ảnh của mẫu '{payload.template_name}'"}


@app.get("/api/template-photo/{folder_name}/{filename}")
def serve_template_photo(folder_name: str, filename: str):
    # Chặn đọc file ngoài thư mục ảnh (vd: folder_name=".." -> config.json)
    base = os.path.realpath(TEMPLATE_IMAGES_DIR)
    fpath = os.path.realpath(os.path.join(base, folder_name, filename))
    if (
        fpath.startswith(base + os.sep)
        and os.path.isfile(fpath)
        and fpath.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
    ):
        return FileResponse(fpath)
    return JSONResponse(status_code=404, content={"message": "Photo not found"})


@app.post("/api/upload-images")
def upload_images(images: List[ImageUploadPayload]):
    """Nhận ảnh base64 và lưu vào thư mục uploads/"""
    saved_paths = []
    for item in images:
        try:
            filename = os.path.basename(item.filename)
            save_path = os.path.join(UPLOAD_DIR, filename)
            b64_str = item.data_base64
            if "," in b64_str:
                b64_str = b64_str.split(",")[1]
            with open(save_path, "wb") as f:
                f.write(base64.b64decode(b64_str))
            saved_paths.append(save_path)
        except Exception as e:
            print(f"Error saving image {item.filename}: {e}")
    return {"status": "ok", "saved_paths": saved_paths}


class FacebookLoginPayload(BaseModel):
    fb_account: Optional[str] = ""
    fb_password: Optional[str] = ""


@app.post("/api/facebook/auto-login")
def auto_login_fb(payload: Optional[FacebookLoginPayload] = None):
    """Tự động đăng nhập Facebook ngầm bằng tài khoản & mật khẩu đã lưu"""
    cfg = load_app_config()
    if payload and payload.fb_account:
        cfg["fb_account"] = payload.fb_account.strip()
    if payload and payload.fb_password:
        cfg["fb_password"] = payload.fb_password.strip()
    save_app_config(cfg)

    fb_acc = cfg.get("fb_account", "").strip()
    fb_pwd = cfg.get("fb_password", "").strip()

    if not fb_acc or not fb_pwd:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Vui lòng nhập Email/SĐT và Mật khẩu Facebook trước."})

    clean_singleton_lock()
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_login():
            await bot.connect(headless=True)
            page = await bot.context.new_page()
            await page.goto("https://www.facebook.com", wait_until="domcontentloaded")
            success = await bot.ensure_facebook_logged_in(page)
            await page.close()
            await bot.disconnect()
            return success

        ok = loop.run_until_complete(do_login())
        if ok:
            return {"status": "ok", "message": f"🎉 Tự động đăng nhập Facebook thành công cho tài khoản {fb_acc}!"}
        else:
            return JSONResponse(status_code=400, content={"status": "error", "message": "Không thể đăng nhập. Vui lòng kiểm tra lại Email/SĐT và Mật khẩu Facebook."})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi đăng nhập: {str(e)}"})
    finally:
        loop.close()


@app.post("/api/facebook/login")
def open_fb_login():
    """Mở cửa sổ Chrome thật trên macOS để đăng nhập Facebook 1 lần duy nhất"""
    stop_campaign_internal()
    clean_singleton_lock()

    from multi_account_manager import launch_native_chrome_for_account
    ok = launch_native_chrome_for_account("nick1")
    if ok:
        return {"status": "ok", "message": "Đang mở cửa sổ Google Chrome trên màn hình. Hãy đăng nhập Facebook trong cửa sổ đó!"}
    return JSONResponse(status_code=500, content={"status": "error", "message": "Không thể mở Google Chrome."})


@app.post("/api/facebook/launch-native-chrome")
def launch_native_chrome():
    """Mở Chrome thật trên macOS để đăng nhập Facebook 1 lần duy nhất"""
    stop_campaign_internal()
    clean_singleton_lock()

    from multi_account_manager import launch_native_chrome_for_account
    ok = launch_native_chrome_for_account("nick1")
    if ok:
        return {
            "status": "ok",
            "message": "Đã mở Google Chrome! Đăng nhập xong bạn có thể đóng cửa sổ Chrome lại để bot hoạt động."
        }
    return JSONResponse(status_code=500, content={"status": "error", "message": "Không thể mở Google Chrome."})


@app.post("/api/facebook/sync-safari")
async def sync_facebook_from_safari_endpoint():
    """Tự động đồng bộ cookie Facebook từ Safari sang bot 1-click"""
    from bot_engine import get_safari_facebook_cookies
    safari_cookies = get_safari_facebook_cookies()
    if not safari_cookies:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Không tìm thấy phiên Facebook trên Safari. Hãy đảm bảo bạn đã mở Facebook trên Safari!"})

    stop_campaign_internal()
    clean_singleton_lock()
    try:
        p = await async_playwright().start()
        # BUGFIX/VM: 'channel="chrome"' không tồn tại trên VPS -> phải có fallback về Chromium,
        # đồng thời thêm --no-sandbox (bắt buộc khi chạy bằng root trên Linux).
        launch_kwargs = dict(
            user_data_dir=CHROME_USER_DATA_DIR,
            headless=True,
            permissions=["clipboard-read", "clipboard-write"],
            ignore_default_args=["--enable-automation"],
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage",
                  "--no-first-run", "--no-default-browser-check"]
        )
        try:
            ctx = await p.chromium.launch_persistent_context(channel="chrome", **launch_kwargs)
        except Exception:
            ctx = await p.chromium.launch_persistent_context(**launch_kwargs)
        await ctx.add_cookies(safari_cookies)
        page = await ctx.new_page()
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        curr_url = page.url.lower()

        logged_in = ("login" not in curr_url and "checkpoint" not in curr_url)
        await ctx.close()
        await p.stop()
        clean_singleton_lock()

        if logged_in:
            add_tracker_log("🎉 ĐÃ TỰ ĐỘNG ĐỒNG BỘ NICK FACEBOOK TỪ SAFARI THÀNH CÔNG!")
            update_tracker(
                is_running=False,
                location="Sẵn sàng",
                need_fb_login=False,
                action_detail="✅ Đã đồng bộ Facebook từ Safari thành công! Bạn có thể bấm 'Bắt đầu đăng' ngay bây giờ."
            )
            return {"status": "ok", "message": "🎉 Đã tự động đồng bộ Facebook từ Safari thành công 100%!"}
        else:
            return JSONResponse(status_code=400, content={"status": "error", "message": "Không thể đăng nhập bằng phiên Safari."})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi đồng bộ: {e}"})



@app.get("/api/health")
async def api_health():
    """Health check cho Chrome Extension và Dashboard"""
    return {"status": "ok", "app": "tyrabisa", "version": "2.0.0"}


class ExtensionSyncPayload(BaseModel):
    platform: str = "facebook"
    label: Optional[str] = "nick1"
    cookies: Dict[str, Any] = {}
    userAgent: Optional[str] = ""
    mode: Optional[str] = "create"
    accountId: Optional[str] = None


@app.post("/api/extension/sync")
async def sync_cookies_from_extension(payload: ExtensionSyncPayload):
    """
    Nhận cookie trực tiếp từ Chrome Extension (RevidAPI Social / Tyra Extension).
    - Lưu vào session_cache/{account_id}_session.json chuẩn bảo mật.
    - Cập nhật accounts_config.json với trạng thái LOGGED_IN.
    - Bỏ qua hoàn toàn 100% login Playwright, CAPTCHA, 2FA.
    """
    from session_manager import save_session
    from multi_account_manager import modify_accounts_config, load_accounts_config

    raw_label = (payload.label or payload.accountId or "").lower().strip().replace(" ", "")

    cookies_dict = payload.cookies or {}
    if not cookies_dict:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Không nhận được cookie nào từ extension."})

    c_user = str(cookies_dict.get("c_user", "")).strip()
    xs = str(cookies_dict.get("xs", "")).strip()

    if not c_user or not xs:
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": "Thiếu cookie c_user hoặc xs. Hãy đảm bảo bạn đã đăng nhập Facebook trên Chrome."
        })

    # Đồng bộ thông minh: Ưu tiên khớp UID thực tế theo accounts_config.json trước tiên để tránh chọn nhầm nhãn trên extension
    accounts = load_accounts_config()
    matched = next((a["id"] for a in accounts if str(a.get("c_user", "")).strip() == c_user), None)
    if matched:
        account_id = matched
    elif raw_label in ["nick1", "nick2", "nick3"]:
        account_id = raw_label
    else:
        # Chọn slot đầu tiên chưa đăng nhập
        avail = next((a["id"] for a in accounts if not a.get("is_logged_in")), None)
        account_id = avail or (raw_label if raw_label else "nick1")

    cookie_list = [
        {
            "name": str(k),
            "value": str(v),
            "domain": ".facebook.com",
            "path": "/",
            "expires": int(time.time()) + 30 * 86400,
            "httpOnly": False,
            "secure": True,
        }
        for k, v in cookies_dict.items()
    ]

    saved = save_session(account_id, cookie_list, c_user=c_user)
    if not saved:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Không thể lưu session cho {account_id}."})

    try:
        def _updater(accs):
            found = False
            for a in accs:
                if a.get("id") == account_id:
                    a["is_logged_in"] = True
                    a["status"] = "LOGGED_IN"
                    a["status_label"] = "Đang hoạt động (Đồng bộ qua Extension)"
                    a["c_user"] = c_user
                    found = True
                    break
            if not found:
                accs.append({
                    "id": account_id,
                    "name": f"Tài khoản {account_id.upper()}",
                    "is_logged_in": True,
                    "status": "LOGGED_IN",
                    "status_label": "Đang hoạt động (Đồng bộ qua Extension)",
                    "c_user": c_user,
                })
            return accs
        modify_accounts_config(_updater)
    except Exception as e:
        logger.warning(f"Không thể cập nhật accounts_config: {e}")

    logger.info(f"✅ [ExtensionSync] Đã đồng bộ thành công cookie cho {account_id} (UID: {c_user})")

    # Nếu đang chạy trên máy Mac (darwin) và là phiên thật -> tự động đẩy tiếp sang VPS 24/7 ở nền
    if sys.platform == "darwin" and not str(account_id).startswith("test_") and not str(xs).startswith("mock_"):
        vps_url = os.environ.get("TYRA_VPS_URL", "http://165.101.46.97:8501").rstrip("/")
        forward_body = payload.dict() if hasattr(payload, "dict") else payload.model_dump()
        forward_body["label"] = account_id

        def _forward_to_vps():
            try:
                import requests
                r = requests.post(f"{vps_url}/api/extension/sync", json=forward_body, timeout=8)
                logger.info(f"🚀 [ExtensionSync -> VPS] Đã đồng bộ {account_id} lên VPS ({r.status_code})")
            except Exception as ex:
                logger.warning(f"⚠️ [ExtensionSync -> VPS] Không thể tự đẩy lên VPS: {ex}")

        threading.Thread(target=_forward_to_vps, daemon=True).start()

    return {
        "status": "ok",
        "account_id": account_id,
        "c_user": c_user,
        "message": f"🎉 Đã đồng bộ cookie thành công cho {account_id.upper()} (UID: {c_user})!"
    }


class CookiePayload(BaseModel):
    account_id: Optional[str] = "nick1"
    cookie_str: Optional[str] = ""
    c_user: Optional[str] = ""
    xs: Optional[str] = ""


@app.post("/api/facebook/import-cookie")
@app.post("/api/accounts/import-cookie")
async def import_facebook_cookie(payload: CookiePayload):
    """Nạp cookie Facebook trực tiếp cho từng nick (bỏ qua 100% CAPTCHA, mật khẩu, 2FA)"""
    from multi_account_manager import (
        get_account_profile_path,
        clean_singleton_lock_for_dir,
        load_accounts_config,
        save_accounts_config,
        modify_accounts_config,
    )

    acc_id = payload.account_id or "nick1"
    target_dir = get_account_profile_path(acc_id)
    os.makedirs(target_dir, exist_ok=True)

    cookie_str = (payload.cookie_str or "").strip()
    c_user = (payload.c_user or "").strip()
    xs = (payload.xs or "").strip()

    if not cookie_str and c_user and xs:
        cookie_str = f"c_user={c_user}; xs={xs};"

    if not cookie_str:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Vui lòng nhập c_user & xs hoặc dán chuỗi cookie Facebook!"})

    cookies_to_add = []
    if cookie_str.startswith("[") and cookie_str.endswith("]"):
        try:
            parsed = json.loads(cookie_str)
            for item in parsed:
                cookies_to_add.append({
                    "name": item.get("name"),
                    "value": item.get("value"),
                    "domain": item.get("domain", ".facebook.com"),
                    "path": item.get("path", "/")
                })
        except Exception as e:
            return JSONResponse(status_code=400, content={"status": "error", "message": f"Cookie JSON không hợp lệ: {e}"})
    else:
        parts = cookie_str.split(";")
        for part in parts:
            if "=" in part:
                k, v = part.strip().split("=", 1)
                cookies_to_add.append({
                    "name": k.strip(),
                    "value": v.strip(),
                    "domain": ".facebook.com",
                    "path": "/"
                })

    has_cuser = any(c["name"] == "c_user" for c in cookies_to_add)
    has_xs = any(c["name"] == "xs" for c in cookies_to_add)
    if not (has_cuser and has_xs):
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": "Chuỗi cookie thiếu 'c_user' hoặc 'xs'. Vui lòng sao chép đầy đủ cookie Facebook của bạn!"
        })

    extracted_c_user = next((c["value"] for c in cookies_to_add if c["name"] == "c_user"), "")

    stop_campaign_internal()
    clean_singleton_lock_for_dir(target_dir)
    try:
        p = await async_playwright().start()
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=target_dir,
            headless=True,
            permissions=["clipboard-read", "clipboard-write"],
            ignore_default_args=["--enable-automation"],
            args=["--no-first-run", "--no-default-browser-check"]
        )
        # 1. Xác định UID mong đợi từ cấu hình trước khi nạp cookie
        curr_accs = load_accounts_config()
        target_acc = next((a for a in curr_accs if a.get("id") == acc_id), None)
        expected_uid = str(target_acc.get("c_user", "") or "").strip() if target_acc else ""

        # Lọc bỏ cookie ràng buộc THIẾT BỊ (wd/datr/sb/fr/...) trước khi nạp.
        # Lý do: cookie này gắn với 1 fingerprint + 1 IP cụ thể. Nạp vào profile
        # ở máy/IP khác -> Facebook coi là "phiên bị nhân bản" -> thu hồi xs
        # sau vài ngày. Chỉ nạp nhóm ĐỊNH DANH PHIÊN (c_user, xs, ...).
        try:
            from session_manager import portable_session_cookies
            _before = len(cookies_to_add)
            cookies_to_add = portable_session_cookies(cookies_to_add)
            if len(cookies_to_add) < _before:
                print(f"🛡️ [CookieImport] Đã loại bỏ {_before - len(cookies_to_add)} cookie thiết bị "
                      f"(wd/datr/sb/fr) để tránh bị Facebook thu hồi phiên.")
        except Exception as _filt_err:
            print(f"⚠️ [CookieImport] Không lọc được cookie thiết bị: {_filt_err}")

        await ctx.add_cookies(cookies_to_add)
        page = await ctx.new_page()
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
        await page.wait_for_timeout(2000)

        # 2. Lấy actual c_user từ đúng browser context của account đó
        actual_cookies = await ctx.cookies("https://www.facebook.com")
        actual_c_user = next((str(c.get("value", "")).strip() for c in actual_cookies if c.get("name") == "c_user"), "")

        # 3. Kiểm tra trạng thái đăng nhập thực tế dựa trên UI/DOM
        from bot_engine import TyraFacebookBot, FacebookLoginStatus
        login_st = FacebookLoginStatus.UNKNOWN
        try:
            bot = TyraFacebookBot()
            login_st = await bot.get_login_status(page, timeout_ms=5000)
        except Exception:
            curr_url = page.url.lower()
            if "login" in curr_url:
                login_st = FacebookLoginStatus.LOGGED_OUT
            elif "checkpoint" in curr_url:
                login_st = FacebookLoginStatus.NEEDS_VERIFICATION
            else:
                has_avatar = await page.locator("div[role='banner'] svg, div[role='navigation'] img, div[aria-label*='Trang cá nhân'], div[aria-label*='Account']").count() > 0
                login_st = FacebookLoginStatus.LOGGED_IN if has_avatar else FacebookLoginStatus.UNKNOWN

        await ctx.close()
        await p.stop()
        clean_singleton_lock_for_dir(target_dir)

        # 4. Đánh giá trạng thái và UID một cách fail-closed
        if login_st == FacebookLoginStatus.NEEDS_VERIFICATION:
            def _updater_2fa(accs):
                for a in accs:
                    if a.get("id") == acc_id:
                        a["status"] = "NEEDS_VERIFICATION"
                        a["status_label"] = "Yêu cầu xác minh 2FA / Checkpoint"
                        a["is_logged_in"] = False
                        break
                return accs
            modify_accounts_config(_updater_2fa)
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": "Facebook yêu cầu xác minh bảo mật (2FA / Checkpoint / Xác minh danh tính). Đã đánh dấu NEEDS_VERIFICATION."
            })

        if login_st != FacebookLoginStatus.LOGGED_IN:
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": f"Cookie không thể đăng nhập hoặc chưa đủ bằng chứng UI (Trạng thái: {login_st.name}). Không thể cấp trạng thái READY."
            })

        # 5. Nếu Facebook UI xác nhận LOGGED_IN -> Kiểm tra tính khớp UID
        if not actual_c_user:
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": "Facebook UI mở thành công nhưng không tìm thấy cookie UID (c_user) trong context. Không thể cấp READY."
            })

        # So sánh actual UID và expected UID (Không dùng UID cookie để tự động ghi đè expected UID)
        if expected_uid and actual_c_user != expected_uid:
            def _updater_mismatch(accs):
                for a in accs:
                    if a.get("id") == acc_id:
                        a["status"] = "needs_check"
                        a["status_label"] = "Cần kiểm tra: UID không khớp phiên"
                        a["is_logged_in"] = False
                        break
                return accs
            modify_accounts_config(_updater_mismatch)
            try:
                from bot_engine import bot_engine_instance
                bot_engine_instance.account_login_statuses[acc_id] = FacebookLoginStatus.ACCOUNT_MISMATCH
            except Exception:
                pass
            add_tracker_log(f"🚨 [UID MISMATCH] Nạp cookie cho {acc_id.upper()} thất bại: UID cookie ({actual_c_user}) khác UID cấu hình ({expected_uid})!")
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": f"UID trong cookie ({actual_c_user}) KHÔNG khớp với cấu hình của {acc_id.upper()} ({expected_uid}). Đã đánh dấu needs_check để bảo vệ tài khoản!"
            })

        # 6. Kiểm tra First-Time Enrollment (Ngăn chặn TOFU và gán sai UID)
        if not expected_uid:
            def _updater_unverified(accs):
                for a in accs:
                    if a.get("id") == acc_id:
                        a["status"] = "pending_enrollment"
                        a["status_label"] = "Chờ xác nhận danh tính lần đầu"
                        a["is_logged_in"] = False
                        break
                return accs
            modify_accounts_config(_updater_unverified)
            masked = f"{actual_c_user[:6]}***{actual_c_user[-3:]}" if len(actual_c_user) > 9 else "***"
            add_tracker_log(f"⚠️ [FIRST-TIME ENROLLMENT] {acc_id.upper()} chưa có UID cấu hình. UID thực tế: {masked}. Yêu cầu xác nhận danh tính qua confirm-enrollment.")
            return JSONResponse(status_code=202, content={
                "status": "pending_enrollment",
                "message": f"Tài khoản {acc_id.upper()} chưa có UID cấu hình. Phát hiện phiên Facebook có UID {masked}. Vui lòng xác nhận danh tính để cấp quyền READY.",
                "account_id": acc_id,
                "masked_uid": masked,
                "requires_confirmation": True
            })

        # 7. UID khớp + Facebook UI LOGGED_IN -> Cập nhật READY an toàn qua modify_accounts_config
        def _updater_ready(accs):
            for a in accs:
                if a.get("id") == acc_id:
                    a["status"] = "ready"
                    a["status_label"] = f"Đã đăng nhập (UID: {actual_c_user})"
                    a["is_logged_in"] = True
                    break
            return accs
        modify_accounts_config(_updater_ready)

        try:
            from session_manager import save_session
            save_session(acc_id, cookies_to_add, c_user=actual_c_user)
        except Exception as e_save:
            logger.warning(f"Không thể lưu session cache cho {acc_id}: {e_save}")

        add_tracker_log(f"🎉 NẠP COOKIE THÀNH CÔNG CHO {acc_id.upper()}! (UID: {actual_c_user})")
        return {"status": "ok", "message": f"Nạp Cookie thành công cho {acc_id.upper()}! Tài khoản Facebook đã sẵn sàng."}
    except Exception as e:
        clean_singleton_lock_for_dir(target_dir)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi nạp cookie: {e}"})


class ConfirmEnrollmentPayload(BaseModel):
    account_id: str
    confirmed_uid: str


@app.post("/api/accounts/confirm-enrollment")
async def confirm_enrollment_endpoint(payload: ConfirmEnrollmentPayload):
    acc_id = payload.account_id.lower().strip()
    confirmed_uid = str(payload.confirmed_uid).strip()
    if not acc_id or not confirmed_uid:
        return JSONResponse(status_code=400, content={"status": "error", "message": "account_id và confirmed_uid không được để trống."})

    from multi_account_manager import get_account_profile_path, modify_accounts_config, clean_singleton_lock_for_dir
    target_dir = get_account_profile_path(acc_id)
    clean_singleton_lock_for_dir(target_dir)

    p = None
    ctx = None
    try:
        p = await async_playwright().start()
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=target_dir,
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--window-size=1280,800"
            ]
        )

        actual_cookies = await ctx.cookies("https://www.facebook.com")
        actual_c_user = next((str(c.get("value", "")).strip() for c in actual_cookies if c.get("name") == "c_user"), "")

        page = await ctx.new_page()
        try:
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(2000)
        except Exception:
            pass

        from bot_engine import TyraFacebookBot, FacebookLoginStatus
        login_st = FacebookLoginStatus.UNKNOWN
        try:
            bot = TyraFacebookBot()
            login_st = await bot.get_login_status(page, timeout_ms=5000)
        except Exception:
            login_st = FacebookLoginStatus.UNKNOWN

        await ctx.close()
        await p.stop()
        clean_singleton_lock_for_dir(target_dir)

        if login_st != FacebookLoginStatus.LOGGED_IN:
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": f"Phiên Facebook không ở trạng thái LOGGED_IN (hiện tại: {login_st.name}). Từ chối xác nhận enrollment."
            })

        if not actual_c_user or actual_c_user != confirmed_uid:
            logger.warning(f"Audit: Enrollment confirmation rejected for {acc_id}: confirmed_uid={confirmed_uid} != actual_c_user={actual_c_user}")
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": f"UID xác nhận ({confirmed_uid}) KHÔNG khớp với UID thực tế trong context ({actual_c_user}). Giữ nguyên trạng thái chưa xác minh."
            })

        def _updater_enroll(accs):
            for a in accs:
                if a.get("id") == acc_id:
                    a["c_user"] = confirmed_uid
                    a["status"] = "ready"
                    a["status_label"] = f"Đã đăng nhập (UID: {confirmed_uid})"
                    a["is_logged_in"] = True
                    break
            return accs
        modify_accounts_config(_updater_enroll)

        try:
            from session_manager import save_session
            save_session(acc_id, actual_cookies, c_user=confirmed_uid)
        except Exception as e_save:
            logger.warning(f"Không thể lưu session cache cho {acc_id}: {e_save}")

        audit_msg = f"Account {acc_id} enrolled with confirmed UID {confirmed_uid}"
        logger.info(f"Audit: {audit_msg}")
        add_tracker_log(f"✅ [ENROLLMENT CONFIRMED] {audit_msg}")

        return {
            "status": "ok",
            "message": f"Xác nhận danh tính thành công cho {acc_id.upper()} (UID: {confirmed_uid}). Tài khoản đã sẵn sàng."
        }
    except Exception as e:
        if ctx:
            try:
                await ctx.close()
            except Exception:
                pass
        if p:
            try:
                await p.stop()
            except Exception:
                pass
        clean_singleton_lock_for_dir(target_dir)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi xác nhận enrollment: {e}"})


def stop_campaign_internal():
    global ACTIVE_BOT, CAMPAIGN_THREAD
    SCHEDULE_STOPPED.set()
    MATRIX_CONFIG_CHANGED.set()
    with ACTIVE_BOT_LOCK:
        if ACTIVE_BOT:
            ACTIVE_BOT.should_stop = True
    if CAMPAIGN_THREAD and CAMPAIGN_THREAD.is_alive():
        try:
            CAMPAIGN_THREAD.join(timeout=2.0)
        except Exception:
            pass
    with ACTIVE_BOT_LOCK:
        ACTIVE_BOT = None
    clean_singleton_lock()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    for dname in [".chrome_user_data", ".chrome_nick2", ".chrome_nick3"]:
        target = os.path.join(base_dir, dname)
        for fname in ["SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"]:
            fp = os.path.join(target, fname)
            if os.path.islink(fp) or os.path.exists(fp):
                try:
                    os.unlink(fp)
                except Exception:
                    pass
    stop_tracker("Chiến dịch đã được dừng.")


@app.post("/api/campaign/stop")
def stop_campaign():
    stop_campaign_internal()
    return {"status": "ok", "message": "Đã gửi tín hiệu dừng chiến dịch."}


@app.post("/api/campaign/start")
def start_campaign(payload: StartCampaignPayload):
    global ACTIVE_BOT, CAMPAIGN_THREAD

    # Bắt buộc headless=True trên Linux VPS không có DISPLAY/X11
    if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
        payload.headless = True

    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    actual_target = payload.max_groups
    if payload.selected_group_indices and len(payload.selected_group_indices) > 0:
        if actual_target <= 1 and len(payload.selected_group_indices) > 1:
            actual_target = len(payload.selected_group_indices)
        elif actual_target > len(payload.selected_group_indices):
            actual_target = len(payload.selected_group_indices)

    reset_tracker(total_target=actual_target)

    def campaign_worker():
        global ACTIVE_BOT

        # Chuẩn hóa danh sách các khung giờ hẹn
        schedule_slots = []
        if payload.schedule_times and len(payload.schedule_times) > 0:
            schedule_slots = [t.strip() for t in payload.schedule_times if t and t.strip()]
        elif payload.schedule_time:
            schedule_slots = [payload.schedule_time.strip()]

        async def run_single_session():
            bot = TyraFacebookBot()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = bot

            target_acc = (payload.account_id or "nick1").lower().strip()
            add_tracker_log(f"👤 Kích hoạt chiến dịch với tài khoản: {target_acc.upper()}")

            try:
                connected = await bot.connect(headless=payload.headless, account_id=target_acc)
                if not connected:
                    add_tracker_log(f"❌ Không thể kết nối trình duyệt cho {target_acc.upper()}. Vui lòng thử lại.")
                    return

                # Bước 1: Mẫu nội dung
                active_images = payload.image_paths or []
                session_target = actual_target
                if payload.stages and len(payload.stages) > 0:
                    session_target = sum(int(s.get("max_groups", 5)) for s in payload.stages)
                    GLOBAL_TRACKER["total_target"] = session_target
                    mode_label = "🔄 Xen kẽ vòng tròn (Chống spam tối đa)" if payload.route_mode == "round_robin" else "➡️ Tuần tự từng quận"
                    add_tracker_log(f"🌟 KÍCH HOẠT LỘ TRÌNH ĐĂNG THEO QUẬN ({len(payload.stages)} chặng, tổng {session_target} nhóm · {mode_label}):")
                    for s_idx, st in enumerate(payload.stages):
                        add_tracker_log(f"   📍 Chặng {s_idx + 1}: {st['district']} ➔ Mẫu: '{st['template_name']}' ({st.get('max_groups', 5)} nhóm)")
                    first_tpl = payload.stages[0]["template_name"]
                    canonical_tpl = find_canonical_template(first_tpl)
                    if canonical_tpl:
                        add_tracker_log(f"🏠 Sử dụng Mẫu Kho Mẫu Nội Bộ (Local): '{canonical_tpl.get('name')}'")
                    else:
                        await bot.select_template_on_tyra(first_tpl)
                    saved_photos = list_template_photos(first_tpl)
                    active_images = [p["filepath"] for p in saved_photos]
                elif payload.is_multi_template and payload.district_template_map:
                    add_tracker_log(f"🌟 KÍCH HOẠT CHIẾN DỊCH ĐA MẪU THEO QUẬN ({len(payload.district_template_map)} quận):")
                    for d, t in payload.district_template_map.items():
                        add_tracker_log(f"   📍 {d} ➔ Mẫu: '{t}'")
                    first_tpl = list(payload.district_template_map.values())[0]
                    canonical_tpl = find_canonical_template(first_tpl)
                    if canonical_tpl:
                        add_tracker_log(f"🏠 Sử dụng Mẫu Kho Mẫu Nội Bộ (Local): '{canonical_tpl.get('name')}'")
                    else:
                        await bot.select_template_on_tyra(first_tpl)
                    saved_photos = list_template_photos(first_tpl)
                    active_images = [p["filepath"] for p in saved_photos]
                elif payload.use_saved_template and payload.selected_template_name:
                    canonical_tpl = find_canonical_template(payload.selected_template_name)
                    if canonical_tpl:
                        add_tracker_log(f"🏠 Sử dụng Mẫu Kho Mẫu Nội Bộ (Local): '{canonical_tpl.get('name')}'")
                    else:
                        add_tracker_log(f"📂 Chọn mẫu bài viết trên Tyrahome: '{payload.selected_template_name}'...")
                        await bot.select_template_on_tyra(payload.selected_template_name)
                    # Nếu chưa có ảnh gửi kèm, tự động nạp ảnh đã lưu của mẫu này
                    if not active_images:
                        saved_photos = list_template_photos(payload.selected_template_name)
                        active_images = [p["filepath"] for p in saved_photos]
                        if active_images:
                            add_tracker_log(f"📷 Đã nạp {len(active_images)} hình ảnh phòng của mẫu '{payload.selected_template_name}'.")
                elif payload.content.strip():
                    add_tracker_log("📝 Bắt đầu tạo mẫu mới và spin nội dung trên Tyrahome...")
                    await bot.create_template_and_spin(
                        template_name=payload.template_name or "Mẫu căn hộ",
                        content=payload.content,
                        image_paths=active_images,
                        spin_mode=payload.spin_mode
                    )

                # Bước 2: Đăng bài
                add_tracker_log("\n🚀 Bắt đầu chu trình lọc nhóm và đăng bài...")
                await bot.post_to_facebook_groups(
                    target_districts=payload.target_districts,
                    allow_general=payload.allow_general,
                    mandatory_always=payload.mandatory_always,
                    max_groups=session_target,
                    delay_min=payload.delay_min,
                    delay_max=payload.delay_max,
                    image_paths=active_images,
                    selected_group_names=payload.selected_group_names,
                    selected_group_indices=payload.selected_group_indices,
                    selected_template_name=payload.selected_template_name if payload.use_saved_template else None,
                    fallback_content=payload.content if not payload.use_saved_template else None,
                    is_multi_template=payload.is_multi_template,
                    district_template_map=payload.district_template_map,
                    stages=payload.stages,
                    route_mode=payload.route_mode,
                    enable_anti_fingerprint=payload.enable_anti_fingerprint,
                    account_id=target_acc
                )

                await bot.disconnect()
            except Exception as ex:
                add_tracker_log(f"⚠️ Sự cố chiến dịch: {ex}")
                stop_tracker(f"⚠️ Đã dừng do lỗi: {str(ex)[:45]}")
            finally:
                await bot.disconnect()
                with ACTIVE_BOT_LOCK:
                    ACTIVE_BOT = None

        # 1. Chạy ngay nếu không có khung giờ hẹn
        if not schedule_slots:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(run_single_session())
            finally:
                loop.close()
            return

        # 2. Hẹn giờ nhiều khung giờ tự động
        active_slots = list(set(schedule_slots))
        active_slots.sort()
        add_tracker_log(f"⏰ KÍCH HOẠT LỊCH HẸN NHIỀU KHUNG GIỜ ({len(active_slots)} khung: {', '.join(active_slots)}) · Lặp lại mỗi ngày: {'BẬT' if payload.schedule_repeat else 'TẮT'}")

        while not SCHEDULE_STOPPED.is_set():
            now = datetime.datetime.now()
            slot_candidates = []
            for t_str in active_slots:
                try:
                    th, tm = map(int, t_str.split(":"))
                    dt = now.replace(hour=th, minute=tm, second=0, microsecond=0)
                    diff_past = (now - dt).total_seconds()
                    if diff_past > 0:
                        if diff_past <= 50:
                            slot_candidates.append((now, t_str))
                            continue
                        else:
                            dt += datetime.timedelta(days=1)
                    slot_candidates.append((dt, t_str))
                except Exception:
                    pass

            if not slot_candidates:
                break

            slot_candidates.sort(key=lambda x: x[0])
            target_dt, next_slot = slot_candidates[0]
            wait_sec = (target_dt - now).total_seconds()
            mins_left = int(wait_sec // 60)
            is_tmr = (target_dt.date() > now.date())
            day_label = "ngày mai" if is_tmr else "hôm nay"

            add_tracker_log(f"⏳ Khung giờ chạy tiếp theo: {next_slot} ({day_label} lúc {target_dt.strftime('%H:%M')}) - Còn {mins_left} phút nữa.")
            update_tracker(
                is_running=True,
                status_text=f"⏰ Đang chờ hẹn giờ: {next_slot} ({mins_left}p)",
                action_detail=f"Tự động chạy vào lúc {next_slot} ({day_label}). Còn {mins_left} phút nữa."
            )

            # Chờ an toàn, cập nhật đếm ngược thời gian thực, phản hồi ngay lập tức nếu người dùng bấm Dừng
            while datetime.datetime.now() < target_dt:
                rem = (target_dt - datetime.datetime.now()).total_seconds()
                if rem <= 0:
                    break
                update_tracker(countdown=int(rem))
                if SCHEDULE_STOPPED.wait(timeout=min(1.0, rem)):
                    break

            update_tracker(countdown=0)

            if SCHEDULE_STOPPED.is_set():
                add_tracker_log("🛑 Đã hủy toàn bộ lịch hẹn theo yêu cầu.")
                break

            # Đến giờ hẹn! Kích hoạt phiên đăng
            add_tracker_log(f"\n=======================================================")
            add_tracker_log(f"🚀 ĐẾN KHUNG GIỜ HẸN: {next_slot}! BẮT ĐẦU ĐĂNG BÀI...")
            add_tracker_log(f"=======================================================")
            update_tracker(
                is_running=True,
                status_text=f"🚀 Đang chạy khung giờ {next_slot}...",
                action_detail=f"Đang tự động đăng bài cho khung {next_slot}..."
            )

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(run_single_session())
            finally:
                loop.close()

            if SCHEDULE_STOPPED.is_set():
                break

            if not payload.schedule_repeat:
                active_slots.remove(next_slot)
                if not active_slots:
                    add_tracker_log("🏁 Đã hoàn thành tất cả các khung giờ hẹn của đợt này!")
                    stop_tracker("Đã hoàn thành tất cả các khung giờ hẹn", is_done=True)
                    break
            else:
                add_tracker_log(f"✅ Hoàn thành đợt đăng {next_slot}. Bot chuyển sang chế độ chờ khung giờ tiếp theo...")
                time.sleep(5)  # Tránh trigger lại ngay trong cùng 1 giây

    CAMPAIGN_THREAD = threading.Thread(target=campaign_worker, daemon=True)
    CAMPAIGN_THREAD.start()

    return {"status": "ok", "message": "Chiến dịch đã được khởi động thành công!"}


class BatchKpiPayload(BaseModel):
    urls: Optional[List[str]] = None


@app.post("/api/campaign/submit-batch-kpi")
def submit_batch_kpi_endpoint(payload: Optional[BatchKpiPayload] = None):
    """Tự động điền link vào mục 'Báo bài hàng loạt' trên Tyrahome và bấm Báo X bài"""
    urls = []
    if payload and payload.urls:
        urls = [u.strip() for u in payload.urls if u and u.strip().startswith("http") and "my_pending_content" not in u]
    if not urls:
        urls = [
            r["post_url"].strip() for r in GLOBAL_TRACKER.get("results", [])
            if r.get("post_type") == "approved" and r.get("post_url") and "my_pending_content" not in r.get("post_url")
        ]

    if not urls:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Không có link bài viết công khai nào để báo bài hàng loạt!"})

    clean_singleton_lock()
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_batch():
            await bot.connect(headless=True)
            res = await bot.submit_batch_kpi_to_tyra(urls)
            await bot.disconnect()
            return res

        success = loop.run_until_complete(do_batch())
        if success:
            add_tracker_log(f"🎉 Đã nạp thành công {len(urls)} link bài viết vào mục Báo bài hàng loạt trên Tyrahome!")
            return {"status": "ok", "submitted_count": len(urls), "message": f"Đã báo KPI hàng loạt thành công cho {len(urls)} bài viết!"}
        else:
            return JSONResponse(status_code=500, content={"status": "error", "message": "Không thể bấm nút báo bài trên Tyrahome."})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi báo bài hàng loạt: {e}"})
    finally:
        loop.close()


_RECHECK_PENDING_LOCK = asyncio.Lock()


@app.post("/api/campaign/recheck-pending")
async def api_recheck_pending():
    """Kiểm tra ngay lập tức các bài viết đang chờ duyệt xem đã được Admin duyệt chưa"""
    if _RECHECK_PENDING_LOCK.locked():
        return {
            "status": "busy",
            "message": "Hệ thống đang rà soát các bài viết chờ duyệt, vui lòng đợi vài giây..."
        }

    pending = get_pending_tracker_results()
    if not pending:
        return {
            "status": "ok",
            "rechecked_count": 0,
            "approved_count": 0,
            "remaining_pending_count": 0,
            "rejected_or_expired_count": 0,
            "newly_approved": [],
            "message": "Hiện tại không có bài viết nào đang ở trạng thái Chưa duyệt."
        }

    async with _RECHECK_PENDING_LOCK:
        from multi_account_manager import load_accounts_config
        acc_map = {
            (a.get("id") or "").lower().strip(): (a.get("user_name") or a.get("name") or a.get("id") or "").strip()
            for a in (load_accounts_config() or []) if a.get("id")
        }
        nick_counts: Dict[str, int] = {}
        for item in pending:
            n_id = (item.get("nick_id") or "nick1").lower().strip()
            nick_counts[n_id] = nick_counts.get(n_id, 0) + 1
        checked_nicks = [
            {
                "nick_id": n_id,
                "label": f"{n_id.upper()} ({acc_map.get(n_id) or n_id})",
                "count": cnt,
            }
            for n_id, cnt in sorted(nick_counts.items())
        ]
        nicks_summary = ", ".join(f"{x['label']}: {x['count']} bài" for x in checked_nicks)
        add_tracker_log(f"🔄 Bắt đầu kiểm tra lại {len(pending)} bài chưa duyệt theo đúng nick [{nicks_summary}]...")

        newly_approved = []
        if ACTIVE_BOT and ACTIVE_BOT.is_running:
            try:
                newly_approved = await ACTIVE_BOT.recheck_pending_posts()
            except Exception as e:
                add_tracker_log(f"⚠️ Lỗi khi bot kiểm tra: {e}")
        else:
            clean_singleton_lock()
            bot = TyraFacebookBot()
            try:
                newly_approved = await bot.recheck_pending_posts()
            except Exception as e:
                add_tracker_log(f"⚠️ Lỗi khi khởi động kiểm tra: {e}")

        remaining_pending = get_pending_tracker_results()
        app_count = len(newly_approved)
        rem_count = len(remaining_pending)
        other_closed = max(0, len(pending) - app_count - rem_count)

        if app_count > 0:
            msg = f"🎉 Đã duyệt mới {app_count} bài [{nicks_summary}]! Còn {rem_count} bài đang chờ Admin duyệt."
        elif other_closed > 0:
            msg = f"ℹ️ Đã kiểm tra theo đúng nick [{nicks_summary}]: {other_closed} bài bị từ chối/hết hạn, còn {rem_count} bài chờ duyệt."
        else:
            msg = f"⏳ Đã kiểm tra theo đúng nick [{nicks_summary}]: Các bài vẫn đang chờ Admin duyệt."

        return {
            "status": "ok",
            "rechecked_count": len(pending),
            "approved_count": app_count,
            "remaining_pending_count": rem_count,
            "rejected_or_expired_count": other_closed,
            "checked_nicks": checked_nicks,
            "newly_approved": newly_approved,
            "message": msg
        }


@app.get("/api/tracker")
def get_tracker():
    from tracker import POST_HISTORY_FILE
    if os.path.exists(POST_HISTORY_FILE):
        try:
            with open(POST_HISTORY_FILE, "r", encoding="utf-8") as f:
                hist = json.load(f)
            hist_map = {}
            for h in hist:
                key = (h.get("nick_id"), h.get("clean_group_url"), h.get("template_name"))
                if key not in hist_map or h.get("posted_at_ts", 0) > hist_map[key].get("posted_at_ts", 0):
                    hist_map[key] = h
            for r in GLOBAL_TRACKER.get("results", []):
                key = (r.get("nick_id"), r.get("clean_group_url"), r.get("Mẫu bài viết"))
                matched = hist_map.get(key)
                if matched and matched.get("post_type") in ("approved", "rejected", "expired") and r.get("post_type") == "pending":
                    r["post_type"] = matched.get("post_type")
                    r["Trạng thái"] = matched.get("status", "✅ Đã duyệt tự động & Tính KPI")
                    if matched.get("url"):
                        r["url"] = matched.get("url")
                        r["Liên kết bài viết"] = matched.get("url")
                    if matched.get("post_id"):
                        r["post_id"] = matched.get("post_id")
                    if matched.get("rechecked_at"):
                        r["rechecked_at"] = matched.get("rechecked_at")
        except Exception:
            pass
    return GLOBAL_TRACKER


@app.get("/api/posts/history")
def get_posts_history_endpoint(nick_id: Optional[str] = None, slot_id: Optional[str] = None):
    """Lấy danh sách các bài viết Facebook đã đăng thành công hoặc đang chờ duyệt (hỗ trợ lọc theo nick hoặc khung giờ)"""
    from tracker import load_post_history
    posts = load_post_history(nick_id=nick_id, slot_id=slot_id)
    return {
        "status": "ok",
        "posts": posts,
        "count": len(posts),
        "nick_id": nick_id,
        "slot_id": slot_id
    }


@app.post("/api/logs/clear")
def clear_logs():
    GLOBAL_TRACKER["logs"].clear()
    update_tracker()
    return {"status": "ok"}


# =========================================================================
# MULTI-ACCOUNT & ENTERPRISE MATRIX MARKETING API
# =========================================================================

@app.get("/api/sessions/status")
def get_sessions_status_endpoint():
    """Trạng thái phiên đăng nhập bền vững của các nick (Session Keeper)"""
    from session_manager import (
        get_session_info, get_login_attempts, MAX_LOGIN_ATTEMPTS_24H
    )
    from multi_account_manager import load_accounts_config

    sessions = []
    for a in load_accounts_config():
        acc_id = a.get("id")
        info = get_session_info(acc_id)
        attempts = get_login_attempts(acc_id)
        info["account_id"] = acc_id
        info["name"] = a.get("name", acc_id.upper())
        info["login_attempts_24h"] = attempts
        info["max_attempts_24h"] = MAX_LOGIN_ATTEMPTS_24H
        info["is_blocked"] = attempts >= MAX_LOGIN_ATTEMPTS_24H
        info["account_status"] = a.get("status", "unknown")
        info["proxy_configured"] = bool(a.get("proxy"))
        sessions.append(info)

    # Trạng thái Watchdog (lần phục hồi / probe gần nhất)
    watchdog_state = {}
    wf_state_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "session_cache", "watchdog_state.json")
    if os.path.exists(wf_state_file):
        try:
            with open(wf_state_file, "r", encoding="utf-8") as f:
                watchdog_state = json.load(f) or {}
        except Exception:
            watchdog_state = {}

    for s in sessions:
        st = watchdog_state.get(s["account_id"], {}) or {}
        s["last_recovery"] = st.get("last_recovery")
        s["last_deep_probe"] = st.get("last_deep_probe")

    return {
        "status": "ok",
        "sessions": sessions,
        "total_alive": sum(1 for s in sessions if s.get("has_session") and not s.get("is_stale"))
    }


@app.post("/api/sessions/reset-guard")
def reset_session_guard_endpoint(payload: Optional[Dict[str, Any]] = None):
    """Xoá bộ đếm thử đăng nhập (sau khi người dùng đăng nhập tay thành công)"""
    from session_manager import reset_login_guard
    acc_id = (payload or {}).get("account_id")
    reset_login_guard(acc_id)
    return {"status": "ok", "message": f"Đã reset bộ đếm đăng nhập cho {acc_id or 'tất cả nick'}."}


@app.post("/api/sessions/clear")
def clear_session_endpoint(payload: Optional[Dict[str, Any]] = None):
    """Xoá cache phiên đã lưu của 1 nick"""
    from session_manager import clear_session
    acc_id = (payload or {}).get("account_id") or "nick1"
    clear_session(acc_id)
    return {"status": "ok", "message": f"Đã xoá cache phiên của {acc_id.upper()}."}


@app.get("/api/sessions/watchdog")
def watchdog_status_endpoint():
    """Trạng thái Session Watchdog + tình trạng phiên từng nick"""
    from session_manager import get_session_info, get_login_attempts, can_attempt_login
    from multi_account_manager import load_accounts_config

    state = {}
    wf_state_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "session_cache", "watchdog_state.json")
    if os.path.exists(wf_state_file):
        try:
            with open(wf_state_file, "r", encoding="utf-8") as f:
                state = json.load(f) or {}
        except Exception:
            state = {}

    items = []
    for a in load_accounts_config():
        acc_id = a.get("id", "")
        if not acc_id:
            continue
        info = get_session_info(acc_id)
        allowed, reason = can_attempt_login(acc_id)
        st = state.get(acc_id, {}) or {}
        items.append({
            "account_id": acc_id,
            "name": a.get("name", acc_id),
            "status": a.get("status", "not_logged_in"),
            "status_label": a.get("status_label", ""),
            "has_session": info.get("has_session", False),
            "c_user": info.get("c_user", ""),
            "session_age_minutes": info.get("age_minutes"),
            "is_stale": info.get("is_stale", False),
            "cookie_count": info.get("cookie_count", 0),
            "login_attempts_24h": get_login_attempts(acc_id),
            "can_attempt_login": allowed,
            "login_guard_reason": reason,
            "last_recovery": st.get("last_recovery"),
            "last_deep_probe": st.get("last_deep_probe"),
            "proxy_configured": bool(a.get("proxy")),
        })

    return {"status": "ok", "watchdog": items}


@app.post("/api/sessions/watchdog/run")
async def watchdog_run_endpoint(payload: Optional[Dict[str, Any]] = None):
    """Kích hoạt Session Watchdog kiểm tra/phục hồi phiên ngay lập tức"""
    from session_watchdog import check_all_once

    payload = payload or {}
    account_id = payload.get("account_id")

    try:
        if account_id:
            from session_watchdog import recover_session
            ok = await recover_session(account_id, deep=True)
            return {"status": "ok" if ok else "error",
                    "message": f"Đã phục hồi phiên {account_id.upper()}." if ok
                               else f"Không phục hồi được phiên {account_id.upper()}."}

        res = await check_all_once(deep=True)
        return {"status": "ok", "result": res,
                "message": "Đã chạy kiểm tra/phục hồi phiên cho tất cả nick."}
    except Exception as e:
        return {"status": "error", "message": f"Lỗi watchdog: {e}"}


@app.get("/api/bridge/status")
def bridge_status_endpoint():
    """Trạng thái Cookie Bridge: cookie đã export chưa, có proxy pool không."""
    from cookie_bridge import load_accounts_config, get_session_info, _load_bridge_pool

    items = []
    for a in load_accounts_config():
        acc_id = a.get("id", "")
        if not acc_id:
            continue
        info = get_session_info(acc_id)
        age = info.get("age_minutes")
        items.append({
            "account_id": acc_id,
            "has_session": bool(info.get("has_session")),
            "cookie_count": info.get("cookie_count", 0),
            "c_user": info.get("c_user") or "",
            "age_minutes": age,
            "age_text": f"{round(age)} phút trước" if age is not None else "—",
        })

    pool = _load_bridge_pool()
    return {"status": "ok", "bridge": items, "proxy_pool_size": len(pool)}


@app.get("/api/bridge/next")
async def bridge_next_endpoint(kind: Optional[str] = None, platform: Optional[str] = None):
    """
    Endpoint cho Extension Background worker thăm dò task (DM / Scan).
    Trả về task: null khi không có tác vụ nào đang chờ để tránh lỗi 404 cho Extension.
    """
    return {"status": "ok", "task": None}


@app.post("/api/bridge/result")
async def bridge_result_endpoint(payload: Dict[str, Any] = Body(...)):
    """Tiếp nhận kết quả thực thi task từ Extension"""
    return {"status": "ok", "message": "Result received"}


@app.post("/api/extension/leads")
async def extension_leads_endpoint(payload: Dict[str, Any] = Body(...)):
    """Tiếp nhận leads cào được từ Extension Scanner"""
    leads = payload.get("leads", []) if isinstance(payload, dict) else []
    logger.info(f"📥 [Extension] Nhận được {len(leads)} leads từ Extension Scanner")
    return {"status": "ok", "count": len(leads), "message": f"Đã lưu {len(leads)} leads"}


@app.get("/api/state")
async def extension_state_endpoint():
    """State endpoint cho Extension"""
    return {"status": "ok", "app": "tyrabisa", "version": "2.0.0"}


@app.get("/api/proxy/status")
def proxy_status_endpoint():
    """Kiểm tra trạng thái cấu hình proxy cho các nick"""
    from multi_account_manager import load_accounts_config, get_account_proxy

    items = []
    for a in load_accounts_config():
        acc_id = a.get("id", "")
        if not acc_id:
            continue
        p = get_account_proxy(acc_id)
        items.append({
            "account_id": acc_id,
            "has_proxy": bool(p),
            "server": p.get("server", "") if p else "",
            "has_auth": bool(p.get("username")) if p else False,
        })

    return {"status": "ok", "proxy": items,
            "message": "Proxy giúp né Arkose khi đăng nhập từ IP datacenter (VPS)."}


@app.get("/api/accounts")
def get_accounts_endpoint():
    """Lấy danh sách 3 tài khoản Facebook đã lưu (đồng bộ hóa kiểm tra trực tiếp trạng thái thực tế)"""
    from multi_account_manager import load_accounts_config, check_account_facebook_status_sync, check_duplicate_accounts
    from session_manager import get_session_info, SESSION_MAX_AGE_MINUTES
    accs = load_accounts_config()
    safe_accs = []
    for a in accs:
        status_info = check_account_facebook_status_sync(a["id"])
        sess_info = get_session_info(a["id"])
        item = dict(a)

        # 1. Nếu tài khoản đã được xác nhận là hết hạn / cần login trong cấu hình:
        if a.get("status") in ("needs_login", "session_expired") or a.get("is_logged_in") is False:
            item["is_logged_in"] = False
            item["status"] = a.get("status", "needs_login")
            item["status_label"] = a.get("status_label") or "🔴 Phiên đã hết hạn (Cần đồng bộ lại)"
        # 2. Nếu cookie đã quá hạn tối đa SESSION_MAX_AGE_MINUTES (30 ngày):
        elif (sess_info.get("age_minutes") or 0) > SESSION_MAX_AGE_MINUTES:
            item["is_logged_in"] = False
            item["status"] = "needs_login"
            item["status_label"] = f"🟡 Phiên quá 30 ngày - Cần xác minh lại"
        # 3. Trạng thái bình thường:
        else:
            item["is_logged_in"] = status_info.get("is_logged_in", False)
            item["status"] = status_info.get("status", "not_logged_in")
            item["status_label"] = status_info.get("status_label", "Chưa đăng nhập")

        item["c_user"] = a.get("c_user") or status_info.get("c_user")
        item["user_name"] = a.get("user_name") or ""
        avatar_disk = os.path.join(BASE_DIR, "static", "avatars", f"{a['id']}.jpg")
        item["avatar_url"] = (a.get("avatar_url") or f"/static/avatars/{a['id']}.jpg") if os.path.exists(avatar_disk) else ""
        item["has_password"] = bool(a.get("fb_password"))
        item["has_2fa"] = bool(a.get("two_factor_secret"))
        sec = a.get("two_factor_secret", "")
        item["two_factor_secret_preview"] = f"{sec[:4]}***{sec[-2:]}" if len(sec) >= 6 else ("***" if sec else "")
        from multi_account_manager import mask_proxy_url
        raw_proxy = (a.get("proxy") or "").strip()
        item["has_proxy"] = bool(raw_proxy)
        item["proxy_preview"] = mask_proxy_url(raw_proxy)
        item["auto_login_enabled"] = a.get("auto_login_enabled", True)
        item.pop("fb_password", None)
        item.pop("two_factor_secret", None)
        item.pop("proxy", None)
        safe_accs.append(item)
    dup_info = check_duplicate_accounts()
    return {"status": "ok", "accounts": safe_accs, "duplicates": dup_info}


class AccountCredentialsPayload(BaseModel):
    account_id: str
    fb_account: Optional[str] = None
    fb_password: Optional[str] = None
    two_factor_secret: Optional[str] = None
    auto_login_enabled: Optional[bool] = True
    proxy: Optional[str] = None


@app.post("/api/accounts/credentials")
def save_account_credentials_endpoint(payload: AccountCredentialsPayload):
    """Lưu thông tin đăng nhập tự động (Email/SĐT, Mật khẩu, 2FA Secret Key, Proxy) cho nick"""
    from multi_account_manager import update_account_credentials
    ok = update_account_credentials(
        account_id=payload.account_id,
        fb_account=payload.fb_account,
        fb_password=payload.fb_password,
        two_factor_secret=payload.two_factor_secret,
        auto_login_enabled=payload.auto_login_enabled,
        proxy=payload.proxy,
    )
    if ok:
        if payload.account_id == "nick1":
            cfg = load_app_config()
            if payload.fb_account:
                cfg["fb_account"] = payload.fb_account.strip()
            if payload.fb_password:
                cfg["fb_password"] = payload.fb_password.strip()
            save_app_config(cfg)
        return {"status": "ok", "message": f"🎉 Đã lưu cấu hình Auto-Login cho {payload.account_id.upper()} thành công!"}
    return JSONResponse(status_code=400, content={"status": "error", "message": f"Không tìm thấy tài khoản {payload.account_id}"})


class AccountAutoLoginTestPayload(BaseModel):
    account_id: str
    headless: Optional[bool] = True


@app.post("/api/accounts/auto-login")
async def trigger_account_auto_login(payload: AccountAutoLoginTestPayload):
    """Kích hoạt kiểm tra và tự động đăng nhập thử nghiệm Facebook cho nick cụ thể"""
    acc_id = (payload.account_id or "").lower().strip()
    from multi_account_manager import (
        get_account_profile_path,
        clean_singleton_lock_for_dir,
        check_account_facebook_status_sync,
        load_accounts_config,
        get_account_proxy,
    )
    from bot_engine import TyraFacebookBot

    acc_cfg = next((a for a in load_accounts_config() if a.get("id") == acc_id), None)
    is_logged_in = bool(
        acc_cfg
        and acc_cfg.get("status") == "ready"
        and acc_cfg.get("is_logged_in") is not False
        and acc_cfg.get("c_user")
    )
    if not is_logged_in and not get_account_proxy(acc_id):
        return JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "code": "PROXY_REQUIRED",
                "message": f"Tài khoản {acc_id.upper()} chưa có Proxy. Vui lòng dán & lưu Proxy trước khi đăng nhập.",
            },
        )

    p_dir = get_account_profile_path(acc_id)
    clean_singleton_lock_for_dir(p_dir)

    bot = TyraFacebookBot()
    try:
        p = await async_playwright().start()
        actual_headless = payload.headless if payload.headless is not None else True
        if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            actual_headless = True
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=p_dir,
            headless=actual_headless,
            args=[
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled"
            ]
        )
        try:
            await ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        except Exception:
            pass

        page = await ctx.new_page()
        try:
            await page.goto("https://www.facebook.com", wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass

        success = await bot.ensure_facebook_logged_in(
            fb_page=page,
            account_id=acc_id,
            ctx=ctx,
            log_callback=lambda msg: add_tracker_log(f"[{acc_id.upper()}] {msg}")
        )
        await page.close()
        await ctx.close()
        await p.stop()
        clean_singleton_lock_for_dir(p_dir)

        status_info = check_account_facebook_status_sync(acc_id)

        if success or status_info.get("is_logged_in"):
            return {
                "status": "ok",
                "message": f"🎉 Đã tự động đăng nhập Facebook thành công cho {acc_id.upper()} (UID: {status_info.get('c_user', 'N/A')})!",
                "account": status_info
            }
        else:
            return JSONResponse(status_code=400, content={
                "status": "error",
                "message": f"Chưa thể tự động đăng nhập cho {acc_id.upper()}. Vui lòng kiểm tra lại tài khoản, mật khẩu hoặc mã 2FA Secret Key trong cấu hình.",
                "account": status_info
            })
    except Exception as ex:
        clean_singleton_lock_for_dir(p_dir)
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi: {str(ex)}"})


class SaveAccountsPayload(BaseModel):
    accounts: List[Dict[str, Any]]

@app.post("/api/accounts")
def save_accounts_endpoint(payload: SaveAccountsPayload):
    """Lưu cấu hình tài khoản Facebook an toàn qua modify_accounts_config và bảo vệ trạng thái bảo mật"""
    from multi_account_manager import modify_accounts_config

    incoming_by_id = {str(a.get("id")): a for a in payload.accounts if a.get("id")}

    def _updater(current_accounts: List[dict]):
        for acc in current_accounts:
            aid = str(acc.get("id"))
            if aid in incoming_by_id:
                inc = incoming_by_id[aid]
                if "name" in inc:
                    acc["name"] = inc["name"]
                if "fb_account" in inc:
                    acc["fb_account"] = inc["fb_account"]
                if "fb_password" in inc and inc["fb_password"]:
                    acc["fb_password"] = inc["fb_password"]
                if "two_factor_secret" in inc:
                    acc["two_factor_secret"] = inc["two_factor_secret"]
                if "profile_dir" in inc:
                    acc["profile_dir"] = inc["profile_dir"]

                # Kiểm tra thay đổi UID: Nếu thay đổi UID, status PHẢI là unverified
                new_cuser = str(inc.get("c_user", "") or "").strip()
                old_cuser = str(acc.get("c_user", "") or "").strip()
                if new_cuser != old_cuser:
                    acc["c_user"] = new_cuser
                    acc["status"] = "unverified"
                    acc["status_label"] = f"Đã cập nhật UID ({new_cuser}) - Chờ xác minh phiên thực tế"
                    acc["is_logged_in"] = False
                else:
                    # BẢO VỆ TRẠNG THÁI:
                    # Frontend KHÔNG được phép ghi đè needs_check hoặc ACCOUNT_MISMATCH thành ready
                    curr_sec_status = acc.get("status")
                    inc_status = inc.get("status")
                    if curr_sec_status in ("needs_check", "NEEDS_CHECK", "ACCOUNT_MISMATCH"):
                        if inc_status == "ready":
                            logger.warning(f"⚠️ [SECURITY GUARD] Từ chối cho phép frontend ghi đè trạng thái bảo mật '{curr_sec_status}' của {aid} thành 'ready'.")
                            # Giữ nguyên needs_check
                        elif inc_status:
                            acc["status"] = inc_status
                    elif inc_status:
                        if inc_status == "ready" and not acc.get("is_logged_in"):
                            acc["status"] = "unverified"
                        else:
                            acc["status"] = inc_status
        return current_accounts

    ok = modify_accounts_config(_updater)
    if not ok:
        return JSONResponse(status_code=500, content={"status": "error", "message": "Không thể lưu cấu hình tài khoản qua transaction."})
    return {"status": "ok", "message": "Đã lưu thông tin tài khoản thành công!"}


class CreateAccountPayload(BaseModel):
    name: Optional[str] = ""
    fb_account: Optional[str] = ""
    fb_password: Optional[str] = ""
    two_factor_secret: Optional[str] = ""

@app.post("/api/accounts/create")
def create_account_endpoint(payload: CreateAccountPayload):
    """Tạo thêm nick Facebook mới với profile Chrome riêng biệt"""
    from multi_account_manager import add_new_account, load_accounts_config
    new_acc = add_new_account(
        name=payload.name or "",
        fb_account=payload.fb_account or "",
        fb_password=payload.fb_password or "",
        two_factor_secret=payload.two_factor_secret or ""
    )
    return {
        "status": "ok",
        "message": f"🎉 Đã tạo thành công {new_acc.get('name')} với Profile Chrome riêng biệt ({new_acc.get('profile_dir')})!",
        "account": new_acc,
        "accounts": load_accounts_config()
    }


class DeleteAccountPayload(BaseModel):
    account_id: str

@app.post("/api/accounts/delete")
def delete_account_endpoint(payload: DeleteAccountPayload):
    """Xóa tài khoản Facebook"""
    from multi_account_manager import delete_custom_account, load_accounts_config
    if delete_custom_account(payload.account_id):
        return {
            "status": "ok",
            "message": f"Đã xóa tài khoản {payload.account_id.upper()} thành công!",
            "accounts": load_accounts_config()
        }
    return {
        "status": "error",
        "message": f"Không thể xóa tài khoản {payload.account_id}."
    }


def probe_facebook_session(account_id: str) -> dict:
    """
    Kiểm tra thực tế trực tiếp với Facebook xem phiên còn sống hay đã hết hạn/văng đăng nhập.
    - Chỉ gửi portable identity cookies (c_user, xs) — TUYỆT ĐỐI không gửi cookie thiết bị Mac (datr/sb/fr).
    - Dùng User-Agent đồng bộ với fingerprint thật của máy để tránh lộ thiết bị thứ 3.
    """
    import requests
    from session_manager import load_session, portable_session_cookies
    from anti_detect import load_fingerprint

    clean_id = (account_id or "nick1").lower().strip()
    data = load_session(clean_id)
    if not data or not data.get("cookies"):
        return {
            "account_id": clean_id,
            "alive": False,
            "status": "needs_login",
            "reason": "🔴 Chưa có phiên đăng nhập (Cần nạp qua Extension)",
            "c_user": ""
        }

    portable = portable_session_cookies(data.get("cookies", []))
    cookie_dict = {c["name"]: c["value"] for c in portable if "name" in c and "value" in c}
    c_user = str(data.get("c_user") or cookie_dict.get("c_user", "")).strip()
    xs = str(cookie_dict.get("xs", "")).strip()

    if not c_user or not xs:
        return {
            "account_id": clean_id,
            "alive": False,
            "status": "needs_login",
            "reason": "🔴 Thiếu cookie c_user hoặc xs",
            "c_user": c_user
        }

    fp = load_fingerprint(clean_id)
    ua = fp.get("user_agent") or "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"

    proxies = None
    try:
        from multi_account_manager import get_account_proxy
        px = get_account_proxy(clean_id)
        if px and px.get("server"):
            srv = px["server"]
            if px.get("username") and px.get("password") and "://" in srv:
                scheme, rest = srv.split("://", 1)
                srv = f"{scheme}://{px['username']}:{px['password']}@{rest}"
            proxies = {"http": srv, "https": srv}
    except Exception:
        pass

    try:
        resp = requests.get(
            "https://mbasic.facebook.com/me",
            cookies=cookie_dict,
            headers={
                "User-Agent": ua,
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            proxies=proxies,
            allow_redirects=True,
            timeout=7
        )
        url_lower = str(resp.url).lower()
        is_alive = (
            "login" not in url_lower
            and "checkpoint" not in url_lower
            and "two_step" not in url_lower
            and resp.status_code == 200
        )
        reason = "🟢 Đang hoạt động (Đã xác minh Live)" if is_alive else "🔴 Phiên đã hết hạn (Cần đồng bộ lại)"
        return {
            "account_id": clean_id,
            "alive": is_alive,
            "c_user": c_user,
            "status_code": resp.status_code,
            "url": resp.url[:80],
            "reason": reason
        }
    except Exception as e:
        logger.warning(f"Probe Facebook session failed for {clean_id}: {e}")
        return {
            "account_id": clean_id,
            "alive": False,
            "c_user": c_user,
            "reason": f"⚠️ Không thể kết nối Facebook: {e}"
        }


class AccountCheckPayload(BaseModel):
    account_id: Optional[str] = None


@app.post("/api/accounts/check")
async def check_accounts_endpoint(payload: Optional[AccountCheckPayload] = None):
    """Kiểm tra trực tiếp phiên đăng nhập Facebook thực tế (Live Network Probe) & cập nhật trạng thái UI tức thì"""
    from multi_account_manager import load_accounts_config, modify_accounts_config
    from live_browser_session import should_sync_live_profile, sync_live_profile_session
    from session_manager import reset_login_guard
    target_id = (payload.account_id if payload else None)
    if target_id:
        target_id = target_id.lower().strip()

    accs = load_accounts_config()
    results = []
    probe_map = {}

    for a in accs:
        acc_id = a.get("id")
        if not acc_id:
            continue
        if target_id and acc_id != target_id:
            continue
        res = probe_facebook_session(acc_id)
        if should_sync_live_profile(acc_id, probe_alive=bool(res.get("alive"))):
            try:
                synced = await sync_live_profile_session(acc_id)
                if synced:
                    res = probe_facebook_session(acc_id)
            except Exception as sync_err:
                logger.warning(f"Live profile sync warning for {acc_id}: {sync_err}")
        probe_map[acc_id] = res
        results.append(res)

    def _updater(all_accs):
        for acc in all_accs:
            acc_id = acc.get("id")
            if acc_id in probe_map:
                res = probe_map[acc_id]
                is_alive = res.get("alive", False)
                acc["is_logged_in"] = is_alive
                acc["status"] = "ready" if is_alive else "needs_login"
                acc["status_label"] = res.get("reason") or ("🟢 Đang hoạt động" if is_alive else "🔴 Phiên đã hết hạn")
                if res.get("c_user"):
                    acc["c_user"] = res["c_user"]
        return all_accs

    modify_accounts_config(_updater)
    for acc_id, res in probe_map.items():
        if res.get("alive"):
            try:
                from multi_account_manager import fetch_and_cache_fb_profile
                prof = await asyncio.to_thread(fetch_and_cache_fb_profile, acc_id)
                if prof.get("user_name"):
                    res["user_name"] = prof["user_name"]
                if prof.get("avatar_url"):
                    res["avatar_url"] = prof["avatar_url"]
            except Exception:
                pass
            try:
                reset_login_guard(acc_id)
            except Exception:
                pass
            try:
                from telegram_notifier import mark_account_logged_in
                mark_account_logged_in(acc_id)
            except Exception:
                pass

    alive_count = sum(1 for r in results if r.get("alive"))
    return {
        "status": "ok",
        "results": results,
        "total": len(results),
        "alive_count": alive_count,
        "message": f"Đã kiểm tra live: {alive_count}/{len(results)} nick đang hoạt động."
    }


class AccountLoginPayload(BaseModel):
    account_id: str
    target_url: Optional[str] = ""
    mobile_mode: Optional[bool] = False


@app.post("/api/accounts/login-native")
def open_account_login(payload: AccountLoginPayload):
    """Mở trình duyệt Chrome nguyên bản trên máy Mac cho tài khoản cụ thể để đăng nhập hoặc truy cập Facebook"""
    from multi_account_manager import launch_native_chrome_for_account
    if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": "VPS Linux chạy ngầm không có màn hình. Hãy dùng nút 'Đăng Nhập Live (Đt / Web)' hoặc mở từ máy Mac."
        })
    target_url = payload.target_url or "https://www.facebook.com"
    ok = launch_native_chrome_for_account(payload.account_id, target_url=target_url)
    if ok:
        return {"status": "ok", "message": f"Đã mở Chrome cho {payload.account_id}."}
    return JSONResponse(status_code=500, content={"status": "error", "message": f"Không thể mở Chrome cho {payload.account_id}."})


class ProxyTestPayload(BaseModel):
    account_id: Optional[str] = None
    proxy: Optional[str] = None


@app.post("/api/accounts/proxy/test")
def test_account_proxy_endpoint(payload: ProxyTestPayload):
    """Kiểm tra nhanh proxy của nick xem kết nối Internet và ra IP nào"""
    import urllib.request
    from multi_account_manager import load_accounts_config, parse_proxy_url

    proxy_raw = (payload.proxy or "").strip()
    if (not proxy_raw or "***" in proxy_raw) and payload.account_id:
        for a in load_accounts_config():
            if a.get("id") == payload.account_id:
                proxy_raw = (a.get("proxy") or "").strip()
                break

    if not proxy_raw:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Chưa nhập địa chỉ Proxy."})

    parsed = parse_proxy_url(proxy_raw)
    server_url = parsed.get("server", "")
    if not server_url:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Định dạng Proxy không hợp lệ."})

    # Ghép lại user:pass nếu có
    proxy_handler_url = server_url
    if parsed.get("username") and "://" in server_url:
        scheme, host_part = server_url.split("://", 1)
        from urllib.parse import quote
        u = quote(parsed["username"], safe="")
        pw = quote(parsed.get("password", ""), safe="")
        proxy_handler_url = f"{scheme}://{u}:{pw}@{host_part}"

    try:
        if proxy_handler_url.startswith("socks"):
            # Fallback TCP check cho SOCKS proxy khi urllib HTTPHandler không hỗ trợ socks5 trực tiếp
            import socket
            host_only = server_url.split("://", 1)[-1].split(":")[0]
            port_str = server_url.rsplit(":", 1)[-1]
            with socket.create_connection((host_only, int(port_str)), timeout=6):
                pass
            return {"status": "ok", "ip": host_only, "message": f"✅ Kết nối cổng SOCKS ({host_only}:{port_str}) thành công!"}

        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_handler_url, "https": proxy_handler_url})
        )
        with opener.open("https://api.ipify.org?format=json", timeout=8) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        ip = info.get("ip", "")
        return {"status": "ok", "ip": ip, "message": f"✅ Proxy hoạt động tốt! IP ra mạng: {ip}"}
    except Exception as err:
        return JSONResponse(status_code=400, content={"status": "error", "message": f"❌ Lỗi kết nối Proxy: {err}"})


@app.post("/api/accounts/live-login/start")
async def start_live_login_endpoint(payload: AccountLoginPayload):
    """Mở phiên Chrome trực tiếp trên VPS (hoặc Mac) stream qua noVNC để đăng nhập từ điện thoại/web"""
    from live_browser_session import live_session_manager
    res = await live_session_manager.start_session(
        account_id=payload.account_id,
        target_url=payload.target_url or "",
        mobile_mode=bool(payload.mobile_mode),
    )
    if res.get("status") == "ok":
        return res
    return JSONResponse(status_code=400, content=res)


@app.get("/api/accounts/live-login/status")
async def get_live_login_status_endpoint():
    from live_browser_session import live_session_manager
    return {"status": "ok", **(await live_session_manager.get_status())}


@app.post("/api/accounts/live-login/auto-fill")
async def auto_fill_live_login_endpoint():
    from live_browser_session import live_session_manager
    res = await live_session_manager.auto_fill_credentials()
    if res.get("status") in ("ok", "warning"):
        return res
    return JSONResponse(status_code=400, content=res)


class LiveSendTextPayload(BaseModel):
    text: Optional[str] = ""
    press_enter: Optional[bool] = False
    backspace_count: Optional[int] = 0


@app.post("/api/accounts/live-login/send-text")
async def send_text_live_login_endpoint(payload: LiveSendTextPayload):
    from live_browser_session import live_session_manager
    res = await live_session_manager.send_text_or_key(
        text=payload.text or "",
        press_enter=bool(payload.press_enter),
        backspace_count=int(payload.backspace_count or 0),
    )
    if res.get("status") in ("ok", "warning"):
        return res
    return JSONResponse(status_code=400, content=res)


class LiveScrollPayload(BaseModel):
    direction: Optional[str] = "down"
    amount: Optional[int] = 460


@app.post("/api/accounts/live-login/scroll")
async def scroll_live_login_endpoint(payload: LiveScrollPayload):
    from live_browser_session import live_session_manager
    res = await live_session_manager.scroll_page(
        direction=payload.direction or "down",
        amount=int(payload.amount or 460),
    )
    if res.get("status") == "ok":
        return res
    return JSONResponse(status_code=400, content=res)


@app.post("/api/accounts/live-login/save-and-close")
async def save_and_close_live_login_endpoint():
    from live_browser_session import live_session_manager
    res = await live_session_manager.save_and_finish()
    if res.get("status") in ("ok", "warning"):
        return res
    return JSONResponse(status_code=400, content=res)


@app.post("/api/accounts/live-login/stop")
async def stop_live_login_endpoint():
    from live_browser_session import live_session_manager
    return await live_session_manager.stop_session()


class SwapAccountsPayload(BaseModel):
    id1: str = "nick1"
    id2: str = "nick2"


@app.post("/api/accounts/swap")
async def swap_accounts_endpoint(payload: SwapAccountsPayload):
    """Hoán đổi dữ liệu hồ sơ giữa 2 tài khoản (sửa ngay việc đăng nhập nhầm nick)"""
    from multi_account_manager import swap_accounts
    stop_campaign_internal()
    updated = await swap_accounts(payload.id1, payload.id2)
    return {
        "status": "ok",
        "message": f"🎉 Đã hoán đổi hồ sơ {payload.id1.upper()} ⇄ {payload.id2.upper()} thành công!",
        "accounts": updated
    }


@app.get("/api/accounts/nick1-groups")
def get_nick1_groups_endpoint():
    """Lấy danh sách nhóm Facebook mà Nick 1 (Chính) đã tham gia thực tế"""
    from multi_account_manager import load_nick1_joined_groups
    data = load_nick1_joined_groups()
    return {"status": "ok", **data}


class SaveNick1GroupsPayload(BaseModel):
    groups: Optional[List[dict]] = None
    raw_text: Optional[str] = None


@app.post("/api/accounts/nick1-groups/save")
def save_nick1_groups_endpoint(payload: SaveNick1GroupsPayload):
    """Lưu danh sách nhóm mà Nick 1 đã tham gia (từ dán hoặc chỉnh sửa)"""
    from multi_account_manager import save_nick1_joined_groups
    import re
    groups_to_save = []
    if payload.groups:
        groups_to_save.extend(payload.groups)
    if payload.raw_text:
        for line in payload.raw_text.strip().splitlines():
            line_str = line.strip()
            if "facebook.com/groups/" in line_str:
                m = re.match(r"(https?://(?:www\.)?facebook\.com/groups/[^/?#]+)", line_str)
                if m:
                    u = m.group(1).replace("http://", "https://").replace("www.", "")
                    slug = u.split("/groups/")[-1].strip("/")
                    if slug not in ["feed", "joins", "discover", "create", "categories", "notifications", "search"]:
                        groups_to_save.append({"name": f"Nhóm {slug}", "url": u, "group_id": slug})

    saved = save_nick1_joined_groups(groups_to_save)
    return {
        "status": "ok",
        "message": f"✅ Đã lưu {saved.get('total_groups', 0)} nhóm của Nick chính thành công!",
        **saved
    }


class ScanNick1GroupsPayload(BaseModel):
    account_id: str = "nick1"
    max_scrolls: int = 25
    headless: bool = True


class ScanAccountGroupsPayload(BaseModel):
    account_id: str = "nick1"
    max_scrolls: int = 25
    headless: bool = True


@app.post("/api/accounts/nick1-groups/scan")
@app.post("/api/accounts/scan-groups")
def scan_account_groups_endpoint(payload: ScanAccountGroupsPayload):
    """Mở Facebook của tài khoản chỉ định (Nick 1, Nick 2, Nick 3) để quét trực tiếp toàn bộ nhóm đã tham gia"""
    global ACTIVE_BOT, CAMPAIGN_THREAD
    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    acc_id = payload.account_id or "nick1"

    def run_worker():
        global ACTIVE_BOT
        bot = TyraFacebookBot()
        with ACTIVE_BOT_LOCK:
            ACTIVE_BOT = bot
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(
                bot.scan_joined_groups_from_facebook(
                    account_id=acc_id,
                    max_scrolls=payload.max_scrolls,
                    headless=payload.headless
                )
            )
        except Exception as e:
            add_tracker_log(f"❌ Lỗi quét nhóm {acc_id}: {e}")
            update_tracker(is_running=False, status_text=f"❌ Dừng: {e}")
        finally:
            loop.close()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = None

    CAMPAIGN_THREAD = threading.Thread(target=run_worker, daemon=True)
    CAMPAIGN_THREAD.start()

    return {
        "status": "ok",
        "message": f"🔍 Đang mở Facebook của {acc_id.upper()} để quét toàn bộ nhóm đã tham gia..."
    }


class SyncSubAccountsGroupsPayload(BaseModel):
    target_accounts: List[str] = ["nick2", "nick3"]
    source: str = "nick1_groups"  # 'nick1_groups' | 'custom' | 'tyra_all' | 'top10' | 'top20' | 'district'
    district: Optional[str] = None
    custom_urls: Optional[List[str]] = None
    max_groups: int = 8
    delay_min: int = 25
    delay_max: int = 55
    headless: bool = True


@app.post("/api/accounts/sync-groups/start")
def start_sync_groups_endpoint(payload: SyncSubAccountsGroupsPayload):
    """Bắt đầu chạy tự động cho các Nick phụ tham gia các nhóm của Nick chính"""
    global ACTIVE_BOT, CAMPAIGN_THREAD
    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    urls = []
    if payload.source == "nick1_groups":
        from multi_account_manager import load_nick1_joined_groups
        d = load_nick1_joined_groups()
        urls = [g["url"] for g in d.get("groups", []) if g.get("url")]
        if not urls:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "message": "Chưa có danh sách nhóm của Nick Chính. Vui lòng bấm 'Quét Từ Facebook Nick Chính' hoặc dán link nhóm trước."
                }
            )
    elif payload.source == "custom" and payload.custom_urls:
        urls = payload.custom_urls
    else:
        from district_helper import load_groups_cache
        cached_groups = load_groups_cache()
        if not cached_groups:
            return JSONResponse(status_code=400, content={"status": "error", "message": "Chưa có danh sách nhóm nào. Vui lòng quét nhóm trước."})

        selected_groups = list(cached_groups)
        if payload.source == "district" and payload.district:
            selected_groups = [
                g for g in selected_groups
                if payload.district in g.get("districts", []) or g.get("district") == payload.district
            ]
        elif payload.source == "top10":
            selected_groups = selected_groups[:10]
        elif payload.source == "top20":
            selected_groups = selected_groups[:20]
        urls = [g.get("url") for g in selected_groups if g.get("url")]

    if not urls:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Không tìm thấy link nhóm nào phù hợp để tham gia."})

    target_accs = payload.target_accounts or ["nick2"]

    def run_worker():
        global ACTIVE_BOT
        bot = TyraFacebookBot()
        with ACTIVE_BOT_LOCK:
            ACTIVE_BOT = bot

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(
                bot.auto_join_groups_for_sub_accounts(
                    target_account_ids=target_accs,
                    group_urls=urls,
                    delay_min=payload.delay_min,
                    delay_max=payload.delay_max,
                    max_groups=payload.max_groups,
                    headless=payload.headless
                )
            )
        finally:
            loop.close()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = None

    CAMPAIGN_THREAD = threading.Thread(target=run_worker, daemon=True)
    CAMPAIGN_THREAD.start()

    return {
        "status": "ok",
        "message": f"🚀 Đã bắt đầu cho {len(target_accs)} Nick phụ tham gia {min(len(urls), payload.max_groups)} nhóm của Nick chính!",
        "total_groups": min(len(urls), payload.max_groups)
    }


@app.get("/api/matrix")
def get_matrix_endpoint():
    """Lấy thông tin ma trận 4 khung giờ vàng và lịch chạy tiếp theo"""
    from matrix_manager import load_matrix_config, calculate_next_matrix_slot
    cfg = load_matrix_config()
    next_info = calculate_next_matrix_slot()
    return {"status": "ok", "config": cfg, "next_slot": next_info}


class SaveMatrixPayload(BaseModel):
    config: Dict[str, Any]

@app.post("/api/matrix")
def save_matrix_endpoint(payload: SaveMatrixPayload):
    """Lưu cấu hình ma trận khung giờ vàng"""
    from matrix_manager import save_matrix_config, calculate_next_matrix_slot
    save_matrix_config(payload.config)
    MATRIX_CONFIG_CHANGED.set()
    next_info = calculate_next_matrix_slot()
    return {"status": "ok", "message": "Đã lưu ma trận thành công!", "next_slot": next_info}


@app.post("/api/matrix/reset")
def reset_matrix_endpoint():
    """Khôi phục 4 khung giờ vàng chuẩn"""
    from matrix_manager import reset_matrix_to_defaults, calculate_next_matrix_slot
    cfg = reset_matrix_to_defaults()
    MATRIX_CONFIG_CHANGED.set()
    next_info = calculate_next_matrix_slot()
    return {"status": "ok", "message": "Đã khôi phục 4 khung giờ vàng mặc định!", "config": cfg, "next_slot": next_info}


@app.post("/api/groups/sync-tyra")
def sync_groups_from_tyra_endpoint():
    """Đồng bộ toàn bộ danh sách nhóm mới nhất được setup trên Tyrahome"""
    bot = TyraFacebookBot()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        async def do_sync():
            await bot.connect(headless=True)
            res = await bot.fetch_groups_from_tyra(update_members=False)
            await bot.disconnect()
            return res

        groups = loop.run_until_complete(do_sync())
        return {
            "status": "ok",
            "message": f"✅ Đã đồng bộ thành công {len(groups)} nhóm được setup từ Tyrahome!",
            "groups": groups,
            "total": len(groups)
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"Lỗi đồng bộ nhóm Tyrahome: {e}"})
    finally:
        loop.close()


@app.get("/api/matrix/preflight-audit")
def preflight_audit_endpoint(slot_id: str = "morning"):
    """Kiểm tra độ phủ nhóm của từng Nick phụ trước khi kích hoạt đăng bài"""
    from multi_account_manager import audit_slot_groups_membership
    res = audit_slot_groups_membership(slot_id)
    return res


class AutoJoinMissingPayload(BaseModel):
    slot_id: str
    target_accounts: Optional[List[str]] = None
    delay_min: int = 4
    delay_max: int = 10
    headless: bool = True


@app.post("/api/matrix/auto-join-missing")
def auto_join_missing_endpoint(payload: AutoJoinMissingPayload):
    """Tự động cho các Nick phụ tham gia các nhóm còn thiếu trong khung giờ chỉ định"""
    global ACTIVE_BOT, CAMPAIGN_THREAD
    from multi_account_manager import audit_slot_groups_membership

    audit = audit_slot_groups_membership(payload.slot_id)
    if audit.get("status") != "ok":
        return JSONResponse(status_code=400, content=audit)

    target_accs = payload.target_accounts or ["nick2", "nick3"]
    acc_missing_map = {}
    not_logged_in_accs = []

    for acc in audit.get("accounts", []):
        n_id = acc.get("nick_id")
        if n_id in target_accs:
            if not acc.get("is_logged_in"):
                not_logged_in_accs.append(n_id)
            missing_urls = [g["url"] for g in acc.get("missing_groups", []) if g.get("url")]
            if missing_urls:
                acc_missing_map[n_id] = missing_urls

    if not_logged_in_accs:
        names = [f"Nick {a.replace('nick', '')}" for a in not_logged_in_accs]
        return {
            "status": "not_logged_in",
            "message": f"⚠️ {' và '.join(names)} chưa đăng nhập Facebook! Vui lòng bấm 'Mở Chrome Đăng Nhập' để đăng nhập trước khi Bot tự động tham gia nhóm.",
            "not_logged_in": not_logged_in_accs
        }

    if not acc_missing_map:
        return {"status": "ok", "message": "Các tài khoản đã tham gia đầy đủ toàn bộ nhóm mục tiêu!", "total_missing": 0}

    total_missing_count = sum(len(urls) for urls in acc_missing_map.values())
    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    def run_worker():
        global ACTIVE_BOT
        bot = TyraFacebookBot()
        with ACTIVE_BOT_LOCK:
            ACTIVE_BOT = bot

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            for acc_id, urls in acc_missing_map.items():
                if SCHEDULE_STOPPED.is_set():
                    break
                loop.run_until_complete(
                    bot.auto_join_groups_for_sub_accounts(
                        target_account_ids=[acc_id],
                        group_urls=urls,
                        delay_min=payload.delay_min,
                        delay_max=payload.delay_max,
                        max_groups=len(urls),
                        headless=payload.headless
                    )
                )
        except Exception as e:
            add_tracker_log(f"❌ Lỗi tự động tham gia nhóm thiếu: {e}")
            update_tracker(is_running=False, status_text=f"❌ Dừng: {e}")
        finally:
            loop.close()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = None

    CAMPAIGN_THREAD = threading.Thread(target=run_worker, daemon=True)
    CAMPAIGN_THREAD.start()

    return {
        "status": "ok",
        "message": f"🚀 Đang cho {len(acc_missing_map)} Nick phụ tham gia {total_missing_count} nhóm còn thiếu!",
        "total_missing": total_missing_count,
        "details": {k: len(v) for k, v in acc_missing_map.items()}
    }


class StartMatrixSlotPayload(BaseModel):
    slot_id: str
    headless: bool = False

@app.post("/api/matrix/start-slot")
def start_matrix_slot_endpoint(payload: StartMatrixSlotPayload):
    """Bắt đầu chạy ngay 1 khung giờ trong ma trận (Cuốn chiếu 3 Nick x 3 Quận)"""
    global ACTIVE_BOT, CAMPAIGN_THREAD

    # Bắt buộc headless=True trên Linux VPS không có DISPLAY/X11
    if sys.platform != "darwin" and not os.environ.get("DISPLAY"):
        payload.headless = True

    from multi_account_manager import check_duplicate_accounts
    dup_info = check_duplicate_accounts()
    if dup_info.get("has_duplicates"):
        return JSONResponse(status_code=400, content={
            "status": "error",
            "message": "Không thể bắt đầu: Phát hiện trùng lặp tài khoản Facebook: " + "; ".join(dup_info.get("duplicates", [])),
            "duplicates": dup_info
        })

    # Cập nhật giờ của khung này trên cài đặt thành giờ thực tế lúc bấm 'Chạy Ngay'
    from matrix_manager import load_matrix_config, save_matrix_config
    cfg = load_matrix_config()
    now_dt = datetime.datetime.now()
    now_time = now_dt.strftime("%H:%M")
    now_full = now_dt.strftime("%H:%M:%S %d/%m/%Y")
    for s in cfg.get("slots", []):
        if s.get("id") == payload.slot_id:
            s["time"] = now_time
            s["last_run_time"] = now_full
            lbl = s.get("label", "").strip()
            prefix = lbl.split("(")[0].strip() if "(" in lbl else (s.get("name") or "Khung")
            s["label"] = f"{prefix} ({now_time})"
            break
    save_matrix_config(cfg)

    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    def slot_worker():
        global ACTIVE_BOT
        bot = TyraFacebookBot()
        with ACTIVE_BOT_LOCK:
            ACTIVE_BOT = bot

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(bot.run_matrix_slot(payload.slot_id, headless=payload.headless))
        except Exception as e:
            add_tracker_log(f"❌ Lỗi thực thi khung giờ: {e}")
            update_tracker(is_running=False, status_text=f"❌ Dừng: {e}")
        finally:
            loop.close()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = None

    CAMPAIGN_THREAD = threading.Thread(target=slot_worker, daemon=True)
    CAMPAIGN_THREAD.start()
    return {"status": "ok", "message": f"Đang kích hoạt Ma Trận cho khung giờ '{payload.slot_id}'!"}


def run_matrix_cron_loop():
    global ACTIVE_BOT
    from matrix_manager import calculate_next_matrix_slot
    add_tracker_log("🕒 ĐÃ KÍCH HOẠT HỆ THỐNG ĐĂNG BÀI 24/24 THEO MA TRẬN KHUNG GIỜ VÀNG!")

    while not SCHEDULE_STOPPED.is_set():
        MATRIX_CONFIG_CHANGED.clear()
        next_info = calculate_next_matrix_slot()
        next_s = next_info.get("next_slot")
        if not next_s:
            add_tracker_log("⚠️ Không có khung giờ vàng nào được kích hoạt trong ma trận. Đang chờ bật lại khung giờ...")
            update_tracker(
                is_running=True,
                status_text="⏸️ Chờ bật khung giờ trong Ma Trận",
                action_detail="Chưa có khung giờ nào được bật. Bật hoặc thêm khung giờ mới để tiếp tục.",
                countdown=0,
            )
            while not SCHEDULE_STOPPED.is_set() and not MATRIX_CONFIG_CHANGED.is_set():
                MATRIX_CONFIG_CHANGED.wait(timeout=1.0)
            if SCHEDULE_STOPPED.is_set():
                add_tracker_log("🛑 Đã dừng chế độ tự động 24/24 theo yêu cầu.")
                break
            continue

        s_id = next_s.get("id")
        s_time = next_s.get("time")
        s_label = next_s.get("label")

        now = datetime.datetime.now()
        th, tm = map(int, s_time.split(":"))
        target_dt = now.replace(hour=th, minute=tm, second=0, microsecond=0)
        if target_dt <= now:
            target_dt += datetime.timedelta(days=1)

        # AI Agent: lệch giờ khởi chạy ngẫu nhiên (0..3 phút) để không bao giờ nổ đúng giây :00
        start_jitter = 0
        try:
            from human_agent import load_agent_settings, compute_human_start_jitter
            _ag_cfg = load_agent_settings()
            if _ag_cfg.get("enabled", True):
                start_jitter = compute_human_start_jitter(
                    max_jitter_sec=int(_ag_cfg.get("schedule_jitter_max_sec", 180)),
                    remaining_sec=(target_dt - now).total_seconds(),
                )
        except Exception:
            start_jitter = 0

        if start_jitter > 0:
            target_dt += datetime.timedelta(seconds=start_jitter)

        wait_sec = (target_dt - now).total_seconds()
        mins_left = int(wait_sec // 60)
        day_str = "ngày mai" if target_dt.date() > now.date() else "hôm nay"
        effective_time = target_dt.strftime("%H:%M")

        if start_jitter > 0:
            add_tracker_log(f"⏳ Khung giờ vàng tiếp theo: {s_label} ({day_str} lúc {effective_time}, lệch tự nhiên +{start_jitter}s) - Còn {mins_left} phút nữa.")
        else:
            add_tracker_log(f"⏳ Khung giờ vàng tiếp theo: {s_label} ({day_str} lúc {s_time}) - Còn {mins_left} phút nữa.")
        update_tracker(
            is_running=True,
            status_text=f"⏰ Đang chờ khung {s_label} ({mins_left}p)",
            action_detail=f"Hệ thống AI Agent tự động 24/24. Khung tiếp: {s_label} ({day_str} lúc {effective_time}).",
            countdown=int(wait_sec),
        )

        last_reported_mins = mins_left
        # Chờ đến giờ hẹn, cập nhật đếm ngược thời gian thực & thức dậy ngay nếu user sửa Ma Trận
        while datetime.datetime.now() < target_dt:
            if SCHEDULE_STOPPED.is_set() or MATRIX_CONFIG_CHANGED.is_set():
                break
            rem = (target_dt - datetime.datetime.now()).total_seconds()
            if rem <= 0:
                break
            rem_mins = int(rem // 60)
            if rem_mins != last_reported_mins:
                last_reported_mins = rem_mins
                update_tracker(
                    status_text=f"⏰ Đang chờ khung {s_label} ({rem_mins}p)",
                    countdown=int(rem),
                )
            else:
                update_tracker(countdown=int(rem))
            if MATRIX_CONFIG_CHANGED.wait(timeout=min(1.0, rem)):
                break

        update_tracker(countdown=0)

        if SCHEDULE_STOPPED.is_set():
            add_tracker_log("🛑 Đã dừng chế độ tự động 24/24 theo yêu cầu.")
            break

        if MATRIX_CONFIG_CHANGED.is_set():
            add_tracker_log("🔄 Cấu hình Ma Trận vừa thay đổi — đang cập nhật lại lịch chờ mới...")
            continue

        # Đến khung giờ vàng!
        add_tracker_log(f"\n=======================================================")
        add_tracker_log(f"🚀 ĐẾN KHUNG GIỜ VÀNG: {s_label}! KÍCH HOẠT 3 NICK ĐĂNG 30 BÀI...")
        add_tracker_log(f"=======================================================")

        try:
            bot = TyraFacebookBot()
            with ACTIVE_BOT_LOCK:
                ACTIVE_BOT = bot

            cfg = load_app_config()
            m_headless = cfg.get("headless", False) if (sys.platform == "darwin" or os.environ.get("DISPLAY")) else True
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(bot.run_matrix_slot(s_id, headless=m_headless))
            except Exception as m_err:
                add_tracker_log(f"⚠️ Lỗi khung giờ {s_label}: {m_err}")
            finally:
                loop.close()
                with ACTIVE_BOT_LOCK:
                    ACTIVE_BOT = None
        except Exception as outer_err:
            add_tracker_log(f"⚠️ Lỗi tiến trình khung giờ {s_label}: {outer_err}")
            time.sleep(5)

        if SCHEDULE_STOPPED.is_set():
            break

        time.sleep(10)


def start_matrix_cron_thread():
    global CAMPAIGN_THREAD
    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()
    MATRIX_CONFIG_CHANGED.clear()
    CAMPAIGN_THREAD = threading.Thread(target=run_matrix_cron_loop, daemon=True)
    CAMPAIGN_THREAD.start()


class ToggleMatrixCronPayload(BaseModel):
    enabled: bool

@app.post("/api/matrix/toggle-cron")
def toggle_matrix_cron_endpoint(payload: ToggleMatrixCronPayload):
    """Bật / Tắt chế độ chạy tự động 24/24 theo 4 khung giờ vàng"""
    from matrix_manager import load_matrix_config, save_matrix_config, calculate_next_matrix_slot

    cfg = load_matrix_config()
    cfg["auto_cron_enabled"] = payload.enabled
    cfg["is_active"] = payload.enabled
    save_matrix_config(cfg)

    stop_campaign_internal()
    SCHEDULE_STOPPED.clear()

    if not payload.enabled:
        return {"status": "ok", "message": "Đã tắt chế độ tự động 24/24."}

    start_matrix_cron_thread()

    next_slot = calculate_next_matrix_slot()
    return {
        "status": "ok",
        "message": f"Đã bật tự động 24/24! Khung giờ tiếp theo: {next_slot.get('label')}",
        "next_slot": next_slot
    }


# WebSocket VNC bridge cho màn hình Chrome Live (noVNC) trên cùng cổng 8501
@app.websocket("/novnc/websockify")
async def novnc_websockify_bridge(websocket: WebSocket):
    ws_origin = websocket.headers.get("origin")
    ws_host = (websocket.client.host if websocket.client else "") or ""
    if not _origin_allowed(ws_origin) or (
        ws_host not in _LOOPBACK_HOSTS
        and not _remote_token_ok(websocket.headers, websocket.query_params, websocket.cookies)
    ):
        await websocket.close(code=1008)
        return

    req_proto = websocket.headers.get("sec-websocket-protocol", "")
    subproto = "binary" if "binary" in req_proto else None
    await websocket.accept(subprotocol=subproto)

    from live_browser_session import VNC_PORT
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", VNC_PORT)
    except Exception:
        await websocket.close(code=1011)
        return

    async def _ws_to_tcp():
        try:
            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                data = msg.get("bytes")
                if data is None and msg.get("text") is not None:
                    data = msg["text"].encode("utf-8")
                if data:
                    writer.write(data)
                    await writer.drain()
        except Exception:
            pass

    async def _tcp_to_ws():
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                await websocket.send_bytes(chunk)
        except Exception:
            pass

    try:
        t1 = asyncio.create_task(_ws_to_tcp())
        t2 = asyncio.create_task(_tcp_to_ws())
        _, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
    finally:
        try:
            writer.close()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


# Mount noVNC assets if installed on Linux VPS
if os.path.exists("/usr/share/novnc"):
    app.mount("/novnc", StaticFiles(directory="/usr/share/novnc", html=True), name="novnc")

# Mount static assets
if os.path.exists(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(
            index_file,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return {"message": "Tyra Performance Assistant API is running"}


if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", 8501))
    uvicorn.run("server:app", host=host, port=port, reload=False)
