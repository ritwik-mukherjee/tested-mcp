import json

import httpx
import pytest
from harlib import entry, har
from typer.testing import CliRunner

from tested_mcp.cli import app as cli
from tested_mcp.drift.detector import Probe, diff_har, probe
from tested_mcp.drift.report import to_markdown
from tested_mcp.har_ingest.parser import build_spec
from tested_mcp.mcp_gen.client import AppClient, Session

U = "http://app.local/api"
ITEM = {"id": 1, "name": "a", "price": 10, "note": None, "tags": ["x"], "owner": {"id": 1}}


def capture(item=ITEM, *extra, url=f"{U}/items?page=1", status=200, body=None):
    return har(entry("GET", url, status=status, resp={"data": [item]}),
               entry("POST", f"{U}/items", req=body or {"name": "a"}, resp=item), *extra)


SPEC = build_spec(capture(), name="a")


def findings(new, severity=None):
    return {(f.kind, f.location) for f in diff_har(SPEC, new).findings
            if severity in (None, f.severity)}


def test_same_traffic_has_no_drift():
    r = diff_har(SPEC, capture())
    assert r.findings == [] and r.exit_code == 0


def test_removed_key_is_breaking():
    new = capture({k: v for k, v in ITEM.items() if k != "name"})
    assert ("key_removed", "response.data[].name") in findings(new, "BREAKING")
    assert diff_har(SPEC, new).exit_code == 1


def test_nested_removed_key_is_breaking():
    assert ("key_removed", "response.data[].owner.id") in findings(
        capture({**ITEM, "owner": {"x": 1}}), "BREAKING")


def test_changed_type_is_breaking():
    assert ("type_changed", "response.data[].price") in findings(
        capture({**ITEM, "price": "10"}), "BREAKING")


def test_added_field_is_not_breaking():
    r = diff_har(SPEC, capture({**ITEM, "color": "red"}))
    assert {(f.kind, f.severity) for f in r.findings} == {("key_added", "NON_BREAKING")}
    assert r.exit_code == 0


@pytest.mark.parametrize("patch", [
    {"price": 10.5},      # samples can't prove a number is always whole
    {"price": None},      # may simply be empty in this record
    {"note": "text"},     # had only ever been null
    {"tags": []},         # an empty list says nothing about its items
    {"owner": []},        # PHP writes an empty object as []
])
def test_ordinary_variation_is_not_breaking(patch):
    assert diff_har(SPEC, capture({**ITEM, **patch})).exit_code == 0


def test_new_required_params_are_breaking():
    got = findings(capture(url=f"{U}/items?page=1&tenant=2", body={"name": "a", "sku": "s"}),
                   "BREAKING")
    assert got == {("param_required", "query.tenant"), ("param_required", "body.sku")}


@pytest.mark.parametrize("status,kind", [(404, "endpoint_gone"), (410, "endpoint_gone"),
                                         (401, "auth_rejected"), (403, "auth_rejected")])
def test_failing_endpoint_is_breaking_when_others_work(status, kind):
    r = diff_har(SPEC, capture(status=status))
    assert [(f.kind, f.severity) for f in r.findings] == [(kind, "BREAKING")]


def test_endpoint_not_visited_is_not_drift():
    r = diff_har(SPEC, har(entry("GET", f"{U}/items?page=1", resp={"data": [ITEM]})))
    assert [(f.kind, f.severity) for f in r.findings] == [("not_observed", "INFO")]
    assert r.exit_code == 0


def test_new_endpoint_is_reported():
    r = diff_har(SPEC, capture(ITEM, entry("GET", f"{U}/new", resp={"a": 1})))
    assert [(f.kind, f.severity) for f in r.findings] == [("endpoint_added", "NON_BREAKING")]


# --- live probe ---

def client_for(handler):
    return AppClient(SPEC, Session(), transport=httpx.MockTransport(handler))


LIST = Probe(tool="get_items", query={"page": 1})


async def test_probe_finds_a_removed_key():
    c = client_for(lambda r: httpx.Response(200, json={"data": [{"id": 1}]}))
    r = await probe(SPEC, c, [LIST])
    assert ("key_removed", "response.data[].name") in {(f.kind, f.location) for f in r.findings}


