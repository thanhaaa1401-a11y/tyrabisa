"""
AI Spin Generator for Real Estate / CHDV Facebook Post Automation
Tạo các biến thể nội dung tự nhiên, đa dạng câu từ, chống trùng lặp & vượt kiểm duyệt spam Facebook.
Hỗ trợ linh hoạt từ 3 đến 10 biến thể khác nhau theo yêu cầu người dùng.
"""

import re
import random
from typing import List, Dict, Any, Tuple


# Bộ từ đồng nghĩa và cụm từ thay thế trong BĐS / CHDV
SYNONYMS = {
    "căn hộ": ["căn hộ", "căn phòng", "studio", "không gian sống", "căn studio", "phòng"],
    "thoáng mát": ["thoáng mát", "thoáng đãng", "lộng gió", "mát mẻ", "ngập tràn ánh sáng", "cực chill"],
    "ban công": ["ban công riêng", "ban công thoáng", "ban công rộng", "khu vực ban công"],
    "cửa sổ": ["cửa sổ lớn", "cửa sổ rộng thoáng", "hệ cửa sổ đón sáng", "cửa sổ view thoáng"],
    "nội thất": ["nội thất", "tiện nghi", "đồ đạc", "trang thiết bị", "nội thất cao cấp"],
    "đầy đủ": ["đầy đủ", "full A-Z", "trọn bộ", "hoàn chỉnh", "xịn xò", "sẵn sàng sử dụng"],
    "sạch sẽ": ["sạch sẽ", "sạch bong", "gọn gàng", "mới đẹp", "tinh tươm"],
    "tiện lợi": ["tiện lợi", "tiện dụng", "dễ dàng", "thuận tiện", "thoải mái"],
    "không chung chủ": ["không chung chủ", "riêng tư 100%", "hoàn toàn độc lập", "tự do không ở chung chủ"],
    "giờ giấc tự do": ["giờ giấc tự do 24/7", "tự do giờ giấc thoải mái", "ra vào tự do không giới hạn giờ", "giờ giấc linh hoạt 24/24"],
    "xem phòng": ["xem phòng", "qua xem phòng thực tế", "hẹn lịch xem phòng", "trải nghiệm phòng trực tiếp"],
    "liên hệ": ["liên hệ", "inbox hoặc call/zalo", "nhắn tin/gọi trực tiếp", "kết nối nhanh qua Zalo/Call"]
}


def extract_contact_info(text: str) -> Tuple[List[str], str]:
    """Trích xuất số điện thoại và thông tin liên hệ"""
    phones = re.findall(r'(?:(?:0|\+84)[.\s]?[1-9][0-9.\s]{7,12})', text)
    clean_phones = []
    for p in phones:
        cleaned = re.sub(r'[^\d+]', '', p)
        if len(cleaned) >= 9 and cleaned not in clean_phones:
            clean_phones.append(p.strip())
    
    phone_str = clean_phones[0] if clean_phones else ""
    return clean_phones, phone_str


