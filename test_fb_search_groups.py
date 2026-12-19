import asyncio, re
from bot_engine import TyraFacebookBot

async def search_fb_groups(keyword="phòng trọ quận 1"):
    bot = TyraFacebookBot()
    await bot.connect(headless=True)
    page = await bot.context.new_page()
    
    url = f"https://www.facebook.com/search/groups/?q={keyword.replace(' ', '+')}"
    print(f"🔍 Đang tìm kiếm nhóm Facebook theo từ khóa: {keyword}...")
    await page.goto(url, wait_until="domcontentloaded")
    await page.wait_for_timeout(4000)
    
    content = await page.content()
    
    # Extract links and member texts
    # In FB search results, each group has link /groups/<id_or_slug>
    links = await page.locator("a[href*='/groups/']").all()
    print(f"Tìm thấy {len(links)} thẻ link nhóm")
    
    results = []
    seen = set()
    for a in links:
        href = await a.get_attribute("href") or ""
        # Clean URL
        m = re.match(r"(https://www\.facebook\.com/groups/[^/?#]+)", href)
        if not m:
            continue
        g_url = m.group(1).replace("www.", "")
        if g_url in seen or "/feed" in g_url or "/search" in g_url:
            continue
        seen.add(g_url)
        
        # Get card text around this link
        try:
            parent = a.locator("xpath=./ancestor::div[3]")
            text = await parent.inner_text()
            m_mem = re.search(r"(\d+(?:[.,]\d+)?\s*[KkMm]?\s*(?:thành viên|members?))", text)
            mem_text = m_mem.group(1) if m_mem else "Chưa rõ"
            first_line = text.split("\n")[0].strip()
            results.append({
                "name": first_line,
                "url": g_url,
                "members": mem_text
            })
        except Exception:
            pass
            
    print(f"\n--- KẾT QUẢ TÌM KIẾM CHO '{keyword}' ---")
    for r in results[:10]:
        print(f"👉 {r['name']} | {r['members']} | {r['url']}")
        
    await bot.disconnect()

if __name__ == "__main__":
    asyncio.run(search_fb_groups())
