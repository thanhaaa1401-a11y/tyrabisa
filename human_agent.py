"""
Human-Behavior AI Agent Engine for Tyra Performance Assistant.

Mô phỏng hành vi con người thật ở 4 tầng để giảm thiểu tín hiệu phát hiện tự động từ Meta:
1. Cognitive Session Warmup: Mở đầu phiên sẽ lướt News Feed, dừng đọc bài, di chuột tự nhiên
   và thỉnh thoảng thả Like (có giới hạn an toàn) trước khi đi đăng nhóm.
2. Pre/Post Group Dwell: Vào nhóm không mở khung đăng ngay — cuộn đọc 1–2 bài viết gần nhất,
   dừng đọc vài giây, cuộn nhẹ lên mới bấm mở khung viết; sau khi đăng xong nán lại xem feed.
3. Biomechanical Mouse & Keystroke Dynamics: Rê chuột theo đường cong Bezier + gia tốc tự nhiên
   (ease-in/ease-out, micro-jitter, overshoot) vào vùng nội bộ nút bấm thay vì click cứng (0,0);
   cuộn chuột bằng wheel flicks thay vì scrollTop JS; gõ mở bài theo nhịp người thật trước khi
   chèn phần chi tiết kèm khoảng dừng đọc lại (proofread).
4. Organic Content Brain & Non-Uniform Pacing: Hỗ trợ Gemini / OpenAI API viết lại từng bài
   theo văn phong người môi giới thật (kèm bộ viết lại tổ hợp tự nhiên khi offline), cộng với
   phân phối nghỉ Gaussian / micro-break và lệch giờ khởi chạy khung giờ (schedule jitter).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import random
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
SESSION_CACHE_DIR = os.path.join(BASE_DIR, "session_cache")

DEFAULT_AI_AGENT_SETTINGS: Dict[str, Any] = {
    "enabled": True,
    "warmup_enabled": True,
    "pre_post_browse": True,
    "post_publish_linger": True,
    "organic_like_prob": 0.25,
    "human_mouse": True,
    "human_typing": True,
    "organic_rewriter": True,
    "schedule_jitter_max_sec": 180,
    "micro_break_every": 4,
    "show_inpage_hud": False,
    "llm_provider": "offline",   # "offline" | "gemini" | "openai"
    "llm_api_key": "",
    "llm_model": "",
}


def load_agent_settings() -> Dict[str, Any]:
    """Đọc cấu hình AI Agent từ config.json kết hợp giá trị mặc định & env var."""
    settings = dict(DEFAULT_AI_AGENT_SETTINGS)
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
            raw = cfg.get("ai_agent")
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in settings and v is not None:
                        settings[k] = v
    except Exception:
        pass

    if not settings.get("llm_api_key"):
        env_gemini = (os.environ.get("GEMINI_API_KEY") or "").strip()
        env_openai = (os.environ.get("OPENAI_API_KEY") or "").strip()
        if env_gemini:
            settings["llm_api_key"] = env_gemini
            if settings.get("llm_provider") == "offline":
                settings["llm_provider"] = "gemini"
        elif env_openai:
            settings["llm_api_key"] = env_openai
            if settings.get("llm_provider") == "offline":
                settings["llm_provider"] = "openai"

    return settings


def save_agent_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Lưu cấu hình AI Agent vào config.json (giữ nguyên các trường khác)."""
    cfg: Dict[str, Any] = {}
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f) or {}
    except Exception:
        cfg = {}

    current = load_agent_settings()
    for k, v in updates.items():
        if k in DEFAULT_AI_AGENT_SETTINGS and v is not None:
            current[k] = v

    cfg["ai_agent"] = current
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return current


