import json

import httpx
import pytest
from harlib import entry, har
from mcp import Client

from tested_mcp.har_ingest.parser import build_spec
from tested_mcp.mcp_gen.client import AppClient, Session
from tested_mcp.mcp_gen.safety import ApprovalStore
from tested_mcp.mcp_gen.server import ServerConfig, ToolConfig, build_server

APP = "http://app.local"
SESSION = Session(headers={"x-api-token": "hdr-secret"}, cookies={"sid": "ck-secret"})


@pytest.fixture
def spec():
    h = {"X-API-TOKEN": "t", "X-Requested-With": "XMLHttpRequest"}
    return build_spec(har(
        entry("GET", f"{APP}/api/items?q=x&page=1", headers=h, resp={"data": [{"id": 1, "n": "a"}]}),
        entry("GET", f"{APP}/api/items/1", headers=h, resp={"id": 1}),
        entry("POST", f"{APP}/api/items", headers=h, req={"name": "x", "qty": 1}, resp={"id": 1}),
        entry("PUT", f"{APP}/api/items/1", headers=h, req={"name": "x"}, resp={"id": 1}),
        entry("POST", f"{APP}/legacy/save", headers=h, form={"ssid": "x"}, resp={}),
        entry("POST", f"{APP}/api/login", headers=h, req={"u": "x"}, resp={"token": "t"}),
    ), name="demo")


class App:
    """A fake web app that records what reaches it."""

    def __init__(self, respond=None):
        self.requests = []
        self.respond = respond or (lambda r: httpx.Response(200, json={"id": 1}))

    def __call__(self, request):
        self.requests.append(request)
        return self.respond(request)


def server_for(spec, app, tmp_path, *, approver=None, config=None, **kw):
    client = AppClient(spec, SESSION, transport=httpx.MockTransport(app), **kw)
    return build_server(spec, client, ApprovalStore(tmp_path / "approvals"),
                        approver=approver, config=config)


async def call(server, name, args=None):
    async with Client(server) as c:
        r = await c.call_tool(name, args or {})
    return json.loads(r.content[0].text), r.is_error


# --- tools ---

