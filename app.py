"""
Giao diện Trợ lý Đăng bài & Hẹn giờ BĐS (Tyra Performance + Facebook)
Tối ưu hóa:
1. 🌐 Hoạt động 100% trên Safari (Giao diện mở bằng Safari)
2. 👁️ Bot chạy ngầm hoàn toàn (Headless Mode - Không hiện cửa sổ Chrome làm phiền)
3. 🔐 Tự động đăng nhập Tyrahome khi hết phiên
4. 📂 Chọn mẫu có sẵn hoặc Tạo mẫu mới & Spin AI
5. 📍 Lọc nhóm theo Quận cho Sales Căn hộ dịch vụ (CHDV)
6. ⏰ Hẹn giờ tự động + Tự động báo bài ghi nhận KPI
"""

import asyncio
import datetime
import os
import queue
import socket
import threading
import time
from PIL import Image
import pandas as pd
import streamlit as st

from bot_engine import TyraFacebookBot
from district_helper import (
    DISTRICT_KEYWORDS,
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
    reset_tracker,
    stop_tracker,
    update_tracker,
)

CURRENT_ACTIVE_BOT = None


def stop_current_campaign():
    global CURRENT_ACTIVE_BOT
    if CURRENT_ACTIVE_BOT:
        CURRENT_ACTIVE_BOT.should_stop = True
        try:
            loop = asyncio.new_event_loop()
            loop.run_until_complete(CURRENT_ACTIVE_BOT.disconnect())
            loop.close()
        except Exception:
            pass
        CURRENT_ACTIVE_BOT = None
    stop_tracker("Chiến dịch đã được dừng.")

# Cấu hình giao diện Streamlit
st.set_page_config(
    page_title="Trợ lý Đăng bài BĐS · Tyra CHDV Safari",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded"
)

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Khởi tạo session state
if "logs" not in st.session_state:
    st.session_state.logs = []
if "is_running" not in st.session_state:
    st.session_state.is_running = False
if "bot_instance" not in st.session_state:
    st.session_state.bot_instance = None
if "log_queue" not in st.session_state:
    st.session_state.log_queue = queue.Queue()
if "cached_groups" not in st.session_state:
    st.session_state.cached_groups = load_groups_cache()
if "saved_templates" not in st.session_state:
    st.session_state.saved_templates = []


def run_campaign_thread(
    use_saved_template, selected_template_name,
    template_name, content, image_paths, spin_mode,
    target_districts, allow_general, mandatory_always,
    max_groups, delay_min, delay_max, headless, q
):
    """Luồng chạy ngầm điều khiển tự động hóa Playwright"""
    global CURRENT_ACTIVE_BOT
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def log(msg):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        q.put(f"[{timestamp}] {msg}")

    bot = TyraFacebookBot()
    CURRENT_ACTIVE_BOT = bot

    async def execute():
        try:
            log("🚀 Bắt đầu kích hoạt trình điều khiển tự động (chạy ngầm)..." if headless else "🚀 Mở trình duyệt điều khiển...")
            connected = await bot.connect(log_callback=log, headless=headless)
            if not connected:
                log("❌ Không thể khởi động trình duyệt. Vui lòng kiểm tra lại quyền.")
                return

            # Bước 1: Chuẩn bị Mẫu bài viết
            if use_saved_template and selected_template_name:
                log(f"📂 BƯỚC 1: Chọn mẫu có sẵn trên Tyrahome: '{selected_template_name}'...")
                await bot.select_template_on_tyra(selected_template_name, log_callback=log)
            elif content.strip():
                log("📝 BƯỚC 1: Bắt đầu tạo mẫu mới và spin nội dung trên Tyrahome...")
                success = await bot.create_template_and_spin(
                    template_name=template_name,
                    content=content,
                    image_paths=image_paths,
                    spin_mode=spin_mode,
                    log_callback=log
                )
                if not success:
                    log("⚠️ Tiếp tục thử đăng bài theo mẫu hiện tại...")

            # Bước 2: Bắt đầu chu trình lọc theo quận và đăng bài
            log("\n🚀 BƯỚC 2: Bắt đầu lọc nhóm theo quận và đăng bài...")
            await bot.post_to_facebook_groups(
                target_districts=target_districts,
                allow_general=allow_general,
                mandatory_always=mandatory_always,
                max_groups=max_groups,
                delay_min=delay_min,
                delay_max=delay_max,
                image_paths=image_paths,
                log_callback=log
            )

            await bot.disconnect()
            log("🎉 Hoàn tất toàn bộ công việc!")
        except Exception as ex:
            log(f"⚠️ Có lỗi trong quá trình thực hiện: {ex}")
        finally:
            await bot.disconnect()

    try:
        loop.run_until_complete(execute())
    finally:
        CURRENT_ACTIVE_BOT = None
        loop.close()