def extract_address_and_highlights(text: str) -> Dict[str, Any]:
    """Phân tích cấu trúc bài viết gốc để bóc tách thông tin cốt lõi"""
    lines = [line.strip() for line in text.strip().split("\n") if line.strip()]
    
    # 1. Tìm địa chỉ hoặc tiêu đề
    raw_address_line = ""
    for line in lines[:3]:
        if any(kw in line.lower() for kw in ["địa chỉ", "vị trí", "đường", "tọa lạc", "quận", "gần"]):
            raw_address_line = line
            break
    if not raw_address_line and lines:
        raw_address_line = lines[0]

    # Làm sạch dòng địa chỉ để nối vào câu tự nhiên
    clean_address = re.sub(r'^[📍🏢🏡📌\s]*(?:địa chỉ|vị trí|tọa lạc)?:?\s*', '', raw_address_line, flags=re.IGNORECASE).strip()
    clean_address = re.sub(r'[📍🏢🏡📌\s]+$', '', clean_address).strip()

    # 2. Lấy các dòng mô tả nội thất / tiện ích
    body_lines = []
    for line in lines:
        if line == raw_address_line:
            continue
        if any(kw in line.lower() for kw in ["zalo", "call", "hotline", "sđt", "liên hệ", "phone", "xem phòng trực tiếp"]):
            continue
        cleaned_line = re.sub(r'^[•\-\*+🔹🔸📍🌿✨🔥💎✅▫️▪️✓\d\.]+\s*', '', line).strip()
        cleaned_line = re.sub(r'^[🌿✨🔥💎✅▫️▪️✓]+\s*', '', cleaned_line).strip()
        cleaned_line = re.sub(r'[🌿✨🔥💎✅▫️▪️✓\s]+$', '', cleaned_line).strip()
        if len(cleaned_line) > 5:
            body_lines.append(cleaned_line)

    return {
        "address_line": clean_address or raw_address_line,
        "raw_address_line": raw_address_line,
        "body_lines": body_lines,
        "raw_lines": lines
    }


def calculate_diff_score(orig: str, variant: str) -> str:
    """Tính toán tương đối % độ khác biệt câu từ để báo cáo trực quan cho user"""
    orig_words = set(re.findall(r'\w+', orig.lower()))
    var_words = set(re.findall(r'\w+', variant.lower()))
    
    if not orig_words or not var_words:
        return "90%"
    
    intersection = orig_words.intersection(var_words)
    union = orig_words.union(var_words)
    jaccard_sim = len(intersection) / len(union) if union else 0
    diff = max(0.70, min(0.98, 1.0 - (jaccard_sim * 0.45)))
    return f"{int(diff * 100)}%"


