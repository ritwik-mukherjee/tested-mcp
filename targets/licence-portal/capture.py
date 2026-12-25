"""Goes through the fictional licence portal like a person would and records the traffic as a HAR.

Usage: python targets/licence-portal/capture.py OUT.har   (start portal.py first; resets its data)
"""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import Page, async_playwright

sys.path.insert(0, str(Path(__file__).parent))
import app  # noqa: E402


async def renew(page: Page, slot: str, service: str) -> None:
    app.reset()  # A licence can only be renewed once.
    await app.browser_sign_in(page)
    for number in range(1, 10):
        await page.get_by_text(f"PAGE {number} OF 9").wait_for()
        if number == 6:
            await page.locator("#declaration").check()
        if number == 8:
            await page.get_by_label(slot).check()
        if number == 9:
            await page.get_by_label(service).check()
            await page.get_by_role("button", name="SUBMIT APPLICATION").click()
        else:
            await page.get_by_role("button", name="SAVE AND PROCEED").click()
    await page.get_by_text("APPLICATION RECEIVED").wait_for()


async def main(out: Path) -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(record_har_path=out, record_har_content="embed")
        page = await context.new_page()
        page.set_default_timeout(5000)
        try:
            await renew(page, "Wednesday 2026-12-30 11:20", "Standard renewal")
            await renew(page, "Tuesday 2027-01-05 15:40", "Express package with premium folder")
        finally:
            await context.close()  # Writes the HAR.
            await browser.close()
    app.reset()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
