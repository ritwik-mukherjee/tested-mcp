"""Uses the local Ghost like a person would and records the traffic as a HAR.

Usage: python targets/ghost/capture.py OUT.har
Needs the seeded data (app.py seed). Signs in with the generated local credentials in .env. All data
entered is made up. Put the data back afterwards with `reset` in app.py.
"""
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from app import BASE, _env  # noqa: E402


def visit(page: Page, route: str) -> None:
    page.goto(f"{BASE}/ghost/#{route}")
    page.wait_for_load_state("networkidle")


def saves(page: Page, method: str, resource: str):
    """Waits for the app to save what the enclosed steps did."""
    return page.expect_response(lambda r: r.request.method == method
                                and f"/admin/{resource}/" in r.url and r.ok)


def sign_in(page: Page) -> None:
    env = _env()
    page.goto(f"{BASE}/ghost/#/signin")
    page.locator("input[name=identification]").fill(env["DEMO_EMAIL"])
    page.locator("input[name=password]").fill(env["DEMO_PASSWORD"])
    page.keyboard.press("Enter")
    page.wait_for_url("**/#/analytics")
    page.wait_for_load_state("networkidle")


def toolbar(page: Page, name: str) -> None:
    page.mouse.move(300, 300)  # The buttons hide while typing, until the mouse moves.
    page.mouse.move(700, 500)
    page.get_by_role("button", name=name, exact=True).first.click()


def write_post(page: Page, title: str, text: str) -> None:
    visit(page, "/editor/post")
    page.get_by_role("textbox", name="Post title").fill(title)
    with saves(page, "POST", "posts"):
        page.keyboard.press("Enter")
        page.keyboard.type(text)
    page.wait_for_load_state("networkidle")


def run(page: Page) -> None:
    sign_in(page)
    for kind in ("", "?type=draft", "?type=published", "?tag=food"):
        visit(page, f"/posts{kind}")

    visit(page, "/tags/new")
    page.get_by_role("textbox", name="Name").fill("Gardens")
    page.get_by_role("textbox", name="Description", exact=True).fill("Places with plants")
    with saves(page, "POST", "tags"):
        page.get_by_role("button", name="Save").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("textbox", name="Description", exact=True).fill("Parks and gardens")
    with saves(page, "PUT", "tags"):
        page.get_by_role("button", name="Save").click()
    visit(page, "/tags")

    write_post(page, "Rooftop Gardens", "Three worth the stairs.")
    toolbar(page, "Settings")
    panel = page.get_by_role("complementary", name="Post settings")
    with saves(page, "PUT", "posts"):
        panel.get_by_role("textbox", name="Excerpt").fill("Up high and quiet.")
        page.keyboard.press("Tab")
    page.wait_for_load_state("networkidle")
    with saves(page, "PUT", "posts"):
        panel.get_by_role("combobox", name="Tags").fill("Gardens")
        page.get_by_role("option", name="Gardens").first.click()
    page.wait_for_load_state("networkidle")
    with saves(page, "PUT", "posts"):
        panel.get_by_role("switch", name="Feature this post").click()
    toolbar(page, "Settings")
    toolbar(page, "Publish")
    page.get_by_role("button", name="Continue, final review").click()
    with saves(page, "PUT", "posts"):
        page.get_by_role("button", name="Publish post, right now").click()
    page.wait_for_load_state("networkidle")

    page.reload()  # Clears the "published" dialog.
    write_post(page, "Not Worth Keeping", "Never mind.")
    toolbar(page, "Settings")
    panel.get_by_role("button", name="Delete post").click()
    with saves(page, "DELETE", "posts"):
        page.get_by_role("alertdialog").get_by_role("button", name="Delete").click()
    visit(page, "/posts")
    visit(page, "/members")


def main() -> None:
    out = Path(sys.argv[1])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1400, "height": 1100},
                                      timezone_id="UTC", record_har_path=out,
                                      record_har_content="embed")
        page = context.new_page()
        page.set_default_timeout(8000)
        try:
            run(page)
        except Exception:
            page.screenshot(path=out.with_suffix(".failed.png"))
            raise
        finally:
            context.close()  # Writes the HAR.
            browser.close()


if __name__ == "__main__":
    main()