def schedule_wait_and_run(
    run_time_str, use_saved_template, selected_template_name,
    template_name, content, image_paths, spin_mode,
    target_districts, allow_general, mandatory_always,
    max_groups, delay_min, delay_max, headless, q
):
    """Chờ đến giờ hẹn rồi mới chạy"""
    target_hour, target_minute = map(int, run_time_str.split(":"))
    now = datetime.datetime.now()
    target_dt = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)

    if target_dt <= now:
        target_dt += datetime.timedelta(days=1)

    wait_seconds = (target_dt - now).total_seconds()
    q.put(f"⏰ Đã đặt lịch: Sẽ tự động chạy vào lúc {target_dt.strftime('%H:%M ngày %d/%m/%Y')} (còn {int(wait_seconds//60)} phút nữa).")

    time.sleep(wait_seconds)
    run_campaign_thread(
        use_saved_template, selected_template_name,
        template_name, content, image_paths, spin_mode,
        target_districts, allow_general, mandatory_always,
        max_groups, delay_min, delay_max, headless, q
    )


# --- GIAO DIỆN STREAMLIT ---

st.markdown("""
<style>
    .main-header {
        font-size: 26px;
        font-weight: 700;
        color: #1E3A8A;
        margin-bottom: 5px;
    }
    .sub-header {
        font-size: 14px;
        color: #4B5563;
        margin-bottom: 20px;
    }
</style>
""", unsafe_allow_html=True)

st.markdown('<div class="main-header">🏢 Trợ Lý Tự Động Đăng Bài & Hẹn Giờ CHDV</div>', unsafe_allow_html=True)
st.markdown('<div class="sub-header">Tối Ưu Riêng Cho Safari · Bot Chạy Ngầm Tuyệt Đối · Lọc Quận & Báo Bài KPI Tự Động</div>', unsafe_allow_html=True)

# Sidebar
with st.sidebar:
    st.header("⚙️ Cấu Hình Hệ Thống")
    st.success("🟢 Chế độ Safari: ĐÃ KÍCH HOẠT")
    
    headless_mode = st.checkbox("👁️ Chạy ngầm (Ẩn hoàn toàn, không hiện cửa sổ)", value=True)

    st.markdown("---")
    st.subheader("🔐 Tài Khoản Tyrahome")
    st.caption("Tự động đăng nhập khi hết phiên làm việc:")

    cfg = load_app_config()
    current_email = cfg.get("tyra_email", "")
    current_pass = cfg.get("tyra_password", "")

    input_email = st.text_input("Email:", value=current_email, placeholder="ten@tyrahome.vn")
    input_pass = st.text_input("Mật khẩu:", value=current_pass, type="password")

    if st.button("💾 Lưu tài khoản"):
        cfg["tyra_email"] = input_email
        cfg["tyra_password"] = input_pass
        save_app_config(cfg)
        st.success("✅ Đã lưu tài khoản an toàn trên máy Mac của bạn!")

    st.markdown("---")
    st.subheader("🌐 Tài Khoản Facebook")
    st.caption("Nếu chưa đăng nhập Facebook trên máy này, hãy bấm để đăng nhập 1 lần duy nhất:")
    if st.button("🔑 Mở Facebook đăng nhập (1 lần)", use_container_width=True):
        stop_current_campaign()
        with st.spinner("Đang mở Facebook trên Chrome... Vui lòng nhập tài khoản và đăng nhập trên cửa sổ Chrome vừa hiện"):
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            bot = TyraFacebookBot()
            success = loop.run_until_complete(bot.open_facebook_login_window())
            loop.close()
            if success:
                st.success("🎉 Đã đăng nhập Facebook thành công! Phiên đã được lưu vĩnh viễn trên máy.")
                update_tracker(need_fb_login=False, action_detail="Facebook đã sẵn sàng! Bạn có thể bấm Bắt đầu chiến dịch.")
            else:
                st.info("Đã đóng cửa sổ đăng nhập Facebook.")

