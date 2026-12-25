"""Uses the local Invoice Ninja like a person would and records the traffic as a HAR.

Usage: python targets/invoiceninja/capture.py OUT.har
Signs in with the generated local credentials in .env. All data entered is made up.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

BASE = "http://localhost:8012"
HERE = Path(__file__).parent


def load_env() -> dict[str, str]:
    lines = (HERE / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def field(page: Page, label: str, tag: str = "input"):
    """The first field after a label. The forms don't link labels to inputs."""
    return page.locator(f"xpath=//main//*[normalize-space(text())='{label}']/following::{tag}[1]").first


def save(page: Page, method: str, resource: str) -> dict:
    with page.expect_response(lambda r: r.request.method == method
                              and f"/api/v1/{resource}" in r.url) as got:
        page.get_by_role("button", name="Save", exact=True).click()
    if not got.value.ok:
        raise RuntimeError(f"{method} {resource} returned {got.value.status}: {got.value.text()}")
    return got.value.json()["data"]


def visit(page: Page, path: str) -> None:
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")


def search(page: Page, resource: str, text: str) -> None:
    visit(page, f"/{resource}")
    with page.expect_response(lambda r: f"/api/v1/{resource}" in r.url and "filter=" in r.url
                              and "filter=&" not in r.url):
        page.locator("#filter").fill(text)


def sign_in(page: Page) -> None:
    env = load_env()
    page.goto(BASE + "/login")
    page.locator("input[name=email]").fill(env["IN_USER_EMAIL"])
    page.keyboard.press("Enter")
    page.locator("input[type=password]").fill(env["IN_PASSWORD"])
    page.keyboard.press("Enter")
    page.wait_for_url("**/dashboard")
    page.wait_for_load_state("networkidle")


def create_client(page: Page, name: str, *, phone: str = "", city: str = "") -> dict:
    visit(page, "/clients/create")
    field(page, "Name").fill(name)
    page.locator("#first_name_0").fill("Test")
    page.locator("#email_0").fill("contact@example.com")
    if phone:
        field(page, "Phone").fill(phone)
    if city:
        page.locator("#city").fill(city)
    return save(page, "POST", "clients")


def create_product(page: Page, key: str, price: str) -> dict:
    visit(page, "/products/create")
    page.locator("main input").first.fill(key)
    field(page, "Description", "textarea").fill(f"{key} description")
    field(page, "Price").fill(price)
    return save(page, "POST", "products")


def create_invoice(page: Page, client: str, product: str, quantity: str) -> dict:
    visit(page, "/invoices/create")
    page.locator("main input[id^=headlessui-combobox-input]").first.fill(client)
    page.get_by_role("option", name=client).first.click()
    page.get_by_role("button", name="Add Item").click()
    row = page.locator("main table tbody tr").first
    row.locator("input").first.fill(product)
    page.get_by_text(f"{product} description", exact=True).click()
    row.locator("input").last.fill(quantity)
    page.keyboard.press("Tab")
    return save(page, "POST", "invoices")


def run(page: Page) -> None:
    tag = str(int(time.time()))[-6:]
    sign_in(page)

    acme = create_client(page, f"Acme {tag}", phone="555-0100", city="Springfield")
    globex = create_client(page, f"Globex {tag}")
    search(page, "clients", "Acme")
    visit(page, f"/clients/{acme['id']}")
    visit(page, f"/clients/{globex['id']}/edit")
    field(page, "Phone").fill("555-0199")
    save(page, "PUT", "clients")

    widget = create_product(page, f"Widget {tag}", "25")
    create_product(page, f"Gadget {tag}", "99.5")
    search(page, "products", "Widget")
    visit(page, f"/products/{widget['id']}/edit")
    field(page, "Price").fill("30")
    save(page, "PUT", "products")

    invoice = create_invoice(page, f"Acme {tag}", f"Widget {tag}", "3")
    create_invoice(page, f"Globex {tag}", f"Gadget {tag}", "1")
    search(page, "invoices", "0001")
    visit(page, f"/invoices/{invoice['id']}/edit")
    page.locator("#po_number").fill("PO-1")
    save(page, "PUT", "invoices")

    visit(page, "/payments")
    # Archiving from the list uses the bulk endpoint, the app's only route for it.
    visit(page, "/products")
    page.locator("main tbody input[type=checkbox]").first.click()
    page.get_by_role("button", name="Actions").first.click()
    with page.expect_response(lambda r: "/products/bulk" in r.url):
        page.get_by_text("Archive", exact=True).last.click()


def main() -> None:
    out = Path(sys.argv[1])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1400, "height": 1000},
                                      record_har_path=out, record_har_content="embed")
        page = context.new_page()
        page.set_default_timeout(5000)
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