def get_account_persona(account_id: str = "nick1") -> Dict[str, Any]:
    """
    Sinh và lưu ổn định 'tính cách hành vi' riêng cho từng nick
    (tốc độ gõ, tốc độ đọc, thói quen lướt chuột) để 3 nick không giống hệt nhau.
    """
    clean_id = (account_id or "nick1").lower().strip()
    os.makedirs(SESSION_CACHE_DIR, exist_ok=True)
    persona_path = os.path.join(SESSION_CACHE_DIR, f"{clean_id}_persona.json")
    if os.path.exists(persona_path):
        try:
            with open(persona_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("account_id") == clean_id:
                return data
        except Exception:
            pass

    seed = int(hashlib.sha256(clean_id.encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed)
    persona = {
        "account_id": clean_id,
        "wpm": rng.randint(44, 68),
        "reading_speed_factor": round(rng.uniform(0.88, 1.28), 2),
        "overshoot_prob": round(rng.uniform(0.20, 0.42), 2),
        "scroll_back_prob": round(rng.uniform(0.20, 0.45), 2),
        "hover_pause_ms": rng.randint(110, 260),
        "preferred_tone": rng.choice(["conversational", "friendly_brief", "helpful_local"]),
    }
    try:
        with open(persona_path, "w", encoding="utf-8") as f:
            json.dump(persona, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return persona


def _cubic_bezier_curve(
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    steps: int,
) -> List[Tuple[float, float]]:
    """Tạo quỹ đạo chuột đường cong Bezier bậc 3 với mật độ điểm dồn ở đầu và cuối (Fitts' Law)."""
    pts: List[Tuple[float, float]] = []
    n = max(4, steps)
    for i in range(1, n + 1):
        raw_t = i / n
        # Smoothstep easing (tăng tốc ở đầu, giảm tốc khi tiến sát nút)
        t = raw_t * raw_t * (3.0 - 2.0 * raw_t)
        u = 1.0 - t
        x = (u ** 3) * p0[0] + 3 * (u ** 2) * t * p1[0] + 3 * u * (t ** 2) * p2[0] + (t ** 3) * p3[0]
        y = (u ** 3) * p0[1] + 3 * (u ** 2) * t * p1[1] + 3 * u * (t ** 2) * p2[1] + (t ** 3) * p3[1]
        if i < n:
            x += random.uniform(-1.4, 1.4)
            y += random.uniform(-1.4, 1.4)
        pts.append((round(x, 1), round(y, 1)))
    return pts


def compute_human_cooldown(
    delay_min: int,
    delay_max: int,
    post_index: int = 0,
    micro_break_every: int = 4,
    persona: Optional[Dict[str, Any]] = None,
) -> int:
    """
    Tính thời gian nghỉ tự nhiên (clipped Gaussian + thỉnh thoảng nghỉ giải lao nhẹ)
    thay cho phân phối đều máy móc.
    """
    low = max(5, int(delay_min))
    high = max(low + 5, int(delay_max))
    mean = (low + high) / 2.0
    sigma = max(2.0, (high - low) / 4.2)

    factor = (persona or {}).get("reading_speed_factor", 1.0)
    sampled = random.gauss(mean * factor, sigma)
    base_wait = int(max(low, min(int(high * 1.15), round(sampled))))

    # Thỉnh thoảng con người dừng uống nước / đọc tin nhắn giữa chừng
    if micro_break_every > 0 and post_index > 0 and (post_index % micro_break_every == 0):
        if random.random() < 0.65:
            base_wait += random.randint(18, 48)
    return base_wait


def compute_human_start_jitter(max_jitter_sec: int = 180, remaining_sec: float = 0.0) -> int:
    """
    Sinh độ trễ khởi động ngẫu nhiên (0 -> max_jitter_sec) để khung giờ không bao giờ kích hoạt
    đúng giây :00 lặp đi lặp lại mỗi ngày.
    """
    if max_jitter_sec <= 0 or remaining_sec < 60:
        return 0
    cap = min(int(max_jitter_sec), int(remaining_sec * 0.15))
    if cap <= 5:
        return 0
    return random.randint(8, cap)


class HumanAgentSession:
    """
    Bộ điều khiển hành vi AI cho mỗi phiên chạy trình duyệt:
    giữ vị trí con trỏ, danh sách tài khoản đã warmup trong phiên, và công cụ tương tác trang.
    """

    def __init__(self, settings: Optional[Dict[str, Any]] = None):
        self.settings = settings or load_agent_settings()
        self._cursor_by_page: Dict[int, Tuple[float, float]] = {}
        self._warmed_accounts: set[str] = set()
        self._likes_count: Dict[str, int] = {}

    def refresh_settings(self) -> Dict[str, Any]:
        self.settings = load_agent_settings()
        return self.settings

    def is_enabled(self) -> bool:
        return bool(self.settings.get("enabled", True))

    def _get_cursor(self, page: Any, vp_w: float = 1280.0, vp_h: float = 800.0) -> Tuple[float, float]:
        pid = id(page)
        if pid not in self._cursor_by_page:
            self._cursor_by_page[pid] = (
                random.uniform(vp_w * 0.25, vp_w * 0.72),
                random.uniform(vp_h * 0.18, vp_h * 0.55),
            )
        return self._cursor_by_page[pid]

    async def human_pause(self, min_s: float = 0.4, max_s: float = 1.2, account_id: str = "nick1") -> None:
        persona = get_account_persona(account_id)
        factor = persona.get("reading_speed_factor", 1.0)
        lo = max(0.05, min_s * factor)
        hi = max(lo + 0.05, max_s * factor)
        await asyncio.sleep(random.uniform(lo, hi))

    async def move_mouse_naturally(
        self,
        page: Any,
        target_x: float,
        target_y: float,
        account_id: str = "nick1",
    ) -> None:
        if not page or page.is_closed():
            return
        try:
            vp = page.viewport_size or {"width": 1366, "height": 768}
            vp_w, vp_h = float(vp.get("width", 1366)), float(vp.get("height", 768))
            sx, sy = self._get_cursor(page, vp_w, vp_h)

            tx = max(4.0, min(vp_w - 4.0, float(target_x)))
            ty = max(4.0, min(vp_h - 4.0, float(target_y)))
            dist = math.hypot(tx - sx, ty - sy)

            if dist < 4.0:
                await page.mouse.move(tx, ty)
                self._cursor_by_page[id(page)] = (tx, ty)
                return

            spread = min(140.0, max(25.0, dist * 0.25))
            c1 = (
                sx + (tx - sx) * random.uniform(0.22, 0.42) + random.uniform(-spread, spread),
                sy + (ty - sy) * random.uniform(0.18, 0.45) + random.uniform(-spread * 0.7, spread * 0.7),
            )
            c2 = (
                sx + (tx - sx) * random.uniform(0.58, 0.82) + random.uniform(-spread * 0.6, spread * 0.6),
                sy + (ty - sy) * random.uniform(0.55, 0.85) + random.uniform(-spread * 0.5, spread * 0.5),
            )
            steps = int(max(10, min(28, dist / 28.0)))

            persona = get_account_persona(account_id)
            overshoot_x, overshoot_y = tx, ty
            do_overshoot = dist > 220 and random.random() < persona.get("overshoot_prob", 0.3)
            if do_overshoot:
                angle = math.atan2(ty - sy, tx - sx)
                over_d = random.uniform(6.0, 16.0)
                overshoot_x = max(4.0, min(vp_w - 4.0, tx + math.cos(angle) * over_d))
                overshoot_y = max(4.0, min(vp_h - 4.0, ty + math.sin(angle) * over_d))

            pts = _cubic_bezier_curve((sx, sy), c1, c2, (overshoot_x, overshoot_y), steps)
            for px, py in pts:
                await page.mouse.move(px, py)
                await asyncio.sleep(random.uniform(0.006, 0.018))

            if do_overshoot:
                await asyncio.sleep(random.uniform(0.04, 0.11))
                for k in range(1, 5):
                    frac = k / 4.0
                    cx = overshoot_x + (tx - overshoot_x) * frac
                    cy = overshoot_y + (ty - overshoot_y) * frac
                    await page.mouse.move(cx, cy)
                    await asyncio.sleep(random.uniform(0.01, 0.022))

            self._cursor_by_page[id(page)] = (tx, ty)
        except Exception:
            pass

    async def human_click_locator(
        self,
        page: Any,
        locator: Any,
        account_id: str = "nick1",
        timeout_ms: int = 3500,
    ) -> bool:
        """Cuộn nhẹ tới phần tử, rê chuột đường cong Bezier vào điểm ngẫu nhiên bên trong nút rồi bấm."""
        if not page or page.is_closed():
            return False

        use_human_mouse = self.is_enabled() and bool(self.settings.get("human_mouse", True))
        try:
            await locator.scroll_into_view_if_needed(timeout=timeout_ms)
        except Exception:
            pass

        if use_human_mouse:
            try:
                box = await locator.bounding_box(timeout=min(timeout_ms, 2000))
                if box and box.get("width", 0) >= 6 and box.get("height", 0) >= 6:
                    rx = box["x"] + box["width"] * max(0.18, min(0.82, random.gauss(0.5, 0.14)))
                    ry = box["y"] + box["height"] * max(0.20, min(0.80, random.gauss(0.5, 0.14)))
                    await self.move_mouse_naturally(page, rx, ry, account_id=account_id)
                    persona = get_account_persona(account_id)
                    await asyncio.sleep(random.uniform(0.08, persona.get("hover_pause_ms", 200) / 1000.0))
                    await page.mouse.down()
                    await asyncio.sleep(random.uniform(0.045, 0.125))
                    await page.mouse.up()
                    return True
            except Exception:
                pass

        try:
            await locator.click(timeout=timeout_ms)
            return True
        except Exception:
            try:
                await locator.click(force=True, timeout=timeout_ms)
                return True
            except Exception:
                try:
                    await locator.evaluate("el => el.click()")
                    return True
                except Exception:
                    return False

    async def human_wheel_scroll(
        self,
        page: Any,
        total_delta_y: int,
        account_id: str = "nick1",
        allow_read_back: bool = True,
    ) -> None:
        """Cuộn trang bằng mouse.wheel từng nhịp giống thao tác lăn chuột / trackpad thật."""
        if not page or page.is_closed() or total_delta_y == 0:
            return
        try:
            direction = 1 if total_delta_y > 0 else -1
            remaining = abs(int(total_delta_y))
            while remaining > 0:
                chunk = min(remaining, random.randint(95, 235))
                await page.mouse.wheel(0, direction * chunk)
                remaining -= chunk
                await asyncio.sleep(random.uniform(0.035, 0.11))

            if allow_read_back and abs(total_delta_y) > 300:
                persona = get_account_persona(account_id)
                if random.random() < persona.get("scroll_back_prob", 0.3):
                    await asyncio.sleep(random.uniform(0.4, 1.1))
                    back_delta = random.randint(65, 145)
                    for _ in range(2):
                        await page.mouse.wheel(0, -direction * (back_delta // 2))
                        await asyncio.sleep(random.uniform(0.05, 0.12))
        except Exception:
            pass

    async def human_type_composer(
        self,
        page: Any,
        textbox: Any,
        copied_text: str,
        account_id: str = "nick1",
        log: Optional[Callable[[str], None]] = None,
    ) -> str:
        """
        Nhập nội dung vào khung soạn thảo Facebook tự nhiên:
        - Gõ thật 1 phần câu mở đầu (nhịp WPM theo từng nick, có ngắt câu tự nhiên)
        - Sau đó dán phần thân còn lại (giống môi giới gõ câu chào rồi dán thông số từ ghi chú)
        - Tạm dừng đọc kiểm tra bài trước khi bấm Đăng.
        """
        if not copied_text:
            return ""

        use_human_typing = self.is_enabled() and bool(self.settings.get("human_typing", True))
        if not use_human_typing:
            try:
                await page.keyboard.insert_text(copied_text)
                await page.wait_for_timeout(400)
                return (await textbox.inner_text()).strip()
            except Exception:
                return ""

        persona = get_account_persona(account_id)
        wpm = persona.get("wpm", 52)
        avg_char_sec = 60.0 / max(25.0, wpm * 5.0)

        lines = copied_text.splitlines()
        # Gõ tay dòng mở đầu ngắn (tối đa ~70 ký tự không emoji phức tạp, phần còn lại dán tự nhiên)
        first_line = (lines[0] if lines else copied_text).strip()
        rest_lines = "\n".join(lines[1:]) if len(lines) > 1 else ""

        # Tách phần ASCII/chữ Việt chuẩn dễ gõ (tránh gõ từng codepoint với emoji surrogate)
        type_prefix = first_line[:68] if len(first_line) > 0 else ""
        # Tránh cắt giữa surrogate pair hay emoji: chỉ lấy ký tự Latin/chữ Việt phổ thông ở phần đầu
        clean_prefix = ""
        for ch in type_prefix:
            if ord(ch) < 0x10000:
                clean_prefix += ch
            else:
                break
        remaining_first = first_line[len(clean_prefix):]
        rest_to_paste = remaining_first + ("\n" + rest_lines if rest_lines else "")

        if len(clean_prefix) >= 8:
            if log:
                log(f"⌨️ [AI Agent] {account_id.upper()} đang gõ câu mở đầu theo nhịp tay thật ({len(clean_prefix)} ký tự)...")
            neighbor_keys = {"a": "s", "s": "d", "d": "f", "e": "r", "r": "t", "n": "m", "o": "p", "i": "u", "t": "y"}
            typo_used = False
            i = 0
            while i < len(clean_prefix):
                ch = clean_prefix[i]
                if not typo_used and 4 <= i <= len(clean_prefix) - 4 and ch in neighbor_keys and random.random() < 0.04:
                    typo_used = True
                    try:
                        await page.keyboard.type(neighbor_keys[ch])
                        await asyncio.sleep(random.uniform(0.12, 0.28))
                        await page.keyboard.press("Backspace")
                        await asyncio.sleep(random.uniform(0.08, 0.18))
                    except Exception:
                        pass
                try:
                    await page.keyboard.type(ch)
                except Exception:
                    try:
                        await page.keyboard.insert_text(ch)
                    except Exception:
                        pass
                delay = avg_char_sec * random.uniform(0.55, 1.55)
                if ch in (" ", ",", ".", "-", "!"):
                    delay += random.uniform(0.04, 0.14)
                await asyncio.sleep(min(0.28, delay))
                i += 1

            # Dừng nhẹ giống người mở ghi chú lấy phần thông tin chi tiết căn phòng
            await self.human_pause(0.45, 1.05, account_id=account_id)

        if rest_to_paste:
            # Dán phần thân chi tiết theo từng đoạn ngắn (tránh bắn 1 lần 1000 ký tự trong 1ms)
            paragraphs = [p for p in re.split(r"(\n\n)", rest_to_paste) if p != ""]
            if len(paragraphs) <= 1:
                try:
                    await page.keyboard.insert_text(rest_to_paste)
                except Exception:
                    pass
            else:
                for p_idx, part in enumerate(paragraphs):
                    try:
                        await page.keyboard.insert_text(part)
                    except Exception:
                        pass
                    if p_idx < len(paragraphs) - 1 and len(part.strip()) > 0:
                        await asyncio.sleep(random.uniform(0.18, 0.52))

        try:
            await textbox.dispatch_event("input")
        except Exception:
            pass

        # Tạm dừng ngắn giống người đọc lại bài đăng trước khi gắn/kiểm tra xong
        await self.human_pause(0.9, 1.9, account_id=account_id)
        try:
            return (await textbox.inner_text()).strip()
        except Exception:
            return ""

    def should_write_text_first(self) -> bool:
        """Luân phiên tự nhiên giữa viết chữ trước rồi chọn ảnh (~45%) và tải ảnh trước (~55%)."""
        if not self.is_enabled():
            return False
        return random.random() < 0.45

    async def _maybe_expand_see_more(self, page: Any, account_id: str = "nick1") -> bool:
        """Thi thoảng bấm 'Xem thêm' để đọc nội dung bài viết dài giống người thật."""
        if not page or page.is_closed():
            return False
        try:
            see_more = page.locator(
                "div[role='article'] div[role='button']:has-text('Xem thêm'), "
                "div[role='article'] div[role='button']:has-text('See more')"
            )
            cnt = await see_more.count()
            if cnt > 0:
                target = see_more.nth(random.randint(0, min(cnt - 1, 2)))
                if await target.is_visible(timeout=600):
                    ok = await self.human_click_locator(page, target, account_id=account_id, timeout_ms=2000)
                    if ok:
                        await self.human_pause(1.2, 2.8, account_id=account_id)
                        return True
        except Exception:
            pass
        return False

    async def warmup_home_feed(
        self,
        ctx: Any,
        account_id: str = "nick1",
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        Làm nóng phiên làm việc khi mới mở trình duyệt cho 1 nick:
        Lướt News Feed Facebook, thi thoảng bấm 'Xem thêm', dừng đọc bài,
        ghé tab Thông báo (~25%), và thả Like tự nhiên tối đa 1 bài.
        Chỉ chạy tối đa 1 lần cho mỗi nick trong 1 chiến dịch.
        """
        clean_id = (account_id or "nick1").lower().strip()
        if not self.is_enabled() or not self.settings.get("warmup_enabled", True):
            return
        if clean_id in self._warmed_accounts:
            return
        self._warmed_accounts.add(clean_id)

        if not ctx:
            return

        page = None
        try:
            page = await ctx.new_page()
            if log:
                log(f"🧠 [AI Agent] {clean_id.upper()} đang dạo News Feed làm nóng phiên tự nhiên...")
            await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=22000)
            await self.human_pause(1.8, 3.4, account_id=clean_id)

            scroll_rounds = random.randint(2, 4)
            expanded_once = False
            for _ in range(scroll_rounds):
                await self.human_wheel_scroll(page, random.randint(420, 900), account_id=clean_id)
                await self.human_pause(1.8, 3.8, account_id=clean_id)

                if not expanded_once and random.random() < 0.35:
                    expanded_once = await self._maybe_expand_see_more(page, account_id=clean_id)

                # Rê chuột lướt qua vùng nội dung bài viết đang xem
                try:
                    vp = page.viewport_size or {"width": 1366, "height": 768}
                    await self.move_mouse_naturally(
                        page,
                        random.uniform(vp["width"] * 0.28, vp["width"] * 0.68),
                        random.uniform(vp["height"] * 0.25, vp["height"] * 0.68),
                        account_id=clean_id,
                    )
                except Exception:
                    pass

            # Thỉnh thoảng mở qua mục Thông báo giống thói quen người mở FB
            if random.random() < 0.25:
                try:
                    notif_btn = page.locator("a[aria-label*='Thông báo'], div[aria-label*='Thông báo'], a[aria-label*='Notifications']").first
                    if await notif_btn.is_visible(timeout=800):
                        await self.human_click_locator(page, notif_btn, account_id=clean_id, timeout_ms=2000)
                        await self.human_pause(1.6, 3.0, account_id=clean_id)
                except Exception:
                    pass

            # Tương tác hữu cơ nhẹ (tối đa 1 Like/phiên warmup nếu chưa like)
            like_prob = float(self.settings.get("organic_like_prob", 0.25))
            if self._likes_count.get(clean_id, 0) < 1 and random.random() < like_prob:
                try:
                    like_btns = page.locator(
                        "div[role='article'] div[role='button'][aria-label='Thích'], "
                        "div[role='article'] div[role='button'][aria-label='Like']"
                    )
                    cnt = await like_btns.count()
                    if cnt > 0:
                        idx = random.randint(0, min(cnt - 1, 3))
                        target_like = like_btns.nth(idx)
                        if await target_like.is_visible(timeout=800):
                            pressed = (await target_like.get_attribute("aria-pressed") or "").lower()
                            if pressed != "true":
                                ok_like = await self.human_click_locator(page, target_like, account_id=clean_id, timeout_ms=2500)
                                if ok_like:
                                    self._likes_count[clean_id] = self._likes_count.get(clean_id, 0) + 1
                                    if log:
                                        log(f"👍 [AI Agent] {clean_id.upper()} thả Thích tự nhiên 1 bài viết trên Bảng tin.")
                                    await self.human_pause(1.2, 2.5, account_id=clean_id)
                except Exception:
                    pass
        except Exception as warm_err:
            if log:
                log(f"ℹ️ [AI Agent] Warmup nhẹ {clean_id.upper()}: {warm_err}")
        finally:
            try:
                if page and not page.is_closed():
                    await page.close()
            except Exception:
                pass

    async def browse_group_before_post(
        self,
        fb_page: Any,
        group_name: str,
        account_id: str = "nick1",
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        Khi vừa vào trang nhóm Facebook:
        Con người luôn lướt xem vài bài mới đăng trong nhóm, thỉnh thoảng mở đọc 'Xem thêm',
        rồi mới cuộn lại lên ô viết bài, không bao giờ vào trang 0.8s là bấm 'Bạn viết gì đi'.
        """
        if not fb_page or fb_page.is_closed():
            return
        if not self.is_enabled() or not self.settings.get("pre_post_browse", True):
            return
        try:
            if log:
                log(f"👀 [AI Agent] {account_id.upper()} đang lướt đọc bài mới trong nhóm '{group_name}'...")
            await self.human_pause(1.4, 2.6, account_id=account_id)

            bursts = random.randint(1, 2)
            total_scrolled = 0
            for _ in range(bursts):
                d_scroll = random.randint(320, 620)
                total_scrolled += d_scroll
                await self.human_wheel_scroll(fb_page, d_scroll, account_id=account_id)
                await self.human_pause(1.6, 3.2, account_id=account_id)

            if random.random() < 0.30:
                await self._maybe_expand_see_more(fb_page, account_id=account_id)

            # Rê chuột sang bài viết đang đọc
            try:
                vp = fb_page.viewport_size or {"width": 1366, "height": 768}
                await self.move_mouse_naturally(
                    fb_page,
                    random.uniform(vp["width"] * 0.28, vp["width"] * 0.68),
                    random.uniform(vp["height"] * 0.30, vp["height"] * 0.65),
                    account_id=account_id,
                )
            except Exception:
                pass

            # Cuộn ngược lên lại đầu nhóm nơi có khung tạo bài viết
            await self.human_wheel_scroll(fb_page, -max(460, total_scrolled + 120), account_id=account_id, allow_read_back=False)
            await self.human_pause(0.8, 1.7, account_id=account_id)
        except Exception:
            pass

    async def linger_after_post(
        self,
        fb_page: Any,
        account_id: str = "nick1",
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Nán lại xem lướt nhóm vài giây sau khi đăng bài xong thay vì đóng tab ngay lập tức."""
        if not fb_page or fb_page.is_closed():
            return
        if not self.is_enabled() or not self.settings.get("post_publish_linger", True):
            return
        try:
            if log:
                log(f"☕ [AI Agent] {account_id.upper()} xem lại bài vừa đăng vài giây trước khi rời nhóm...")
            await self.human_pause(1.5, 3.0, account_id=account_id)
            await self.human_wheel_scroll(fb_page, random.randint(180, 440), account_id=account_id, allow_read_back=False)
            if random.random() < 0.50:
                try:
                    vp = fb_page.viewport_size or {"width": 1366, "height": 768}
                    await self.move_mouse_naturally(
                        fb_page,
                        random.uniform(vp["width"] * 0.30, vp["width"] * 0.75),
                        random.uniform(vp["height"] * 0.15, vp["height"] * 0.55),
                        account_id=account_id,
                    )
                except Exception:
                    pass
            await self.human_pause(1.2, 3.2, account_id=account_id)
        except Exception:
            pass


def _call_llm_rewrite_sync(
    content: str,
    template_name: str,
    district: str,
    group_name: str,
    account_id: str,
    settings: Dict[str, Any],
) -> Optional[str]:
    """
    Gọi LLM (Google Gemini hoặc OpenAI-compatible) để viết lại bài đăng theo văn phong tự nhiên.
    Trả về None nếu không có API key hoặc lỗi mạng để fallback sang bộ viết lại offline.
    """
    provider = (settings.get("llm_provider") or "offline").lower().strip()
    api_key = (settings.get("llm_api_key") or "").strip()
    if not api_key or provider == "offline":
        return None

    persona = get_account_persona(account_id)
    tone_desc = {
        "conversational": "thân thiện, tự nhiên như người đang cho thuê phòng nhắn trong nhóm",
        "friendly_brief": "ngắn gọn, rõ ý, thân thiện, tránh dùng nhiều icon lặp lại",
        "helpful_local": "nhiệt tình, am hiểu khu vực, chia sẻ thông tin thực tế",
    }.get(persona.get("preferred_tone", "conversational"), "tự nhiên, thân thiện")

    system_prompt = (
        "Bạn là người môi giới / chủ nhà thật đăng bài cho thuê phòng trên các hội nhóm Facebook ở TP.HCM. "
        "Hãy viết lại tin đăng bên dưới sao cho tự nhiên, chân thật như người Việt viết tay.\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. GIỮ NGUYÊN CHÍNH XÁC số điện thoại/Zalo, giá (nếu có), tên đường và quận.\n"
        "2. KHÔNG dùng chữ IN HOA toàn bộ tiêu đề (tránh kiểu 'SIÊU PHẨM CỰC CHILL'), KHÔNG gắn emoji giống nhau đầu mọi dòng.\n"
        "3. Thay đổi cấu trúc tự nhiên (lúc viết đoạn văn ngắn, lúc liệt kê vài gạch đầu dòng nhẹ nhàng).\n"
        "4. Văn phong: " + tone_desc + ".\n"
        "5. Chỉ trả về đúng nội dung bài đăng hoàn chỉnh, không giải thích thêm."
    )
    user_prompt = (
        f"Khu vực: {district or 'TP.HCM'}\n"
        f"Tên nhóm sắp đăng: {group_name or 'Hội thuê phòng'}\n"
        f"Mẫu gốc ({template_name}):\n{content.strip()}"
    )

    try:
        if provider == "gemini":
            model = (settings.get("llm_model") or "gemini-2.0-flash").strip()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            body = json.dumps({
                "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
                "generationConfig": {"temperature": 0.85, "maxOutputTokens": 700},
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cands = data.get("candidates") or []
            if cands:
                parts = (cands[0].get("content") or {}).get("parts") or []
                text = "".join(p.get("text", "") for p in parts).strip()
                if len(text) >= 30:
                    return text
        elif provider == "openai":
            model = (settings.get("llm_model") or "gpt-4o-mini").strip()
            url = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
            body = json.dumps({
                "model": model,
                "temperature": 0.85,
                "max_tokens": 700,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices") or []
            if choices:
                text = ((choices[0].get("message") or {}).get("content") or "").strip()
                if len(text) >= 30:
                    return text
    except Exception:
        return None
    return None


async def generate_agent_post_text(
    base_content: str,
    template_name: str = "",
    district: str = "",
    group_name: str = "",
    account_id: str = "nick1",
    variant_index: int = 0,
    settings: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """
    Sinh nội dung bài viết tự nhiên cho lượt đăng hiện tại.
    Trả về (content, source_label):
      - Thử LLM API nếu được cấu hình
      - Fallback sang bộ viết lại tổ hợp tự nhiên (ai_spin_helper.generate_organic_human_post).
    """
    cfg = settings or load_agent_settings()
    if not base_content or not base_content.strip():
        return "", "empty"

    if not cfg.get("enabled", True) or not cfg.get("organic_rewriter", True):
        return base_content.strip(), "original"

    llm_text = await asyncio.to_thread(
        _call_llm_rewrite_sync,
        base_content,
        template_name,
        district,
        group_name,
        account_id,
        cfg,
    )
    if llm_text and len(llm_text.strip()) >= 30:
        return llm_text.strip(), f"llm:{cfg.get('llm_provider', 'llm')}"

    try:
        from ai_spin_helper import generate_organic_human_post
        organic = generate_organic_human_post(
            content=base_content,
            template_name=template_name,
            district=district,
            group_name=group_name,
            account_id=account_id,
            variant_index=variant_index,
        )
        if organic and len(organic.strip()) >= 25:
            return organic.strip(), "organic_rewriter"
    except Exception:
        pass

    return base_content.strip(), "original"