async def test_tools_are_typed_and_marked_read_or_write(spec, tmp_path):
    async with Client(server_for(spec, App(), tmp_path)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    read, write = tools["get_items_by_id"], tools["put_items_by_id"]
    assert read.input_schema["required"] == ["id"]
    assert read.annotations.read_only_hint is True
    assert "dry_run" not in read.input_schema["properties"]
    assert write.annotations.read_only_hint is False
    assert write.input_schema["properties"]["dry_run"]["default"] is True
    assert set(write.input_schema["properties"]["body"]["properties"]) == {"name"}


async def test_sign_in_endpoints_are_never_exposed(spec, tmp_path):
    async with Client(server_for(spec, App(), tmp_path)) as c:
        assert "post_login" not in {t.name for t in (await c.list_tools()).tools}
    with pytest.raises(ValueError, match="post_login"):
        server_for(spec, App(), tmp_path, config=ServerConfig(tools={"post_login": ToolConfig()}))


async def test_config_picks_tools_and_fields(spec, tmp_path):
    cfg = ServerConfig(tools={"post_items": ToolConfig(description="Add an item.", body=["name"])})
    async with Client(server_for(spec, App(), tmp_path, config=cfg)) as c:
        [tool] = (await c.list_tools()).tools
    assert tool.description.startswith("Add an item.")
    assert set(tool.input_schema["properties"]["body"]["properties"]) == {"name"}


def test_config_naming_an_unknown_tool_is_an_error(spec, tmp_path):
    with pytest.raises(ValueError, match="nope"):
        server_for(spec, App(), tmp_path, config=ServerConfig(tools={"nope": ToolConfig()}))


# --- reads ---

async def test_read_sends_session_and_query(spec, tmp_path):
    app = App()
    out, err = await call(server_for(spec, app, tmp_path), "get_items", {"query": {"q": "hi"}})
    [r] = app.requests
    assert not err and out["status_code"] == 200
    assert str(r.url) == f"{APP}/api/items?q=hi"
    assert r.headers["x-api-token"] == "hdr-secret"
    assert r.headers["x-requested-with"] == "XMLHttpRequest"
    assert "ck-secret" in r.headers["cookie"]


@pytest.mark.parametrize("bad", ["", "..", "."])
async def test_bad_path_values_never_reach_the_app(spec, tmp_path, bad):
    app = App()
    out, err = await call(server_for(spec, app, tmp_path), "get_items_by_id", {"id": bad})
    assert err and out["error"] == "invalid_arguments" and not app.requests


async def test_path_values_cannot_reach_another_endpoint(spec, tmp_path):
    app = App()
    await call(server_for(spec, app, tmp_path), "get_items_by_id", {"id": "1/../../x?y=1"})
    assert app.requests[0].url.raw_path == b"/api/items/1%2F..%2F..%2Fx%3Fy%3D1"


async def test_unknown_or_missing_arguments_are_reported(spec, tmp_path):
    s = server_for(spec, App(), tmp_path)
    for args in ({}, {"id": 1, "zzz": 2}):
        out, err = await call(s, "get_items_by_id", args)
        assert err and out["error"] == "invalid_arguments"


async def test_long_lists_are_cut_with_counts(spec, tmp_path):
    app = App(lambda r: httpx.Response(200, json={
        "data": [{"id": i} for i in range(1, 101)], "meta": {"pagination": {"total": 450}}}))
    out, _ = await call(server_for(spec, app, tmp_path, max_items=10), "get_items")
    assert len(out["data"]["data"]) == 10
    assert out["truncated"] == [{"path": "data", "returned_count": 10, "total_count": 450}]


async def test_large_items_are_cut_to_the_size_limit(spec, tmp_path):
    app = App(lambda r: httpx.Response(200, json=[{"t": "word " * 200} for _ in range(20)]))
    out, _ = await call(server_for(spec, app, tmp_path, max_chars=5000), "get_items")
    assert 0 < out["truncated"][0]["returned_count"] < 20
    assert out["truncated"][0]["total_count"] == 20
    assert len(json.dumps(out)) < 6000


async def test_credentials_in_responses_are_redacted_and_empty_fields_dropped(spec, tmp_path):
    app = App(lambda r: httpx.Response(200, json={
        "id": 1, "api_token": "zz-secret", "phone": "", "balance": 0, "email": "a@b.co"}))
    out, _ = await call(server_for(spec, app, tmp_path), "get_items_by_id", {"id": 1})
    assert out["data"] == {"id": 1, "api_token": "[redacted]", "balance": 0, "email": "a@b.co"}


# --- errors ---

@pytest.mark.parametrize("response,code", [
    (httpx.Response(401, json={}), "auth_expired"),
    (httpx.Response(403, json={"message": "Invalid token"}), "auth_expired"),
    (httpx.Response(302, headers={"location": "/login?next=x"}), "auth_expired"),
    (httpx.Response(404, json={}), "not_found"),
    (httpx.Response(422, json={"message": "name required"}), "validation_failed"),
    (httpx.Response(429, json={}), "rate_limited"),
    (httpx.Response(500, text="<html>boom"), "server_error"),
    (httpx.Response(418, json={}), "http_error"),
])
async def test_errors_are_structured(spec, tmp_path, response, code):
    out, err = await call(server_for(spec, App(lambda r: response), tmp_path), "get_items")
    assert err and out["error"] == code
    assert out["status_code"] == response.status_code
    assert out["endpoint"] == "GET /api/items" and out["hint"]


async def test_app_message_is_passed_on(spec, tmp_path):
    app = App(lambda r: httpx.Response(422, json={"message": "name required"}))
    out, _ = await call(server_for(spec, app, tmp_path), "get_items")
    assert "name required" in json.dumps(out["details"])


async def test_unreachable_app(spec, tmp_path):
    def boom(r):
        raise httpx.ConnectError("refused")
    out, err = await call(server_for(spec, App(boom), tmp_path), "get_items")
    assert err and out["error"] == "unreachable" and out["status_code"] is None


# --- write gate ---

BODY = {"body": {"name": "New"}}


async def test_write_defaults_to_a_preview(spec, tmp_path):
    app = App()
    out, err = await call(server_for(spec, app, tmp_path), "post_items", BODY)
    assert not err and not app.requests
    assert out["dry_run"] is True and out["executed"] is False
    req = out["request"]
    assert (req["method"], req["url"], req["body"]) == ("POST", f"{APP}/api/items", {"name": "New"})
    assert req["headers"]["x-api-token"] == "[redacted]"
    assert "secret" not in json.dumps(out)


@pytest.mark.parametrize("args", [
    {"dry_run": False},
    {"dry_run": False, "approval_token": "yes-approved"},
    {"dry_run": "false"},
    {"dry_run": 0},
    {"dry_run": None},
])
async def test_agent_cannot_approve_its_own_write(spec, tmp_path, args):
    app = App()
    out, _ = await call(server_for(spec, app, tmp_path), "post_items", {**BODY, **args})
    assert not app.requests and not out.get("executed")


async def test_approved_write_runs_exactly_once(spec, tmp_path):
    app = App()
    server = server_for(spec, app, tmp_path)
    out, _ = await call(server, "post_items", BODY)
    token = ApprovalStore(tmp_path / "approvals").approve(out["approval_id"])
    go = {**BODY, "dry_run": False, "approval_token": token}
    out, err = await call(server, "post_items", go)
    assert not err and out["executed"] is True
    assert json.loads(app.requests[0].content) == {"name": "New"}
    out, err = await call(server, "post_items", go)
    assert err and out["error"] == "approval_required" and len(app.requests) == 1


async def test_approval_does_not_cover_a_changed_body(spec, tmp_path):
    app = App()
    server = server_for(spec, app, tmp_path)
    out, _ = await call(server, "post_items", BODY)
    token = ApprovalStore(tmp_path / "approvals").approve(out["approval_id"])
    out, err = await call(server, "post_items", {
        "body": {"name": "Other"}, "dry_run": False, "approval_token": token})
    assert err and not app.requests


@pytest.mark.parametrize("answer", [True, False])
async def test_approver_callback_decides(spec, tmp_path, answer):
    app, seen = App(), []

    async def approver(preview):
        seen.append(preview)
        return answer

    out, err = await call(server_for(spec, app, tmp_path, approver=approver),
                          "post_items", {**BODY, "dry_run": False})
    assert seen[0]["body"] == {"name": "New"}
    assert len(app.requests) == int(answer) and err is not answer
    if not answer:
        assert out["error"] == "approval_denied"


async def test_failed_write_is_not_reported_as_executed(spec, tmp_path):
    app = App(lambda r: httpx.Response(422, json={"message": "bad"}))

    async def yes(_):
        return True

    out, err = await call(server_for(spec, app, tmp_path, approver=yes),
                          "post_items", {**BODY, "dry_run": False})
    assert err and out["error"] == "validation_failed" and "executed" not in out


async def test_preview_flags_fields_never_seen_in_the_app(spec, tmp_path):
    out, _ = await call(server_for(spec, App(), tmp_path), "post_items", {"body": {"nme": "x"}})
    assert "nme" in out["warnings"][0]


async def test_form_endpoint_sends_form_data(spec, tmp_path):
    app = App()

    async def yes(_):
        return True

    await call(server_for(spec, app, tmp_path, approver=yes), "post_legacy_save",
               {"body": {"ssid": "home net"}, "dry_run": False})
    assert app.requests[0].content == b"ssid=home+net"


# --- session loading ---

def test_session_loads_from_file_or_env(tmp_path, spec, monkeypatch):
    f = tmp_path / "s.session.json"
    f.write_text(json.dumps({"headers": {"X-API-TOKEN": "a"}, "cookies": {}}))
    assert Session.load(spec, f).headers == {"X-API-TOKEN": "a"}
    monkeypatch.setenv("TESTED_MCP_HEADER_X_API_TOKEN", "b")
    assert Session.load(spec, None).headers == {"x-api-token": "b"}


# --- apps that save lists of changes, or wrap their fields ---

@pytest.fixture
def patch_spec():
    e = entry("PATCH", f"{APP}/api/tasks/1", resp={"id": 1},
              req=[{"op": "add", "path": "/done", "value": True},
                   {"op": "add", "path": "/title", "value": "x"}])
    e["request"]["postData"]["mimeType"] = "application/json-patch+json"
    return build_spec(har(e), name="demo")


async def test_a_body_that_is_a_list_of_changes_is_sent_as_the_app_sends_it(patch_spec, tmp_path):
    async def yes(_):
        return True

    app = App()
    body = [{"op": "add", "path": "/done", "value": True}]
    out, failed = await call(server_for(patch_spec, app, tmp_path, approver=yes),
                             "patch_tasks_by_id", {"id": 1, "body": body, "dry_run": False})
    assert not failed, out
    assert app.requests[0].headers["content-type"] == "application/json-patch+json"
    assert json.loads(app.requests[0].content) == body


async def test_the_body_must_have_the_shape_the_app_uses(spec, patch_spec, tmp_path):
    out, failed = await call(server_for(patch_spec, App(), tmp_path), "patch_tasks_by_id",
                             {"id": 1, "body": {"done": True}})
    assert failed and "list" in out["hint"]
    out, failed = await call(server_for(spec, App(), tmp_path), "put_items_by_id",
                             {"id": 1, "body": [{"name": "x"}]})
    assert failed and "object" in out["hint"]


async def test_only_updates_to_one_record_promise_to_keep_omitted_fields(tmp_path):
    """Some apps create with PUT, where there is no current value to keep."""
    made = build_spec(har(
        entry("PUT", f"{APP}/api/projects", req={"title": "x"}, resp={"id": 1}),
        entry("PUT", f"{APP}/api/projects/1", req={"title": "x"}, resp={"id": 1})), name="d")
    async with Client(server_for(made, App(), tmp_path)) as c:
        notes = {t.name: t.input_schema["properties"]["body"]["description"]
                 for t in (await c.list_tools()).tools}
    assert "Omitted" not in notes["put_projects"]
    assert "Omitted" in notes["put_projects_by_id"]


async def test_config_can_pick_fields_inside_a_wrapper(tmp_path):
    wrapped = build_spec(har(entry("POST", f"{APP}/api/posts", resp={"id": 1}, req={
        "posts": [{"title": "x", "status": "draft", "uuid": "u"}], "meta": {"a": 1}})), name="d")
    config = ServerConfig(tools={"post_posts": ToolConfig(body=["posts.title", "posts.status"])})
    async with Client(server_for(wrapped, App(), tmp_path, config=config)) as c:
        body = (await c.list_tools()).tools[0].input_schema["properties"]["body"]
    assert set(body["properties"]) == {"posts"}
    assert set(body["properties"]["posts"]["items"]["properties"]) == {"title", "status"}
    with pytest.raises(ValueError, match="posts.nope"):
        server_for(wrapped, App(), tmp_path, config=ServerConfig(
            tools={"post_posts": ToolConfig(body=["posts.nope"])}))