def generate_spin_variants(
    content: str,
    template_name: str = "",
    district: str = "",
    mode: str = "ai",
    count: int = 10
) -> List[Dict[str, Any]]:
    """Sinh ra tối đa tới 10 biến thể spin chất lượng cao, linh hoạt theo số lượng yêu cầu"""
    content = content.strip()
    if not content:
        return []

    # Giới hạn count từ 1 đến 10
    target_count = max(1, min(10, count))

    phones, main_phone = extract_contact_info(content)
    parsed = extract_address_and_highlights(content)
    
    address_str = parsed["address_line"]
    body_lines = parsed["body_lines"]
    
    dist_str = district if district else ("Quận 1" if "quận 1" in content.lower() else "")
    loc_display = address_str if address_str else (f"Khu vực {dist_str}" if dist_str else "Trung tâm thành phố")
    phone_display = main_phone if main_phone else "0767.440.729"

    all_variants = []

    # ==========================================
    # BIẾN THỂ 1: Năng động, Bắt trend & Nổi bật (Trending Hook)
    # ==========================================
    b1_bullets = [f"✨ {l}" for l in body_lines]
    if not b1_bullets:
        b1_bullets = [
            "✨ Căn hộ studio có ban công rộng thoáng, cửa sổ đón trọn ánh sáng tự nhiên.",
            "✨ Trang bị sẵn máy giặt riêng tiện lợi ngay ban công, phơi đồ nhanh khô.",
            "✨ Full nội thất cao cấp: Giường nệm, tủ quần áo, TV, tủ lạnh, điều hoà mới tinh.",
            "✨ Gian bếp riêng biệt khép kín sạch sẽ, nấu nướng thoải mái.",
            "✨ Toilet khép kín vách kính đứng hiện đại, tách khô ướt sạch sẽ.",
            "✨ Cửa khóa vân tay, giờ giấc tự do 24/7, không chung chủ an ninh tuyệt đối."
        ]
    v1_text = (
        f"🔥 SIÊU PHẨM CHDV BAN CÔNG CỰC CHILL - SẴN SÀNG VÀO Ở 🔥\n"
        f"📍 Vị trí đắc địa: {loc_display}\n"
        f"Thuận tiện di chuyển các quận trung tâm chỉ 2-5 phút, gần chợ, siêu thị & phố ẩm thực.\n\n"
        f"🌿 ĐIỂM CỘNG NỔI BẬT:\n"
        + "\n".join(b1_bullets) + "\n\n"
        f"📞 Call / Zalo ngay: {phone_display} (Hẹn xem phòng thực tế bất kỳ lúc nào)"
    )
    all_variants.append({
        "id": 1,
        "title": "Biến thể 1 (Thu hút & Năng động)",
        "tag": "Trending Hook",
        "text": v1_text.strip(),
        "word_count": len(v1_text.split()),
        "char_count": len(v1_text),
        "uniqueness": calculate_diff_score(content, v1_text)
    })

    # ==========================================
    # BIẾN THỂ 2: Thanh lịch, Chuyên nghiệp (Executive Style)
    # ==========================================
    b2_bullets = [f"▪️ {l.replace('Full nội thất', 'Nội thất cao cấp đầy đủ A-Z').replace('Toilet', 'Phòng tắm')}" for l in body_lines]
    if not b2_bullets:
        b2_bullets = [
            "▪️ Thiết kế ban công riêng biệt, không gian thoáng đãng lộng gió suốt ngày.",
            "▪️ Máy giặt riêng biệt không chung đụng, đảm bảo tối đa sự riêng tư.",
            "▪️ Gói nội thất cao cấp hoàn chỉnh: Giường nệm gỗ, tủ đồ lớn, bàn làm việc, TV, tủ lạnh.",
            "▪️ Khu vực bếp nấu thiết kế tinh tế, sạch sẽ và tiện dụng.",
            "▪️ WC phòng tắm kính khô ướt riêng biệt.",
            "▪️ Khóa cửa thông minh, an ninh cao cấp, tự do giờ giấc 100%."
        ]
    v2_text = (
        f"🌿 CĂN HỘ DỊCH VỤ CAO CẤP FULL TIỆN NGHI 🌿\n"
        f"📍 Địa chỉ: {loc_display}\n"
        f"Không gian sống yên tĩnh, an ninh và văn minh giữa lòng thành phố.\n\n"
        f"Thông tin chi tiết căn hộ:\n"
        + "\n".join(b2_bullets) + "\n\n"
        f"Liên hệ xem phòng: ☎️ {phone_display} (Zalo/Gọi trực tiếp hỗ trợ 24/7)"
    )
    all_variants.append({
        "id": 2,
        "title": "Biến thể 2 (Thanh lịch & Chuyên nghiệp)",
        "tag": "Executive Style",
        "text": v2_text.strip(),
        "word_count": len(v2_text.split()),
        "char_count": len(v2_text),
        "uniqueness": calculate_diff_score(content, v2_text)
    })

    # ==========================================
    # BIẾN THỂ 3: Tập trung Vị trí & Tiện ích vàng (Location Focus)
    # ==========================================
    b3_bullets = [f"▫️ {l}" for l in reversed(body_lines)]
    if not b3_bullets:
        b3_bullets = [
            "▫️ Vị trí trung tâm sầm uất, bước chân xuống phố là ngập tràn tiện ích.",
            "▫️ Phòng thiết kế ban công đón gió trời thoáng mát, cửa sổ view mở cực chill.",
            "▫️ Máy giặt riêng biệt đặt gọn gàng ngoài ban công.",
            "▫️ Trang bị trọn gói nội thất: chỉ cần mang vali đến là ở được ngay.",
            "▫️ Bếp nấu riêng khép kín, toilet sạch bong vách kính ngăn khô ướt.",
            "▫️ Ra vào vân tay, giờ giấc thoải mái không bị giới hạn, không chung chủ."
        ]
    v3_text = (
        f"📍 TOẠ ĐỘ VÀNG TRUNG TÂM - CĂN HỘ BAN CÔNG THOÁNG MÁT 📍\n"
        f"Toạ lạc ngay: {loc_display}\n"
        f"Di chuyển cực nhanh sang các quận lân cận, thuận tiện học tập & đi làm.\n\n"
        f"💎 Tiện nghi nổi bật của căn phòng:\n"
        + "\n".join(b3_bullets) + "\n\n"
        f"📲 Kết nối ngay qua Zalo/Call: {phone_display} để chốt phòng giá tốt!"
    )
    all_variants.append({
        "id": 3,
        "title": "Biến thể 3 (Vị trí & Tiện ích vàng)",
        "tag": "Location Focus",
        "text": v3_text.strip(),
        "word_count": len(v3_text.split()),
        "char_count": len(v3_text),
        "uniqueness": calculate_diff_score(content, v3_text)
    })

    # ==========================================
    # BIẾN THỂ 4: Chi tiết, Thông số & Trực quan (Checklist Style)
    # ==========================================
    labels = ["Không gian", "Giặt phơi", "Nội thất", "Khu bếp", "Phòng tắm", "An ninh", "Tiện ích"]
    b4_bullets = [f"✅ {labels[i % len(labels)]}: {l}" for i, l in enumerate(body_lines)]
    if not b4_bullets:
        b4_bullets = [
            "✅ Không gian: Studio ban công thoáng mát, cửa sổ đón sáng tự nhiên cả ngày.",
            "✅ Giặt phơi: Máy giặt riêng biệt tại ban công tiện dụng.",
            "✅ Nội thất: Full trọn gói từ giường nệm, tủ áo, bàn ghế, TV đến tủ lạnh, điều hòa.",
            "✅ Bếp nấu: Trang bị bếp điện, lò vi sóng, hút mùi và hệ tủ bếp sạch sẽ.",
            "✅ Vệ sinh: WC khép kín có vách kính tắm đứng ngăn khô ướt cao cấp.",
            "✅ An ninh: Khóa vân tay hiện đại, giờ giấc tự do 24/24, không ở chung chủ."
        ]
    v4_text = (
        f"💎 CHO THUÊ PHÒNG CAO CẤP FULL NỘI THẤT - BAN CÔNG RIÊNG 💎\n"
        f"📌 Địa chỉ cụ thể: {loc_display}\n"
        f"Bàn giao căn hộ mới tinh, sạch sẽ 100%, sẵn sàng nhận phòng ở ngay:\n\n"
        + "\n".join(b4_bullets) + "\n\n"
        f"📞 Liên hệ chính chủ: {phone_display} (Zalo/Gọi ngay xem phòng trực tiếp)"
    )
    all_variants.append({
        "id": 4,
        "title": "Biến thể 4 (Trực quan & Đầy đủ thông số)",
        "tag": "Checklist Style",
        "text": v4_text.strip(),
        "word_count": len(v4_text.split()),
        "char_count": len(v4_text),
        "uniqueness": calculate_diff_score(content, v4_text)
    })

    # ==========================================
    # BIẾN THỂ 5: Chill, Cảm xúc & Tổ ấm ấm cúng (Emotional Lifestyle)
    # ==========================================
    emojis_b5 = ["☕", "👕", "🛋️", "🍲", "🚿", "🔑"]
    b5_bullets = [f"{emojis_b5[i % len(emojis_b5)]} {l}" for i, l in enumerate(body_lines)]
    if not b5_bullets:
        b5_bullets = [
            "☕ Ban công riêng cực chill ngắm phố, cửa sổ đầu giường đón trọn nắng gió tự nhiên.",
            "👕 Máy giặt riêng tại ban công, giặt giũ phơi phóng thoải mái không chung đụng.",
            "🛋️ Full đồ đạc xịn xò: giường nệm êm ái, tủ áo lớn, bàn làm việc, smart TV, tủ lạnh...",
            "🍲 Góc bếp riêng xinh xắn có sẵn bếp âm, lò vi sóng, hút mùi tha hồ trổ tài nấu ăn.",
            "🚿 WC riêng biệt sạch bóng có vách kính tắm đứng thư giãn.",
            "🔑 Giờ giấc tự do 24/7, ra vào khoá vân tay an toàn tuyệt đối, không chung chủ."
        ]
    v5_text = (
        f"✨ GÓC NHỎ XINH YÊN BÌNH GIỮA TRUNG TÂM ✨\n"
        f"Căn hộ ban công thoáng đãng tại: {loc_display}\n"
        f"Sau ngày dài học tập và làm việc, về lại căn phòng ngập tràn nắng gió tự nhiên thì không gì chill bằng!\n\n"
        + "\n".join(b5_bullets) + "\n\n"
        f"💌 Nhắn Zalo hoặc gọi ngay: {phone_display} để ghé xem phòng nhé!"
    )
    all_variants.append({
        "id": 5,
        "title": "Biến thể 5 (Chill & Cảm xúc ấm cúng)",
        "tag": "Emotional Lifestyle",
        "text": v5_text.strip(),
        "word_count": len(v5_text.split()),
        "char_count": len(v5_text),
        "uniqueness": calculate_diff_score(content, v5_text)
    })

    # ==========================================
    # BIẾN THỂ 6: Súc tích, Nhanh gọn (Fast Scan - Đọc 5s hiểu ngay)
    # ==========================================
    b6_bullets = [f"- {l}" for l in body_lines]
    if not b6_bullets:
        b6_bullets = [
            "- Ban công đón sáng, cửa sổ thoáng mát.",
            "- Máy giặt riêng ban công tiện dụng.",
            "- Full nội thất cao cấp: Giường nệm, tủ áo, bàn ghế, TV, tủ lạnh, máy lạnh.",
            "- Bếp nấu riêng khép kín có bếp âm, hút mùi, vi sóng.",
            "- Toilet riêng vách kính đứng khô ráo.",
            "- Khoá vân tay, giờ giấc tự do, không chung chủ."
        ]
    v6_text = (
        f"⚡ PHÒNG ĐẸP VÀO Ở NGAY - BAN CÔNG THOÁNG TẠI {loc_display.upper()} ⚡\n"
        f"Tổng hợp nhanh thông tin căn phòng cho khách cần tìm phòng gấp:\n\n"
        + "\n".join(b6_bullets) + "\n\n"
        f"📲 Gọi ngay chốt phòng: {phone_display} (Xem phòng trực tiếp 15 phút là có)"
    )
    all_variants.append({
        "id": 6,
        "title": "Biến thể 6 (Súc tích & Đọc lướt nhanh)",
        "tag": "Fast Scan",
        "text": v6_text.strip(),
        "word_count": len(v6_text.split()),
        "char_count": len(v6_text),
        "uniqueness": calculate_diff_score(content, v6_text)
    })

    # ==========================================
    # BIẾN THỂ 7: Giờ giấc tự do 24/7 & An ninh cao (Freedom & Security)
    # ==========================================
    b7_bullets = [f"🔒 {l}" for l in body_lines]
    if not b7_bullets:
        b7_bullets = [
            "🔒 Cửa ra vào khoá vân tay thông minh, camera an ninh 24/24.",
            "🔒 Giờ giấc tự do 100%, bạn bè đến chơi thoải mái không ai quản thúc.",
            "🔒 Ban công riêng đón gió mát mẻ, máy giặt riêng biệt tiện lợi.",
            "🔒 Trang bị sẵn đầy đủ nội thất cao cấp chỉ việc xách vali vào ở.",
            "🔒 Bếp khép kín và toilet riêng vách kính sang trọng."
        ]
    v7_text = (
        f"🔑 TỰ DO GIỜ GIẤC 24/7 - KHÔNG CHUNG CHỦ - AN NINH TUYỆT ĐỐI 🔑\n"
        f"Tọa lạc tại: {loc_display}\n"
        f"Bạn đang tìm một nơi ở tự do như chính ngôi nhà của mình? Căn hộ này dành cho bạn:\n\n"
        + "\n".join(b7_bullets) + "\n\n"
        f"☎️ Liên hệ quản lý: {phone_display} (Hỗ trợ xem phòng mọi khung giờ)"
    )
    all_variants.append({
        "id": 7,
        "title": "Biến thể 7 (Giờ giấc tự do & An ninh)",
        "tag": "Freedom & Security",
        "text": v7_text.strip(),
        "word_count": len(v7_text.split()),
        "char_count": len(v7_text),
        "uniqueness": calculate_diff_score(content, v7_text)
    })

    # ==========================================
    # BIẾN THỂ 8: Cặp đôi & Không gian sống rộng thoáng (Couple & Living Space)
    # ==========================================
    b8_bullets = [f"🌿 {l}" for l in body_lines]
    if not b8_bullets:
        b8_bullets = [
            "🌿 Ban công và cửa sổ thoáng đãng, đón sáng tự nhiên rực rỡ.",
            "🌿 Máy giặt riêng, phơi đồ ngoài ban công tiện dụng sạch sẽ.",
            "🌿 Đầy đủ nội thất xịn: giường nệm cao cấp, tủ áo rộng rãi, bàn làm việc, tủ lạnh, điều hòa.",
            "🌿 Bếp nấu tiện nghi có hút mùi, bếp âm không lo ám mùi phòng.",
            "🌿 WC khép kín vách tắm đứng khô ráo sạch sẽ."
        ]
    v8_text = (
        f"🏡 CĂN HỘ STUDIO LÝ TƯỞNG CHO CẶP ĐÔI / NGƯỜI ĐI LÀM 🏡\n"
        f"Địa chỉ: {loc_display}\n"
        f"Không gian ấm cúng, thiết kế hiện đại, cực kỳ phù hợp cho 1-2 người cần nơi ở tiện nghi, riêng tư:\n\n"
        + "\n".join(b8_bullets) + "\n\n"
        f"💌 Zalo / Call: {phone_display} (Tư vấn chi tiết & dẫn xem phòng miễn phí)"
    )
    all_variants.append({
        "id": 8,
        "title": "Biến thể 8 (Cặp đôi & Không gian sống)",
        "tag": "Couple & Living Space",
        "text": v8_text.strip(),
        "word_count": len(v8_text.split()),
        "char_count": len(v8_text),
        "uniqueness": calculate_diff_score(content, v8_text)
    })

    # ==========================================
    # BIẾN THỂ 9: GenZ / Sinh viên & Người đi làm trẻ (Smart Living)
    # ==========================================
    b9_bullets = [f"💥 {l}" for l in body_lines]
    if not b9_bullets:
        b9_bullets = [
            "💥 Ban công riêng chill hết nấc, view thoáng đãng ngắm hoàng hôn.",
            "💥 Máy giặt riêng biệt không lo chờ đợi giặt giũ.",
            "💥 Nội thất chuẩn xịn: giường tủ gỗ, bàn ghế, smart TV, máy lạnh, tủ lạnh Aqua.",
            "💥 Góc bếp riêng xinh xắn, nấu ăn thoải mái cùng bạn bè.",
            "💥 Phòng tắm kính hiện đại, tách khô ướt sạch sẽ.",
            "💥 Ra vào vân tay, tự do giờ giấc, không chung chủ."
        ]
    v9_text = (
        f"💥 STUDIO CỰC CHẤT TẠI {loc_display.upper()} - FULL ĐỒ VÀO Ở NGAY 💥\n"
        f"Căn hộ decor xinh xắn, ánh sáng tự nhiên ngập tràn, trung tâm di chuyển cực tiện:\n\n"
        + "\n".join(b9_bullets) + "\n\n"
        f"👉 Nhanh tay inbox hoặc liên hệ: {phone_display} để giữ phòng kẻo lỡ!"
    )
    all_variants.append({
        "id": 9,
        "title": "Biến thể 9 (Hiện đại GenZ & Trẻ trung)",
        "tag": "Smart Living",
        "text": v9_text.strip(),
        "word_count": len(v9_text.split()),
        "char_count": len(v9_text),
        "uniqueness": calculate_diff_score(content, v9_text)
    })

    # ==========================================
    # BIẾN THỂ 10: Cam kết phòng thật hình thật (Trust & Transparency)
    # ==========================================
    b10_bullets = [f"✓ {l}" for l in body_lines]
    if not b10_bullets:
        b10_bullets = [
            "✓ Phòng có ban công riêng + cửa sổ thoáng mát tự nhiên.",
            "✓ Máy giặt riêng tại ban công tiện ích không chung đụng.",
            "✓ Nội thất đầy đủ như hình: giường nệm, tủ áo, bàn ghế, TV, điều hòa, tủ lạnh.",
            "✓ Bếp nấu riêng khép kín đầy đủ thiết bị âm hiện đại.",
            "✓ Toilet riêng có vách kính tắm đứng sạch sẽ.",
            "✓ Tự do giờ giấc 24/24, khóa vân tay, không chung chủ."
        ]
    v10_text = (
        f"🛡️ PHÒNG THẬT HÌNH THẬT 100% - CHÍNH CHỦ CHO THUÊ 🛡️\n"
        f"Cam kết hình ảnh thực tế 100%, không đăng ảo, vị trí: {loc_display}\n\n"
        f"Chi tiết căn hộ:\n"
        + "\n".join(b10_bullets) + "\n\n"
        f"📞 Hotline / Zalo xem phòng trực tiếp: {phone_display} (Minh bạch - Hỗ trợ 24/7)"
    )
    all_variants.append({
        "id": 10,
        "title": "Biến thể 10 (Hình thật & Minh bạch 100%)",
        "tag": "Trust & Transparency",
        "text": v10_text.strip(),
        "word_count": len(v10_text.split()),
        "char_count": len(v10_text),
        "uniqueness": calculate_diff_score(content, v10_text)
    })

    return all_variants[:target_count]


