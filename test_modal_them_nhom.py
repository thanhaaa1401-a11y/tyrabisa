import asyncio
from bot_engine import TyraFacebookBot

async def test_modal():
    bot = TyraFacebookBot()
    await bot.connect(headless=True)
    page = await bot.context.new_page()
    await page.goto("https://tyrahome.win/ops/accounts", wait_until="networkidle")
    await page.wait_for_timeout(2000)
    
    # Click "+ Thêm nhóm"
    btn = page.locator("button:has-text('Thêm nhóm')")
    await btn.click()
    await page.wait_for_timeout(1500)
    
    dialog = page.locator("div[role='dialog']")
    print("Dialog visible:", await dialog.is_visible())
    
    # Check textarea
    ta = dialog.locator("textarea")
    print("Found textarea:", await ta.count())
    
    # Check buttons
    buttons = await dialog.locator("button").all_inner_texts()
    print("Dialog buttons:", buttons)
    
    await page.screenshot(path="scratch_dialog_test.png")
    print("Saved scratch_dialog_test.png")
    
    await bot.disconnect()

if __name__ == "__main__":
    asyncio.run(test_modal())
