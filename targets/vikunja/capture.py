"""Uses the local Vikunja like a person would and records the traffic as a HAR.

Usage: python targets/vikunja/capture.py OUT.har
Needs the seeded data (app.py seed). Signs in with the generated local credentials in .env. All data
entered is made up. Put the data back afterwards with `reset` in app.py.
"""
import re
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from app import BASE, _env  # noqa: E402


# Vikunja passes fetch() a Request object, and Chromium leaves the body of those out of a HAR. Sending
# the same body as text puts it back.
RECORD_BODIES = """
const send = window.fetch;
window.fetch = async (input, init) => {
  if (!(input instanceof Request) || init || !input.body) return send(input, init);
  const { method, headers, credentials, signal } = input;
  return send(input.url, { method, headers, credentials, signal, body: await input.text() });
};
"""


def visit(page: Page, path: str) -> None:
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")


def saves(page: Page, *methods: str):
    """Waits for the app to save what the enclosed steps did."""
    return page.expect_response(lambda r: r.request.method in methods and "/api/v2/" in r.url
                                and "/token/" not in r.url and r.ok)


def sign_in(page: Page) -> None:
    env = _env()
    page.goto(BASE + "/login")
    page.locator("#username").fill(env["DEMO_USERNAME"])
    page.locator("#password").fill(env["DEMO_PASSWORD"])
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: "/login" not in url)
    page.wait_for_load_state("networkidle")


def open_project(page: Page, name: str) -> None:
    visit(page, "/projects")
    page.get_by_role("main").get_by_role("link", name=name).first.click()
    page.get_by_placeholder("Add a task").wait_for()
    page.wait_for_load_state("networkidle")


def add_task(page: Page, title: str) -> None:
    page.get_by_placeholder("Add a task").fill(title)
    with saves(page, "POST"):
        page.get_by_role("button", name="Add", exact=True).click()
    page.get_by_role("link", name=title.split(" !")[0], exact=True).wait_for()
    page.wait_for_load_state("networkidle")


def open_task(page: Page, title: str) -> None:
    page.get_by_role("link", name=title, exact=True).click()
    page.get_by_role("heading", name="Description").wait_for()
    page.wait_for_load_state("networkidle")


def run(page: Page) -> None:
    sign_in(page)

    visit(page, "/projects/new")
    page.get_by_role("textbox", name="Title").fill("Garden Party")
    with saves(page, "POST", "PUT"):
        page.get_by_role("button", name="Create").click()
    open_project(page, "Garden Party")
    for title in ("Send invitations !3", "Buy lanterns", "Borrow tables"):
        add_task(page, title)

    open_task(page, "Buy lanterns")
    with saves(page, "POST", "PUT", "PATCH"):
        page.get_by_role("combobox", name="Priority").select_option(label="High")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1000)  # Saving redraws the page, which would close the date picker.
    page.get_by_role("button", name="Due date").first.click()
    with saves(page, "POST", "PUT", "PATCH"):
        page.get_by_role("button", name=re.compile(r"^Next Week\b")).click()
        page.get_by_role("button", name="Confirm").click()
    page.get_by_role("textbox", name="Enter a description").click()
    page.keyboard.type("Twelve paper ones, warm white.")
    with saves(page, "POST", "PUT", "PATCH"):
        page.keyboard.press("ControlOrMeta+Enter")
    page.get_by_role("textbox", name="Add your comment").click()
    page.keyboard.type("The market has some on Friday.")
    with saves(page, "POST", "PUT"):
        page.get_by_role("button", name="Comment").click()
    page.get_by_role("heading", name="Title", exact=True).click()
    page.keyboard.press("End")
    page.keyboard.type(" and candles")
    with saves(page, "POST", "PUT", "PATCH"):
        page.keyboard.press("Enter")
    page.wait_for_load_state("networkidle")
    page.get_by_role("combobox", name="Type to add a label").click()
    page.keyboard.type("shopping")
    with saves(page, "POST", "PUT"):
        page.get_by_role("option", name="shopping").click()
    page.wait_for_load_state("networkidle")
    with saves(page, "POST", "PUT", "PATCH"):
        page.get_by_role("button", name="Mark task done!").click()

    open_project(page, "Garden Party")
    open_task(page, "Borrow tables")
    page.get_by_role("button", name="More actions").click()
    with saves(page, "DELETE"):  # Straight to the trash, with no confirmation.
        page.get_by_role("button", name="Delete", exact=True).click()

    visit(page, "/tasks/by/upcoming?showNulls=true&showOverdue=true")
    visit(page, "/labels")


def main() -> None:
    out = Path(sys.argv[1])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1400, "height": 1000},
                                      timezone_id="UTC", record_har_path=out,
                                      record_har_content="embed")
        context.add_init_script(RECORD_BODIES)
        page = context.new_page()
        page.set_default_timeout(6000)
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