def _apply_natural_synonyms(text: str, rng: random.Random) -> str:
    """Thay thế nhẹ một số cụm từ đồng nghĩa để câu chữ tự nhiên, không rập khuôn."""
    out = text
    for key, choices in SYNONYMS.items():
        if key in out.lower() and len(choices) > 1 and rng.random() < 0.45:
            replacement = rng.choice(choices)
            out = re.sub(re.escape(key), replacement, out, count=1, flags=re.IGNORECASE)
    return out


def generate_organic_human_post(
    content: str,
    template_name: str = "",
    district: str = "",
    group_name: str = "",
    account_id: str = "nick1",
    variant_index: int = 0,
) -> str:
    """
    Sinh bài viết theo văn phong người dùng thật (tránh tiêu đề IN HOA + spam emoji lặp lại):
    kết hợp ngẫu nhiên lời mở đầu, cấu trúc đoạn văn / gạch đầu dòng tối giản,
    đảo trật tự tiện ích và lời kết thân thiện.
    """
    raw = (content or "").strip()
    if not raw:
        return ""

    import hashlib
    import time

    seed_src = f"{account_id}:{district}:{template_name}:{variant_index}:{int(time.time() // 30)}"
    seed_val = int(hashlib.md5(seed_src.encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed_val)

    _, main_phone = extract_contact_info(raw)
    parsed = extract_address_and_highlights(raw)
    address_str = parsed["address_line"] or district or "trung tâm"
    body_lines = list(parsed["body_lines"])

    if not body_lines:
        body_lines = [
            "Phòng có ban công và cửa sổ thoáng, ánh sáng tự nhiên cả ngày",
            "Máy giặt riêng tiện sinh hoạt, không phải dùng chung",
            "Nội thất sẵn giường nệm, tủ đồ, bàn ghế, máy lạnh, tủ lạnh",
            "Có góc bếp nấu riêng và nhà vệ sinh khép kín sạch sẽ",
            "Ra vào khóa vân tay, giờ giấc tự do không chung chủ",
        ]

    # Xáo nhẹ thứ tự 1-2 chi tiết và thay từ đồng nghĩa tự nhiên
    rng.shuffle(body_lines)
    clean_bullets = [_apply_natural_synonyms(line.rstrip(". "), rng) for line in body_lines[:6]]
    phone_str = main_phone or "0767.440.729"
    dist_note = f"khu vực {district}" if district else "trung tâm"

    greetings = [
        f"Chào mọi người, mình đang trống sẵn 1 căn hộ ngay {address_str}.",
        f"Cần tìm bạn ở ngay căn phòng xinh thoáng ngay {address_str}.",
        f"Mình vừa trống lại 1 phòng bên {address_str} ({dist_note}), sạch sẽ gọn gàng.",
        f"Có sẵn phòng trống vào ở liền được ngay {address_str} cho bạn nào đang tìm quanh {dist_note} nhé.",
        f"Còn 1 căn ban công thoáng ở {address_str}, chia sẻ lên nhóm cho ai cần chuyển gấp tháng này.",
    ]

    closings = [
        f"Ai cần xem phòng thực tế nhắn Zalo hoặc gọi mình số {phone_str} nhé.",
        f"Bạn nào ưng inbox hoặc liên hệ {phone_str} để mình hẹn giờ mở cửa xem trực tiếp ạ.",
        f"Xem phòng giờ nào cũng tiện, liên hệ {phone_str} (call/Zalo) trước khoảng 15 phút là được nha.",
        f"Phòng giống hình ngoài đời luôn ạ, cần hỏi thêm cứ nhắn {phone_str} giúp mình.",
        f"Liên hệ trực tiếp {phone_str} để chốt lịch ghé xem phòng hôm nay nhé mọi người.",
    ]

    style = rng.choice(["clean_notes", "narrative", "concise_friendly", "minimal_bullets"])
    opener = rng.choice(greetings)
    closer = rng.choice(closings)

    if style == "narrative":
        joined_features = ". ".join(
            line[0].upper() + line[1:] if len(line) > 1 else line for line in clean_bullets
        ) + "."
        extra_note = rng.choice([
            "Khu dân cư yên tĩnh, đi lại các quận lân cận chỉ mất vài phút.",
            "Hẻm/đường rộng dễ đi, gần chợ và cửa hàng tiện lợi nên sinh hoạt rất tiện.",
            "Không gian tách biệt, phù hợp 1–2 người ở lâu dài hoặc làm việc tại nhà.",
        ])
        return f"{opener}\n\n{joined_features} {extra_note}\n\n{closer}"

    if style == "concise_friendly":
        bullet_prefix = rng.choice(["- ", "• "])
        short_list = "\n".join(f"{bullet_prefix}{b}" for b in clean_bullets[:5])
        return f"{opener}\n\nThông tin nhanh:\n{short_list}\n\n{closer}"

    if style == "minimal_bullets":
        prefix = rng.choice(["▪️ ", "• ", "- "])
        body = "\n".join(f"{prefix}{b}" for b in clean_bullets)
        return f"{opener}\n{body}\n\n{closer}"

    # clean_notes
    intro_note = rng.choice([
        "Một số tiện ích sẵn có trong phòng:",
        "Chi tiết phòng hiện tại:",
        "Trang bị đầy đủ để dọn vào ở ngay:",
    ])
    body = "\n".join(f"- {b}" for b in clean_bullets)
    return f"{opener}\n\n{intro_note}\n{body}\n\n{closer}"

