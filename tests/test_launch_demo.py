"""The film may only claim what the recorded runs show."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

LAUNCH = Path(__file__).parents[1] / "launch"
_spec = importlib.util.spec_from_file_location("launch_demo", LAUNCH / "demo.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)
RUNS = json.loads((LAUNCH / "run.json").read_text())


def test_film_data_matches_the_recorded_run():
    shown = json.loads((LAUNCH / "run.js").read_text().removeprefix("window.RUN = ").rstrip(";\n"))
    assert demo.film_data(*RUNS) == shown


def test_reads_after_the_booking_are_not_shown():
    good, bad = copy.deepcopy(RUNS)
    good["calls"].append({"tool": "get_portal_renewals", "args": {}, "result": {"data": {"data": [{}]}}})
    assert demo.film_data(good, bad)["calls"] == demo.film_data(*RUNS)["calls"]


def _skip_notice(good, _bad):
    good["calls"] = [c for c in good["calls"] if c["tool"] != "get_portal_notices"]


def _try_express(good, _bad):
    good["calls"][-2]["args"]["body"]["service_code"] = "RENEW-EXPRESS"


def _later_slot(good, _bad):
    good["renewals"][0]["slot_id"] = good["approvals"][0]["body"]["slot_id"] = 706


def _gate_failed(_good, bad):
    bad["changed"] = True


@pytest.mark.parametrize("spoil", [_skip_notice, _try_express, _later_slot, _gate_failed])
def test_a_run_that_would_make_the_film_untrue_is_rejected(spoil):
    good, bad = copy.deepcopy(RUNS)
    spoil(good, bad)
    with pytest.raises(SystemExit):
        demo.film_data(good, bad)