# Đọc log
while not st.session_state.log_queue.empty():
    st.session_state.logs.append(st.session_state.log_queue.get())

tab_create, tab_groups, tab_logs, tab_guide = st.tabs([
    "📝 Đăng Bài & Lên Lịch",
    "📋 Quét & Xem Trước Nhóm (Theo Quận)",
    "📊 Nhật Ký Hoạt Động",
    "📖 Hướng Dẫn"
])

with tab_create:
    st.subheader("1. Nguồn Mẫu Nội Dung")
    template_source = st.radio(
        "Bạn muốn dùng bài viết nào?",
        options=["saved", "new"],
        format_func=lambda x: "📂 Chọn Mẫu Đã Lưu Trên Tyrahome (Không cần nhập lại STT hay ảnh)" if x == "saved" else "➕ Tạo Mẫu Mới & Spin AI (Khi có căn phòng mới)",
        horizontal=True
    )

    use_saved_template = (template_source == "saved")
    selected_template_name = ""
    template_name = ""
    content = ""
    saved_image_paths = []
    spin_mode = "ai"

    col_left, col_right = st.columns([3, 2])

    with col_left:
        if use_saved_template:
            st.info("✨ **Chế độ nhanh:** Tyrahome đã lưu sẵn nội dung và ảnh. Bạn chỉ cần chọn mẫu để đăng!")
            
            col_sync1, col_sync2 = st.columns([2, 1])
            with col_sync2:
                if st.button("🔄 Đọc mẫu từ Tyrahome"):
                    with st.spinner("Đang kết nối Tyrahome đọc danh sách mẫu..."):
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        bot = TyraFacebookBot()
                        async def get_t():
                            await bot.connect(headless=True)
                            res = await bot.fetch_saved_templates_from_tyra()
                            await bot.disconnect()
                            return res
                        try:
                            st.session_state.saved_templates = loop.run_until_complete(get_t())
                            st.success(f"Đã đọc {len(st.session_state.saved_templates)} mẫu!")
                        except Exception as e:
                            st.error(f"Lỗi: {e}")
                        finally:
                            loop.close()

            with col_sync1:
                template_options = [t["name"] for t in st.session_state.saved_templates]
                if not template_options:
                    template_options = ["TEST_PLAYWRIGHT_01", "ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1"]

                selected_template_name = st.selectbox(
                    "Chọn Mẫu Bài Viết Đã Lưu:",
                    options=template_options
                )
                st.caption(f"Đang chọn: **{selected_template_name}**")

        else:
            st.markdown("#### Nhập thông tin căn hộ mới")
            template_name = st.text_input(
                "Tên mẫu (Ví dụ: Hoàng Sa Q1 - 2PN Ban công):",
                placeholder="Để trống: tự động lấy dòng đầu tiên của bài viết"
            )

            content = st.text_area(
                "Nội dung chính (STT gốc):",
                height=160,
                placeholder="""📍 CHO THUÊ CĂN HỘ CHDV CAO CẤP TÂN ĐỊNH, QUẬN 1 📍
- Vị trí: Mặt tiền bờ kè Hoàng Sa, qua Phú Nhuận, Bình Thạnh, Q3 chỉ 2 phút
- Phòng full nội thất: Giường nệm, tủ áo, máy lạnh, máy giặt riêng, bếp nấu ăn
- Giá thuê: 8.5 triệu/tháng
- Không chung chủ, giờ giấc tự do, cửa khóa vân tay an ninh
📞 Xem phòng trực tiếp liên hệ: 09xx xxx xxx"""
            )

            st.markdown("#### Hình ảnh đính kèm (Tối đa 10 ảnh)")
            uploaded_files = st.file_uploader(
                "Kéo thả hoặc chọn ảnh căn phòng từ máy Mac:",
                type=["jpg", "jpeg", "png", "webp"],
                accept_multiple_files=True
            )

            if uploaded_files:
                st.write(f"Đã chọn **{len(uploaded_files)}** hình ảnh:")
                cols = st.columns(min(len(uploaded_files), 5))
                for idx, file in enumerate(uploaded_files[:10]):
                    save_path = os.path.join(UPLOAD_DIR, file.name)
                    with open(save_path, "wb") as f:
                        f.write(file.getbuffer())
                    saved_image_paths.append(save_path)
                    with cols[idx % 5]:
                        img = Image.open(save_path)
                        st.image(img, use_container_width=True, caption=file.name[:12])

            spin_mode = st.radio(
                "Phương thức Spin trên Tyrahome:",
                options=["ai", "fast"],
                format_func=lambda x: "✨ Spin bằng AI (Chuẩn văn phong, tự nhiên)" if x == "ai" else "🪄 Spin nhanh (Tốc độ cao)",
                index=0
            )

        st.markdown("---")
        st.subheader("2. Vị trí & Khu vực Căn hộ (Lọc Quận)")
        all_districts = list(DISTRICT_KEYWORDS.keys())
        target_districts = st.multiselect(
            "Chọn các quận phù hợp với căn phòng này:",
            options=all_districts,
            default=["Quận 1"],
            help="Chọn quận nơi có căn hộ của bạn. Hệ thống sẽ chỉ lọc và đăng vào các nhóm thuộc quận này."
        )

        col_chk1, col_chk2 = st.columns(2)
        with col_chk1:
            allow_general = st.checkbox("🌐 Kèm nhóm chung TP.HCM (Sài Gòn/Expats)", value=False, help="Mở rộng thêm các nhóm tìm phòng toàn Sài Gòn & cộng đồng người nước ngoài (+13 nhóm)")
        with col_chk2:
            mandatory_always = st.checkbox("⭐ Kèm nhóm 'Bắt buộc · Team' (quận khác)", value=False, help="Chỉ bật nếu bạn muốn trả KPI tất cả nhóm team bất kể quận")

        # --- TÍNH TOÁN DANH SÁCH NHÓM PHÙ HỢP CHÍNH XÁC THEO BỘ LỌC QUẬN ---
        cached_all_groups = st.session_state.get("cached_groups", []) or load_groups_cache()
        strict_groups = []
        general_groups = []
        team_groups = []
        suitable_groups = []

        for g in cached_all_groups:
            name = g["name"]
            is_man = g.get("is_mandatory", False)
            suitable, reason = is_group_suitable(
                group_name=name,
                target_districts=target_districts,
                allow_general=allow_general,
                is_mandatory=is_man,
                mandatory_always=mandatory_always
            )
            if suitable:
                dists = identify_districts(name)
                is_dist_match = any(d in dists for d in target_districts)
                if is_dist_match:
                    strict_groups.append(name)
                elif "Nhóm chung TP.HCM" in dists:
                    general_groups.append(name)
                else:
                    team_groups.append(name)
                suitable_groups.append((name, reason))

        total_suitable = len(suitable_groups)

    with col_right:
        st.subheader("3. Cấu hình Số lượng & An toàn")

        if total_suitable > 0:
            dist_str = ", ".join(target_districts) if target_districts else "Các quận đã chọn"
            st.info(f"🎯 **Tìm thấy {total_suitable} nhóm khả dụng** cho: **{dist_str}**")

            # Thống kê phân loại rõ ràng
            stat_badges = []
            if strict_groups:
                stat_badges.append(f"📍 Đúng {dist_str}: **{len(strict_groups)}** nhóm")
            if general_groups:
                stat_badges.append(f"🌐 Chung TP.HCM: **{len(general_groups)}** nhóm")
            if team_groups:
                stat_badges.append(f"⭐ Team: **{len(team_groups)}** nhóm")
            st.caption(" · ".join(stat_badges))

            # Slider tự động giới hạn tối đa CHÍNH XÁC theo số nhóm phù hợp!
            if total_suitable == 1:
                st.write("Số lượng nhóm đăng đợt này: **1 nhóm** (Chỉ có 1 nhóm phù hợp)")
                max_groups = 1
            else:
                max_groups = st.slider(
                    f"Số lượng nhóm muốn đăng đợt này (Tối đa {total_suitable} nhóm):",
                    min_value=1,
                    max_value=total_suitable,
                    value=total_suitable,
                    help=f"Giới hạn tối đa là {total_suitable} nhóm đúng theo quận bạn đã chọn (không vượt quá số nhóm hiện có)."
                )

            with st.expander(f"👁️ Xem trước danh sách {total_suitable} nhóm này"):
                for idx, (g_name, g_reason) in enumerate(suitable_groups, 1):
                    st.markdown(f"**{idx}.** {g_name}  \n<span style='color:#6B7280; font-size:12px;'>↳ {g_reason}</span>", unsafe_allow_html=True)
        else:
            st.warning("⚠️ **Không có nhóm nào phù hợp với bộ lọc quận hiện tại!**")
            st.caption("👉 Hãy chọn quận ở mục 2 bên trái, hoặc tích chọn 'Kèm nhóm chung TP.HCM'.")
            max_groups = 0

        col_d1, col_d2 = st.columns(2)
        with col_d1:
            delay_min = st.number_input("Nghỉ tối thiểu (giây):", min_value=30, max_value=300, value=60)
        with col_d2:
            delay_max = st.number_input("Nghỉ tối đa (giây):", min_value=40, max_value=600, value=90)

        st.subheader("4. Thời gian Đăng bài")
        run_mode = st.radio(
            "Thời điểm kích hoạt:",
            options=["now", "schedule"],
            format_func=lambda x: "⚡️ Đăng ngay bây giờ" if x == "now" else "⏰ Hẹn giờ tự động",
            index=0
        )

        run_time_str = "11:45"
        if run_mode == "schedule":
            col_t1, col_t2 = st.columns([2, 1])
            with col_t1:
                selected_time = st.time_input("Chọn giờ đăng:", value=datetime.time(11, 45))
                run_time_str = selected_time.strftime("%H:%M")
            with col_t2:
                st.caption(f"Sẽ chạy vào lúc: **{run_time_str}**")

        st.markdown("---")

        ready_to_run = (use_saved_template or bool(content.strip())) and (total_suitable > 0)
        is_campaign_active = GLOBAL_TRACKER.get("is_running", False)

        col_b1, col_b2 = st.columns([3, 1])
        with col_b1:
            if st.button("🚀 BẮT ĐẦU CHIẾN DỊCH", type="primary", disabled=(not ready_to_run or is_campaign_active), use_container_width=True):
                reset_tracker(total_target=max_groups)
                if run_mode == "now":
                    t = threading.Thread(
                        target=run_campaign_thread,
                        args=(
                            use_saved_template, selected_template_name,
                            template_name, content, saved_image_paths, spin_mode,
                            target_districts, allow_general, mandatory_always,
                            max_groups, delay_min, delay_max, headless_mode, st.session_state.log_queue
                        ),
                        daemon=True
                    )
                    t.start()
                    st.success("🎯 Đã kích hoạt! Xem tiến độ chạy bên dưới:")
                else:
                    t = threading.Thread(
                        target=schedule_wait_and_run,
                        args=(
                            run_time_str, use_saved_template, selected_template_name,
                            template_name, content, saved_image_paths, spin_mode,
                            target_districts, allow_general, mandatory_always,
                            max_groups, delay_min, delay_max, headless_mode, st.session_state.log_queue
                        ),
                        daemon=True
                    )
                    t.start()
                    st.success(f"⏰ Đã lên lịch hẹn lúc {run_time_str}! Đến giờ Bot sẽ tự động chạy ngầm và hiển thị tiến trình ở đây.")
        with col_b2:
            if st.button("🛑 DỪNG LẠI", type="secondary", use_container_width=True):
                stop_current_campaign()
                st.warning("Đã dừng chiến dịch thành công!")
                st.rerun()

    # --- KHUNG HIỂN THỊ TIẾN TRÌNH TRỰC TIẾP (AUTO-REFRESH 2 GIÂY/LẦN) ---
    @st.fragment(run_every="2s")
    def render_live_progress():
        is_running = GLOBAL_TRACKER.get("is_running", False)
        posted = GLOBAL_TRACKER.get("posted_count", 0)
        total = max(GLOBAL_TRACKER.get("total_target", 15), 1)
        status_text = GLOBAL_TRACKER.get("status_text", "")
        location = GLOBAL_TRACKER.get("location", "Sẵn sàng")
        current_step_id = GLOBAL_TRACKER.get("current_step_id", 0)
        action_detail = GLOBAL_TRACKER.get("action_detail", "")
        current_group = GLOBAL_TRACKER.get("current_group", "")
        countdown = GLOBAL_TRACKER.get("countdown", 0)
        need_fb_login = GLOBAL_TRACKER.get("need_fb_login", False)
        results = GLOBAL_TRACKER.get("results", [])

        if is_running or results:
            st.markdown("---")
            st.markdown("### 📊 TIẾN ĐỘ ĐĂNG BÀI CHI TIẾT TỪNG BƯỚC")

            # Cảnh báo nếu chưa đăng nhập Facebook
            if need_fb_login:
                st.error("⚠️ **FACEBOOK CHƯA ĐĂNG NHẬP:** Hãy nhìn sang **cột bên trái (Sidebar)** và bấm nút **'🔑 Mở Facebook đăng nhập'** một lần duy nhất!")

            # 1. Thẻ Vị trí & Thao tác hiện tại (Cực kỳ nổi bật)
            st.markdown(f"""
            <div style="background: linear-gradient(135deg, #1E293B, #0F172A); padding: 16px 20px; border-radius: 12px; border-left: 6px solid #38BDF8; margin-bottom: 16px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);">
                <div style="font-size: 13px; color: #94A3B8; text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;">📍 Vị trí thực hiện:</div>
                <div style="font-size: 20px; font-weight: 800; color: #F8FAFC; margin-bottom: 8px;">{location}</div>
                <div style="font-size: 13px; color: #94A3B8; text-transform: uppercase; font-weight: 700; letter-spacing: 0.5px;">⚡ Thao tác đang làm:</div>
                <div style="font-size: 16px; color: #38BDF8; font-weight: 600;">{action_detail}</div>
            </div>
            """, unsafe_allow_html=True)

            # 2. Quy trình 7 bước (Stepper)
            st.markdown("##### 🧭 Quy trình 7 bước của một nhóm:")
            cols = st.columns(len(PIPELINE_STEPS))
            for idx, s in enumerate(PIPELINE_STEPS):
                s_id = s["id"]
                s_name = s["name"]
                with cols[idx]:
                    if s_id < current_step_id:
                        st.markdown(f"<div style='text-align:center; padding:6px; background:#064E3B; border-radius:6px; color:#A7F3D0; font-size:11px; font-weight:600;'>✅ {s_name}</div>", unsafe_allow_html=True)
                    elif s_id == current_step_id:
                        st.markdown(f"<div style='text-align:center; padding:6px; background:#1E3A8A; border:2px solid #38BDF8; border-radius:6px; color:#FFFFFF; font-size:11px; font-weight:700;'>⚡ {s_name}</div>", unsafe_allow_html=True)
                    else:
                        st.markdown(f"<div style='text-align:center; padding:6px; background:#1F2937; border-radius:6px; color:#9CA3AF; font-size:11px;'>⚪ {s_name}</div>", unsafe_allow_html=True)

            st.write("")

            # 3. Thanh tiến độ tổng quan
            pct = min(max(posted / total, 0.0), 1.0)
            st.progress(pct, text=f"Tổng tiến độ: Đã đăng thành công {posted}/{total} nhóm ({int(pct * 100)}%)")

            # 4. Ba thẻ chỉ số thời gian thực
            c1, c2, c3 = st.columns([1, 2, 1])
            with c1:
                st.metric("🎯 Đã hoàn thành", f"{posted} / {total} nhóm")
            with c2:
                st.metric("📍 Nhóm đang xử lý", current_group if current_group else "Đang khởi tạo...")
            with c3:
                st.metric("⏱️ Nghỉ an toàn", f"{countdown}s" if countdown > 0 else "Đang thao tác")

            # 5. Danh sách các nhóm đã đăng thành công
            if results:
                st.markdown("##### 📋 Bảng danh sách bài đã đăng thành công & tính KPI:")
                st.dataframe(pd.DataFrame(results), use_container_width=True)

    render_live_progress()


