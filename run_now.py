"""
Script chạy trực tiếp (1-Click Run Now) từ Terminal
Tự động làm toàn bộ:
1. Kết nối vào Chrome
2. Chọn Mẫu bài viết (mẫu có sẵn hoặc mẫu mới)
3. Lọc nhóm theo Quận
4. Tự động đăng bài Facebook + Báo bài tính KPI Tyrahome
"""

import asyncio
import sys
from bot_engine import TyraFacebookBot
from district_helper import identify_districts, is_group_suitable


async def main():
    print("=" * 60)
    print("   🚀 TRỢ LÝ ĐĂNG BÀI BĐS - CHẾ ĐỘ CHẠY TRỰC TIẾP (CLI)    ")
    print("=" * 60)

    bot = TyraFacebookBot()
    print("🔌 Đang kết nối vào Google Chrome (cổng 9222)...")
    connected = await bot.connect()

    if not connected:
        print("\n❌ LỖI: Không thể kết nối vào Google Chrome cổng 9222!")
        print("👉 Cách khắc phục: Bấm Cmd + Q để tắt hẳn Chrome, rồi chạy: ./start_chrome.sh")
        return

    print("✅ Kết nối Google Chrome thành công!")

    # 1. Tìm hoặc mở tab Tyrahome
    tyra_page = await bot.get_or_open_tyra_page()
    await tyra_page.wait_for_timeout(2000)

    # 2. Lấy danh sách mẫu có sẵn trên Tyrahome
    print("\n📂 Đang kiểm tra các mẫu bài viết đã lưu trên Tyrahome...")
    templates = await bot.fetch_saved_templates_from_tyra()

    if templates:
        chosen_template = templates[0]["name"]
        print(f"👉 Tự động chọn mẫu bài viết: '{chosen_template}'")
        await bot.select_template_on_tyra(chosen_template)
    else:
        print("⚠️ Chưa tìm thấy mẫu nào trong modal, sử dụng mẫu đang hiển thị trên màn hình.")

    # 3. Cấu hình quận mục tiêu (CHDV)
    target_districts = ["Quận 1", "Quận 3", "Bình Thạnh", "Phú Nhuận"]
    max_groups = 15
    delay_min = 60
    delay_max = 90

    print(f"\n📍 Quận mục tiêu: {', '.join(target_districts)}")
    print(f"🎯 Mục tiêu: {max_groups} nhóm (giãn cách an toàn {delay_min}-{delay_max}s)")
    print("🚀 Bắt đầu chu trình duyệt nhóm & đăng bài tự động...\n")

    # 4. Chạy đăng bài
    await bot.post_to_facebook_groups(
        target_districts=target_districts,
        allow_general=True,
        mandatory_always=True,
        max_groups=max_groups,
        delay_min=delay_min,
        delay_max=delay_max
    )

    await bot.disconnect()
    print("\n🎉 HOÀN TẤT CHIẾN DỊCH! TẤT CẢ KPI ĐÃ ĐƯỢC CẬP NHẬT TRÊN TYRAHOME.")


if __name__ == "__main__":
    asyncio.run(main())
