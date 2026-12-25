"""Takes the portal screenshots the video uses. Start portal.py first."""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "targets" / "licence-portal"))
import app  # noqa: E402


async def main() -> None:
    app.reset()
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=2)

        async def shot(name: str) -> None:
            await page.screenshot(path=ROOT / "launch" / "shots" / f"{name}.jpg", type="jpeg", quality=92)

        await app.browser_sign_in(page)
        for n in range(1, 10):
            await page.get_by_text(f"PAGE {n} OF 9").wait_for()
            if n == 6:
                await page.locator("#declaration").check()
            if n == 8:
                await page.get_by_label("Saturday 2027-01-09 10:40").check()
            await shot(f"p{n}")
            if n == 8:
                await page.evaluate("document.querySelector('#modal') && expired()")
                await shot("expired")
                await page.evaluate("document.querySelector('#modal').hidden = true")
            if n < 9:
                await page.locator("#next").click()
        await browser.close()
    app.reset()


asyncio.run(main())
