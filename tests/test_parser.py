import base64

import pytest
from harlib import entry, har

from tested_mcp.har_ingest.parser import build_spec, infer_schema, merge_schemas

APP = "http://app.local"


def spec_of(*entries, **kw):
    return build_spec(har(*entries), name="app", **kw)


def only(spec):
    assert len(spec.endpoints) == 1, [(e.method, e.path) for e in spec.endpoints]
    return spec.endpoints[0]


# --- noise ---

def test_drops_assets_preflights_and_other_origins():
    spec = spec_of(
        entry("GET", f"{APP}/api/items", resp=[]),
        entry("GET", f"{APP}/main.js", mime="text/javascript", resp="x"),
        entry("GET", f"{APP}/font", mime="font/woff2"),
        entry("GET", f"{APP}/dashboard", mime="text/html", resp="<html>"),
        entry("OPTIONS", f"{APP}/api/items"),
        entry("POST", "https://o1.ingest.sentry.io/api/1/envelope", resp={}),
    )
    assert only(spec).path == "/api/items"


def test_base_url_is_the_origin_serving_most_api_traffic():
    spec = spec_of(
        entry("GET", "https://cdn.other/config", resp={}),
        entry("GET", f"{APP}/api/a", resp={}),
        entry("GET", f"{APP}/api/b", resp={}),
    )
    assert spec.base_url == APP


def test_explicit_base_url_wins():
    spec = spec_of(
        entry("GET", "https://other.local/x", resp={}),
        entry("GET", f"{APP}/api/a", resp={}),
        entry("GET", f"{APP}/api/b", resp={}),
        base_url="https://other.local",
    )
    assert only(spec).path == "/x"


def test_endpoint_that_only_ever_failed_is_left_out():
    spec = spec_of(
        entry("GET", f"{APP}/api/a", resp={}),
        entry("GET", f"{APP}/api/gone", status=404, resp={"message": "no"}),
    )
    assert only(spec).path == "/api/a"


def test_no_api_traffic_is_an_error():
    with pytest.raises(ValueError, match="No API requests"):
        spec_of(entry("GET", f"{APP}/main.js", mime="text/javascript"))


# --- paths ---

def test_numeric_and_uuid_segments_collapse():
    spec = spec_of(
        entry("GET", f"{APP}/api/items/1", resp={}),
        entry("GET", f"{APP}/api/items/22", resp={}),
        entry("GET", f"{APP}/api/docs/8b1f0c52-6a0e-4a57-9d3b-0f6f3f1d2c11", resp={}),
    )
    assert [e.path for e in spec.endpoints] == ["/api/docs/{uuid}", "/api/items/{id}"]
    assert spec.endpoints[1].sample_count == 2


def test_opaque_id_collapses_when_a_response_showed_it_as_an_id():
    spec = spec_of(
        entry("GET", f"{APP}/api/clients", resp={"data": [{"id": "VolejRejNm"}]}),
        entry("GET", f"{APP}/api/clients/VolejRejNm", resp={}),
        entry("GET", f"{APP}/api/clientGroups", resp={}),
    )
    assert [e.path for e in spec.endpoints] == [
        "/api/clientGroups", "/api/clients", "/api/clients/{id}"]


def test_word_that_is_also_an_id_value_stays_literal():
    spec = spec_of(entry("GET", f"{APP}/api/invoices", resp={"tabs": [{"id": "invoices"}]}))
    assert only(spec).path == "/api/invoices"


def test_repeated_path_params_get_distinct_names():
    e = only(spec_of(entry("GET", f"{APP}/api/a/1/b/2", resp={})))
    assert e.path == "/api/a/{id}/b/{id2}"
    assert e.path_params == ["id", "id2"]


def test_api_version_segment_is_not_an_id():
    assert only(spec_of(entry("GET", f"{APP}/api/v1/x", resp={}))).path == "/api/v1/x"


# --- schemas ---

def test_required_only_when_present_in_every_sample():
    s = merge_schemas([infer_schema({"a": 1, "b": 2}), infer_schema({"a": 3})])
    assert s["required"] == ["a"]
    assert set(s["properties"]) == {"a", "b"}


def test_conflicting_types_are_unioned():
    s = merge_schemas([infer_schema({"a": None}), infer_schema({"a": "x"})])
    assert s["properties"]["a"]["type"] == ["null", "string"]


def test_integer_and_number_merge_to_number():
    assert merge_schemas([infer_schema(1), infer_schema(1.5)])["type"] == "number"


def test_boolean_is_not_an_integer():
    assert infer_schema(True) == {"type": "boolean"}


def test_empty_array_does_not_erase_known_item_schema():
    s = merge_schemas([infer_schema([]), infer_schema([{"a": 1}])])
    assert s["items"]["properties"] == {"a": {"type": "integer"}}


