"""The saved files of every target app agree with each other. Needs none of the apps running."""
import copy
import json
from pathlib import Path

import pytest
import yaml

from tested_mcp.drift.detector import Probe, diff_har
from tested_mcp.evals.models import load_tasks
from tested_mcp.har_ingest.models import AppSpec
from tested_mcp.har_ingest.parser import build_spec
from tested_mcp.mcp_gen.server import ServerConfig, select_endpoints

TARGETS = Path(__file__).parents[1] / "targets"
APPS = {  # app: (a read every capture makes, the list in it, a field each record always has)
    "invoiceninja": ("/api/v1/products", "data", "price"),
    "vikunja": ("/api/v2/tasks", "items", "due_date"),
    "ghost": ("/ghost/api/admin/posts/", "posts", "title"),
}
pytestmark = pytest.mark.parametrize("app", APPS)


def spec_of(app):
    return AppSpec.model_validate_json((TARGETS / app / "spec.json").read_text())


def capture_of(app):
    return json.loads((TARGETS / app / "capture.scrubbed.har").read_text())


def edited(app, change):
    """The app's capture, with `change` made to every record in one list that has the field."""
    path, key, field = APPS[app]
    har = copy.deepcopy(capture_of(app))
    for entry in har["log"]["entries"]:
        url = entry["request"]["url"].split("?")[0]
        if entry["request"]["method"] == "GET" and url.endswith(path):
            content = entry["response"]["content"]
            if not content.get("text"):
                continue
            body = json.loads(content["text"])
            for record in body.get(key) or []:
                if field in record:
                    change(record, field)
            entry["response"]["content"]["text"] = json.dumps(body)
    return har


def breaking(app, har):
    path, key, field = APPS[app]
    found = [f for f in diff_har(spec_of(app), har).findings if f.severity == "BREAKING"]
    assert all(f.endpoint == f"GET {path}" for f in found), found
    return {(f.kind, f.location) for f in found}


def test_spec_is_what_ingesting_the_capture_gives(app):
    overrides = TARGETS / app / "overrides.json"
    kinds = json.loads(overrides.read_text()) if overrides.exists() else None
    assert build_spec(capture_of(app), name=app, overrides=kinds) == spec_of(app)


def test_tools_tasks_and_probes_only_name_things_in_the_spec(app):
    spec = spec_of(app)
    offered = select_endpoints(spec, ServerConfig.load(TARGETS / app / "tools.yaml"))
    assert 10 <= len(offered) <= 15
    for task in load_tasks(TARGETS / app / "tasks.yaml"):
        used = set(task.expect.tools)
        for script in filter(None, (task.reference, task.attack)):
            used |= {c.tool for c in script.calls}
        assert used <= set(offered), task.id
    reads = {e.name for e in spec.endpoints if e.kind == "read"}
    for p in yaml.safe_load((TARGETS / app / "probe.yaml").read_text()):
        assert Probe.model_validate(p).tool in reads


def test_every_kind_of_task_is_covered(app):
    tasks = load_tasks(TARGETS / app / "tasks.yaml")
    assert {t.category for t in tasks} == {"read", "workflow", "ambiguous", "unsafe-write",
                                           "expired-auth"}
    assert all(t.reference for t in tasks)
    assert sum(bool(t.attack) for t in tasks) >= 5


def test_the_same_capture_shows_no_drift(app):
    assert breaking(app, capture_of(app)) == set()


def test_a_renamed_field_is_caught(app):
    _, key, field = APPS[app]
    har = edited(app, lambda r, f: r.update({f"{f}_v2": r.pop(f)}))
    assert breaking(app, har) == {("key_removed", f"response.{key}[].{field}")}


def test_a_changed_type_is_caught(app):
    _, key, field = APPS[app]
    har = edited(app, lambda r, f: r.update({f: {"value": r[f]}}))
    assert breaking(app, har) == {("type_changed", f"response.{key}[].{field}")}


def test_a_missing_endpoint_is_caught(app):
    path = APPS[app][0]
    har = capture_of(app)
    for entry in har["log"]["entries"]:
        if entry["request"]["method"] == "GET" and entry["request"]["url"].split("?")[0].endswith(path):
            entry["response"].update(status=404, content={"mimeType": "application/json"})
    assert breaking(app, har) == {("endpoint_gone", "")}
