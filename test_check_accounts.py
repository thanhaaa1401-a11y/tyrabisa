import asyncio
from bot_engine import TyraFacebookBot

async def test_accounts():
    bot = TyraFacebookBot()
    await bot.connect(headless=True)
    page = await bot.context.new_page()
    await page.goto("https://tyrahome.win/ops/accounts", wait_until="networkidle")
    await page.wait_for_timeout(3000)
    title = await page.title()
    print("Page title:", title)
    
    # Check for "Thêm nhóm" button
    btn = page.locator("button:has-text('Thêm nhóm')")
    count = await btn.count()
    print(f"Found 'Thêm nhóm' buttons: {count}")
    
    # Take screenshot
    await page.screenshot(path="scratch_accounts_live.png")
    print("Saved scratch_accounts_live.png")
    
    await bot.disconnect()

if __name__ == "__main__":
    asyncio.run(test_accounts())