def test_nullable_object_keeps_its_properties():
    s = merge_schemas([infer_schema(None), infer_schema({"a": 1})])
    assert s["type"] == ["null", "object"]
    assert s["required"] == ["a"]


def test_query_params_required_only_if_always_sent():
    e = only(spec_of(
        entry("GET", f"{APP}/api/items?page=1&q=x", resp=[]),
        entry("GET", f"{APP}/api/items?page=2", resp=[]),
    ))
    assert set(e.query_schema["properties"]) == {"page", "q"}
    assert e.query_schema["required"] == ["page"]


def test_json_request_body_schema():
    e = only(spec_of(entry("POST", f"{APP}/api/items", req={"name": "x"}, resp={"id": 1})))
    assert e.request_content_type == "application/json"
    assert e.request_schema["properties"] == {"name": {"type": "string"}}


def test_form_request_body_schema():
    e = only(spec_of(entry("POST", f"{APP}/save", form={"ssid": "x"}, resp={})))
    assert e.request_content_type == "application/x-www-form-urlencoded"
    assert e.request_schema["properties"] == {"ssid": {"type": "string"}}


def test_failed_samples_do_not_shape_schemas():
    e = only(spec_of(
        entry("POST", f"{APP}/api/items", req={"name": "x"}, resp={"id": 1}),
        entry("POST", f"{APP}/api/items", status=422, req={}, resp={"message": "bad"}),
    ))
    assert e.request_schema["required"] == ["name"]
    assert set(e.response_schema["properties"]) == {"id"}
    assert e.status_codes == [200, 422]


def test_base64_response_is_decoded():
    raw = entry("GET", f"{APP}/api/a", resp="")
    raw["response"]["content"].update(
        text=base64.b64encode(b'{"a": 1}').decode(), encoding="base64")
    assert only(spec_of(raw)).response_schema["required"] == ["a"]


# --- safety ---

@pytest.mark.parametrize("method,path,kind", [
    ("GET", "/api/items", "read"),
    ("GET", "/items/5/delete", "write"),
    ("GET", "/logout", "write"),
    ("GET", "/api/deleted_items", "read"),
    ("POST", "/api/items/search", "write"),
    ("PUT", "/api/items/5", "write"),
    ("PATCH", "/api/items/5", "write"),
    ("DELETE", "/api/items/5", "write"),
])
def test_kind(method, path, kind):
    e = only(spec_of(entry(method, APP + path, resp={})))
    assert (e.kind, e.kind_source) == (kind, "inferred")


def test_override_changes_kind():
    e = only(spec_of(entry("POST", f"{APP}/api/search", req={}, resp=[]),
                     overrides={"POST /api/search": "read"}))
    assert (e.kind, e.kind_source) == ("read", "override")


def test_override_matching_nothing_is_an_error():
    with pytest.raises(ValueError, match="POST /api/serach"):
        spec_of(entry("POST", f"{APP}/api/search", resp=[]),
                overrides={"POST /api/serach": "read"})


# --- auth ---

def test_auth_records_names_and_never_values():
    spec = spec_of(entry(
        "GET", f"{APP}/api/a", resp={"token": "resp-secret"},
        headers={"X-API-TOKEN": "hdr-secret", "Authorization": "Bearer b-secret",
                 "X-Requested-With": "XMLHttpRequest", "Accept": "*/*"},
        cookies={"laravel_session": "ck-secret"},
    ))
    assert spec.auth.header_names == ["authorization", "x-api-token"]
    assert spec.auth.cookie_names == ["laravel_session"]
    assert spec.static_headers == {"x-requested-with": "XMLHttpRequest"}
    assert "secret" not in spec.model_dump_json()


# --- names ---

def test_endpoint_names_are_unique_and_valid_tool_names():
    spec = spec_of(
        entry("GET", f"{APP}/api/v1/clients", resp=[]),
        entry("GET", f"{APP}/api/v1/clients/1", resp={}),
        entry("PUT", f"{APP}/api/v1/clients/1", req={}, resp={}),
        entry("GET", f"{APP}/api/v1/client-notes", resp=[]),
        entry("GET", f"{APP}/api/v1/client_notes", resp=[]),
    )
    names = [e.name for e in spec.endpoints]
    assert len(set(names)) == 5
    assert "get_clients" in names and "get_clients_by_id" in names
    assert all(n.replace("_", "").isalnum() and len(n) <= 64 for n in names)


def test_cancelled_requests_are_ignored():
    e = only(spec_of(
        entry("GET", f"{APP}/api/items", resp=[]),
        entry("GET", f"{APP}/api/items", status=-1),
        entry("GET", f"{APP}/api/items", status=0),
    ))
    assert (e.status_codes, e.sample_count) == ([200], 1)