async def test_probe_when_everything_is_refused_blames_the_session():
    r = await probe(SPEC, client_for(lambda r: httpx.Response(403, json={})), [LIST])
    assert [(f.kind, f.severity) for f in r.findings] == [("session_expired", "INCONCLUSIVE")]
    assert r.exit_code == 2


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(503),
    lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))])
async def test_outage_is_inconclusive_not_drift(handler):
    assert (await probe(SPEC, client_for(handler), [LIST])).exit_code == 2


async def test_non_json_reply_is_breaking():
    r = await probe(SPEC, client_for(lambda r: httpx.Response(200, text="<html>")), [LIST])
    assert [(f.kind, f.severity) for f in r.findings] == [("type_changed", "BREAKING")]


async def test_probe_refuses_writes_before_sending_anything():
    sent = []
    c = client_for(lambda r: sent.append(r) or httpx.Response(200, json={}))
    with pytest.raises(ValueError, match="post_items"):
        await probe(SPEC, c, [LIST, Probe(tool="post_items")])
    assert not sent


async def test_probe_takes_ids_from_a_list():
    spec = build_spec(har(entry("GET", f"{U}/items", resp={"data": [ITEM]}),
                          entry("GET", f"{U}/items/1", resp=ITEM)), name="a")
    seen = []

    def handler(r):
        seen.append(r.url.path)
        return httpx.Response(200, json=ITEM if r.url.path != "/api/items" else
                              {"data": [{**ITEM, "id": 42}]})

    c = AppClient(spec, Session(), transport=httpx.MockTransport(handler))
    r = await probe(spec, c, [Probe(tool="get_items"),
                              Probe(tool="get_items_by_id", id_from="get_items")])
    assert seen == ["/api/items", "/api/items/42"] and r.exit_code == 0


# --- CLI ---

def test_cli_writes_reports_and_exits_1_on_breaking_drift(tmp_path):
    (tmp_path / "spec.json").write_text(SPEC.model_dump_json())
    (tmp_path / "new.har").write_text(json.dumps(capture({"id": 1})))
    r = CliRunner().invoke(cli, ["drift", "har", str(tmp_path / "new.har"),
                                 str(tmp_path / "spec.json"), "--out", str(tmp_path)])
    assert r.exit_code == 1, r.output
    assert json.loads((tmp_path / "drift_report.json").read_text())["breaking"] > 0
    assert "`response.data[].name`" in (tmp_path / "drift_report.md").read_text()


async def test_expired_session_does_not_also_list_its_knock_on_failures():
    spec = build_spec(har(entry("GET", f"{U}/items", resp={"data": [ITEM]}),
                          entry("GET", f"{U}/items/1", resp=ITEM)), name="a")
    c = AppClient(spec, Session(), transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    r = await probe(spec, c, [Probe(tool="get_items"),
                              Probe(tool="get_items_by_id", id_from="get_items")])
    assert [f.kind for f in r.findings] == ["session_expired"]


def test_markdown_shortens_long_harmless_lists_but_never_breaking_ones():
    many = {f"k{i}": 1 for i in range(50)}
    added = to_markdown(diff_har(SPEC, capture({**ITEM, **many})))
    assert "more in drift_report.json" in added and added.count("key added") == 20
    old = build_spec(capture({**ITEM, **many}), name="a")
    assert to_markdown(diff_har(old, capture())).count("key removed") == 100


@pytest.mark.parametrize("wrap", [
    lambda rows: {"data": rows}, lambda rows: {"$schema": "s", "items": rows, "total": 1},
    lambda rows: {"posts": rows, "meta": {}}, lambda rows: rows])
async def test_probe_finds_the_first_record_whatever_the_list_is_called(wrap):
    spec = build_spec(har(entry("GET", f"{U}/items", resp=wrap([ITEM])),
                          entry("GET", f"{U}/items/1", resp=ITEM)), name="a")
    c = AppClient(spec, Session(), transport=httpx.MockTransport(lambda r: httpx.Response(
        200, json=ITEM if r.url.path != "/api/items" else wrap([ITEM]))))
    r = await probe(spec, c, [Probe(tool="get_items"),
                              Probe(tool="get_items_by_id", id_from="get_items")])
    assert (r.exit_code, r.checked) == (0, 2)
