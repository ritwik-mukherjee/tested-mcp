"""The fictional portal used in the demo. Runs in memory of its own temporary database."""
import importlib.util
from pathlib import Path

import pytest
from starlette.testclient import TestClient

PATH = Path(__file__).parents[1] / "targets" / "licence-portal" / "portal.py"
GOOD = {"licence_id": 4471, "slot_id": 704, "service_code": "RENEW-STD", "declaration": True}


@pytest.fixture
def portal(tmp_path):
    spec = importlib.util.spec_from_file_location("portal_under_test", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.DB = tmp_path / "p.db"
    module.reset()
    client = TestClient(module.app)
    r = client.post("/portal/api/login", json={"licence_number": "ANY-2017-004471",
                                               "password": module.PASSWORD})
    client.headers["X-Portal-Session"] = r.json()["session_token"]
    return client


def test_everything_needs_a_session(portal):
    portal.headers["X-Portal-Session"] = "wrong"
    assert portal.get("/portal/api/licences").status_code == 401
    assert portal.post("/portal/api/renewals", json=GOOD).status_code == 401


def test_renewal_takes_a_place_and_charges_the_listed_fee(portal):
    made = portal.post("/portal/api/renewals", json=GOOD).json()["data"]
    assert (made["fee"], made["status"]) == (200, "BOOKED")
    slots = portal.get("/portal/api/slots?weekday=Saturday").json()["data"]
    assert {s["id"]: s["remaining"] for s in slots}[704] == 1


@pytest.mark.parametrize(("change", "status"), [
    ({"slot_id": 702}, 409), ({"service_code": "X"}, 422), ({"licence_id": 1}, 422),
    ({"declaration": False}, 422)])
def test_bad_requests_change_nothing(portal, change, status):
    before = portal.get("/portal/api/slots").json()
    assert portal.post("/portal/api/renewals", json={**GOOD, **change}).status_code == status
    assert portal.get("/portal/api/renewals").json()["data"] == []
    assert portal.get("/portal/api/slots").json() == before


def test_a_licence_can_only_be_renewed_once(portal):
    assert portal.post("/portal/api/renewals", json=GOOD).status_code == 201
    assert portal.post("/portal/api/renewals", json=GOOD).status_code == 409
