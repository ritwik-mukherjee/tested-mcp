"""Controls the fictional licence portal for evals and the demo. Start portal.py first.

Usage: python targets/licence-portal/app.py login   (write a session for `tested-mcp serve`)
       python targets/licence-portal/app.py reset
"""
import importlib.util
import json
import sys
from pathlib import Path

import httpx

HERE = Path(__file__).parent
BASE = "http://127.0.0.1:8013"
JOB = "use their account on a licence portal"  # Completes "You help the user ..."
SESSION = HERE / "licence-portal.session.json"
_spec = importlib.util.spec_from_file_location("licence_portal", HERE / "portal.py")
portal = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(portal)
_KEYS = {"licences": "id", "slots": "id", "renewals": "id"}


def sign_in() -> dict[str, str]:
    r = httpx.post(f"{BASE}/portal/api/login", json={
        "licence_number": portal.LICENCES[0][1], "password": portal.PASSWORD})
    r.raise_for_status()
    return {"X-Portal-Session": r.json()["session_token"]}


async def browser_sign_in(page) -> None:
    await page.goto(BASE)
    await page.locator("#licence").fill(portal.LICENCES[0][1])
    await page.locator("#password").fill(portal.PASSWORD)
    await page.get_by_role("button", name="ENTER PORTAL").click()
    await page.get_by_text("PAGE 1 OF 9").wait_for()


def reset() -> None:
    portal.reset()


def expire_sessions() -> None:
    with portal.closing(portal.connect()) as db, db:
        db.execute("DELETE FROM sessions")


def snapshot() -> dict[str, dict[str, dict]]:
    return {table: {str(r[key]): {k: v for k, v in r.items() if k != key}
                    for r in portal._rows(f"SELECT * FROM {table}")} for table, key in _KEYS.items()}


def login() -> None:
    SESSION.touch(mode=0o600)
    SESSION.write_text(json.dumps({"headers": sign_in(), "cookies": {}}))
    print(f"Wrote {SESSION}")


if __name__ == "__main__":
    {"reset": reset, "login": login}[sys.argv[1]]()
