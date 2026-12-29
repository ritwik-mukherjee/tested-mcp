import json

from harlib import entry, har
from typer.testing import CliRunner

from tested_mcp.cli import app
from tested_mcp.har_ingest.models import AppSpec

run = CliRunner().invoke


def write_har(tmp_path, *entries):
    p = tmp_path / "in.har"
    p.write_text(json.dumps(har(*entries)))
    return p


def test_ingest_writes_a_loadable_spec(tmp_path):
    src = write_har(tmp_path, entry("GET", "http://a.local/api/x", resp={"a": 1}))
    out = tmp_path / "spec.json"
    r = run(app, ["ingest", str(src), "--name", "demo", "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert AppSpec.model_validate_json(out.read_text()).endpoints[0].path == "/api/x"


def test_ingest_applies_overrides_file(tmp_path):
    src = write_har(tmp_path, entry("POST", "http://a.local/api/search", resp=[]))
    ov = tmp_path / "overrides.json"
    ov.write_text(json.dumps({"POST /api/search": "read"}))
    out = tmp_path / "spec.json"
    r = run(app, ["ingest", str(src), "--name", "d", "--out", str(out), "--overrides", str(ov)])
    assert r.exit_code == 0, r.output
    assert AppSpec.model_validate_json(out.read_text()).endpoints[0].kind == "read"


def test_ingest_reports_bad_har_without_traceback(tmp_path):
    p = tmp_path / "in.har"
    p.write_text("not json")
    r = run(app, ["ingest", str(p), "--name", "d", "--out", str(tmp_path / "s.json")])
    assert r.exit_code == 2
    assert "not a valid HAR" in r.output


def test_scrub_writes_clean_copy(tmp_path):
    src = write_har(tmp_path, entry("GET", "http://a.local/x", resp={"password": "zz-secret"}))
    out = tmp_path / "o.scrubbed.har"
    assert run(app, ["scrub", str(src), "--out", str(out)]).exit_code == 0
    assert "zz-secret" not in out.read_text()


def test_ingest_warns_when_the_capture_lost_a_request_body(tmp_path):
    """Chromium leaves some bodies out of a HAR. The tool would silently have nothing to fill in."""
    lost = entry("POST", "http://a.local/api/items", headers={"Content-Length": "42"}, resp={"id": 1})
    kept = entry("POST", "http://a.local/api/notes", headers={"Content-Length": "9"},
                 req={"a": 1}, resp={"id": 1})
    r = CliRunner().invoke(app, ["ingest", str(write_har(tmp_path, lost, kept)), "--name", "a",
                                 "--out", str(tmp_path / "s.json")])
    assert r.exit_code == 0
    assert "POST /api/items" in r.output
    assert "/api/notes" not in r.output
