import asyncio
import json
import os
import re
import time
from bot_engine import TyraFacebookBot

def parse_member_count(text):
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

async def fetch_group_member(context, group, sem):
    url = group.get("url", "")
    if not url or "facebook.com" not in url:
        return group
    
    async with sem:
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(2500)
            
            content = await page.content()
            m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", content, re.IGNORECASE)
            raw_text = m.group(1) if m else ""
            
            cnt, formatted = parse_member_count(raw_text)
            group["members_count"] = cnt
            group["members_text"] = formatted
            print(f"[{group.get('index')}] {group.get('name')[:35]} -> {formatted} ({cnt})")
        except Exception as e:
            print(f"[{group.get('index')}] Error on {url}: {e}")
            group["members_count"] = group.get("members_count", 0)
            group["members_text"] = group.get("members_text", "Chưa rõ")
        finally:
            await page.close()
    return group

async def main():
    print("🚀 Bắt đầu quét số lượng thành viên cho tất cả 45 nhóm...")
    with open("groups_detail.json", "r", encoding="utf-8") as f:
        groups = json.load(f)
    
    from district_helper import identify_districts
    for g in groups:
        g["districts"] = identify_districts(g.get("name", ""))
        g["is_mandatory"] = False

    bot = TyraFacebookBot()
    await bot.connect(headless=True)
    
    sem = asyncio.Semaphore(4) # 4 concurrent browser tabs
    t0 = time.time()
    tasks = [fetch_group_member(bot.context, g, sem) for g in groups]
    updated_groups = await asyncio.gather(*tasks)
    
    # Sort groups by members_count descending
    updated_groups.sort(key=lambda x: x.get("members_count", 0), reverse=True)
    
    # Re-assign rank
    for rank, g in enumerate(updated_groups):
        g["rank"] = rank + 1
        
    print(f"\n✅ Hoàn thành quét {len(updated_groups)} nhóm trong {time.time() - t0:.2f}s!")
    print("\n--- TOP 10 NHÓM ĐÔNG THÀNH VIÊN NHẤT ---")
    for i in range(min(10, len(updated_groups))):
        g = updated_groups[i]
        print(f"#{i+1}: {g.get('name')} | {g.get('members_text')} ({g.get('members_count')} TV) | {g.get('districts')}")

    with open("groups_config.json", "w", encoding="utf-8") as f:
        json.dump(updated_groups, f, ensure_ascii=False, indent=2)
    print("💾 Đã lưu vào groups_config.json thành công!")

    await bot.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