with tab_groups:
    st.subheader("📋 Quét & Xem Trước Nhóm Theo Quận")
    st.write("Bấm nút bên dưới để đọc danh sách 47 nhóm từ Tyrahome.")

    if st.button("🔄 Quét danh sách nhóm trực tiếp từ Tyrahome"):
        with st.spinner("Đang kết nối Tyrahome quét các nhóm (chạy ngầm)..."):
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            bot = TyraFacebookBot()
            
            async def do_fetch():
                await bot.connect(headless=True)
                res = await bot.fetch_groups_from_tyra()
                await bot.disconnect()
                return res

            try:
                groups_res = loop.run_until_complete(do_fetch())
                st.session_state.cached_groups = groups_res
                st.success(f"Đã đọc thành công {len(groups_res)} nhóm từ Tyrahome!")
            except Exception as e:
                st.error(f"Lỗi khi quét nhóm: {e}")
            finally:
                loop.close()

    if st.session_state.cached_groups:
        table_data = []
        for g in st.session_state.cached_groups:
            name = g["name"]
            is_man = g.get("is_mandatory", False)
            suitable, reason = is_group_suitable(
                group_name=name,
                target_districts=target_districts,
                allow_general=allow_general,
                is_mandatory=is_man,
                mandatory_always=mandatory_always
            )
            table_data.append({
                "Tên nhóm": name,
                "Quận nhận diện": ", ".join(g.get("districts", [])),
                "Bắt buộc (Team)": "⭐ Có" if is_man else "Không",
                "Hành động": "✅ SẼ ĐĂNG" if suitable else "❌ BỎ QUA",
                "Lý do": reason
            })

        df = pd.DataFrame(table_data)
        total_groups = len(df)
        will_post = len(df[df["Hành động"] == "✅ SẼ ĐĂNG"])
        will_skip = total_groups - will_post
        
        st.markdown(f"**Tổng số:** {total_groups} nhóm | **Sẽ đăng:** :green[{will_post} nhóm] | **Bỏ qua (quận khác):** :red[{will_skip} nhóm]")
        st.dataframe(df, use_container_width=True, height=450)
    else:
        st.info("Chưa có dữ liệu nhóm. Hãy bấm nút '🔄 Quét danh sách nhóm' ở trên.")


with tab_logs:
    st.subheader("📊 Nhật ký Hoạt động (Thời gian thực)")
    log_container = st.empty()
    if st.session_state.logs:
        log_text = "\n".join(st.session_state.logs)
        log_container.text_area("Console Output:", value=log_text, height=450)
    else:
        st.info("Chưa có chiến dịch nào đang chạy. Bạn có thể bấm 'Bắt đầu chiến dịch' để theo dõi tiến độ chạy ngầm.")

    if st.button("🧹 Xóa nhật ký"):
        st.session_state.logs.clear()
        st.rerun()


with tab_guide:
    st.subheader("📖 Hướng dẫn sử dụng trên Safari:")
    st.markdown("""
    - **Chạy ngầm 100%:** Khi bấm Bắt đầu, Bot sẽ tự động làm mọi thao tác ngầm dưới máy Mac mà không mở bất kỳ cửa sổ trình duyệt nào lên màn hình của bạn.
    - **Theo dõi tiến độ:** Bạn chỉ cần chuyển sang tab **'📊 Nhật Ký Hoạt Động'** trên Safari để xem Bot đăng xong từng bài và cập nhật KPI.
    """)
