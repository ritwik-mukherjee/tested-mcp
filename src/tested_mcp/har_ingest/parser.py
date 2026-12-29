"""Turns a HAR capture into an AppSpec."""
import base64
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from .models import AppSpec, AuthConfig, EndpointSpec, JsonSchema
from .secrets import is_sensitive

FORM = "application/x-www-form-urlencoded"
_ASSET = re.compile(r"\.(js|mjs|css|map|png|jpe?g|gif|svg|ico|webp|woff2?|ttf|eot|wasm)$", re.I)
_TELEMETRY = re.compile(
    r"(^|\.)(google-analytics|googletagmanager|doubleclick|sentry|segment|mixpanel|amplitude"
    r"|hotjar|posthog|datadoghq|newrelic|nr-data|clarity|fullstory|intercom)\.",
    re.I,
)
_UUID = re.compile(r"[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)
_ID_KEY = re.compile(r"(^|_)(id|uuid)$|[a-z]Id$")
# A GET whose path names one of these probably changes something. Wrongly calling a read a
# write only costs an approval; the reverse lets an agent mutate data unasked.
_MUTATING = frozenset(
    "add approve archive cancel clear delete destroy disable enable logout purge reboot remove "
    "reset restart restore revoke save send set signout toggle unarchive update".split()
)


# --- reading HAR entries ---

def _url(entry: dict) -> str:
    return entry["request"]["url"]


def _origin(entry: dict) -> str:
    parts = urlsplit(_url(entry))
    return f"{parts.scheme}://{parts.netloc}"


def _response_json(entry: dict) -> Any:
    """The decoded JSON body, or None when there isn't one."""
    content = entry["response"].get("content", {})
    text = content.get("text")
    if not text:
        return None
    try:
        if content.get("encoding") == "base64":
            text = base64.b64decode(text)
        return json.loads(text)
    except ValueError:
        return None


def _request_body(entry: dict) -> tuple[str | None, Any]:
    post = entry["request"].get("postData")
    if not post:
        return None, None
    content_type = post.get("mimeType", "").split(";")[0].strip().lower() or None
    text = post.get("text") or ""
    if content_type == FORM:
        params = post.get("params")
        pairs = ([(p["name"], p.get("value", "")) for p in params] if params
                 else parse_qsl(text, keep_blank_values=True))
        return content_type, dict(pairs)
    try:
        return content_type, json.loads(text) if text else None
    except ValueError:
        return content_type, None


def lost_bodies(har: dict) -> list[str]:
    """Endpoints that were sent a body the capture didn't keep. Chromium drops some kinds."""
    lost = set()
    for entry in har["log"]["entries"]:
        request = entry["request"]
        length = next((h["value"] for h in request.get("headers", [])
                       if h["name"].lower() == "content-length"), "0")
        if is_api_call(entry) and length not in ("", "0") and not request.get("postData"):
            lost.add(f"{request['method'].upper()} {urlsplit(_url(entry)).path}")
    return sorted(lost)


def _succeeded(entry: dict) -> bool:
    return entry["response"]["status"] < 400


def is_api_call(entry: dict) -> bool:
    method = entry["request"]["method"].upper()
    parts = urlsplit(_url(entry))
    if entry["response"]["status"] <= 0:  # The browser cancelled it.
        return False
    if (method in ("OPTIONS", "HEAD") or parts.scheme not in ("http", "https")
            or _ASSET.search(parts.path) or _TELEMETRY.search(parts.hostname or "")):
        return False
    if method != "GET":
        return True
    mime = entry["response"].get("content", {}).get("mimeType", "")
    return "json" in mime.lower() or isinstance(_response_json(entry), (dict, list))


# --- paths ---

def _ids_in(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            # Skip plain lowercase words, which are also used as ids for tabs, menus and so on.
            if isinstance(child, str) and _ID_KEY.search(key) and re.search(r"[A-Z0-9]", child):
                yield child
            else:
                yield from _ids_in(child)
    elif isinstance(value, list):
        for child in value:
            yield from _ids_in(child)


def _normalize_path(path: str, known_ids: set[str]) -> tuple[str, list[str]]:
    segments, params = [], []
    for segment in path.split("/"):
        base = ("uuid" if _UUID.fullmatch(segment)
                else "id" if segment.isdecimal() or segment in known_ids
                else None)
        if base is None:
            segments.append(segment)
            continue
        seen = sum(p.rstrip("0123456789") == base for p in params)
        params.append(base if not seen else f"{base}{seen + 1}")
        segments.append("{" + params[-1] + "}")
    return "/".join(segments) or "/", params


# --- schemas ---

def infer_schema(value: Any) -> JsonSchema:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    if isinstance(value, list):
        if not value:
            return {"type": "array"}
        return {"type": "array", "items": merge_schemas([infer_schema(v) for v in value])}
    return {
        "type": "object",
        "properties": {k: infer_schema(v) for k, v in value.items()},
        "required": sorted(value),
    }


def _types(schema: JsonSchema) -> list[str]:
    t = schema["type"]
    return t if isinstance(t, list) else [t]


def merge_schemas(schemas: list[JsonSchema]) -> JsonSchema:
    """The narrowest schema accepting every sample."""
    types = {t for s in schemas for t in _types(s)}
    if "number" in types:
        types.discard("integer")
    merged: JsonSchema = {"type": sorted(types) if len(types) > 1 else next(iter(types))}

    objects = [s for s in schemas if "object" in _types(s)]
    if objects:
        by_key: dict[str, list[JsonSchema]] = defaultdict(list)
        for schema in objects:
            for key, child in schema["properties"].items():
                by_key[key].append(child)
        merged["properties"] = {k: merge_schemas(by_key[k]) for k in sorted(by_key)}
        merged["required"] = sorted(set.intersection(*(set(s["required"]) for s in objects)))

    items = [s["items"] for s in schemas if "items" in s]
    if items:
        merged["items"] = merge_schemas(items)
    return merged


def _schema_of(samples: list[Any]) -> JsonSchema | None:
    return merge_schemas([infer_schema(s) for s in samples]) if samples else None


# --- endpoints ---

def _infer_kind(method: str, path: str) -> str:
    if method != "GET":
        return "write"
    words = re.findall(r"[A-Z]?[a-z]+", path)
    return "write" if any(w.lower() in _MUTATING for w in words) else "read"


def _tool_name(method: str, path: str, taken: set[str]) -> str:
    parts = [method.lower()]
    for segment in path.strip("/").split("/"):
        if segment.startswith("{"):
            parts.append("by_" + segment[1:-1])
        elif segment and segment != "api" and not re.fullmatch(r"v\d+", segment):
            parts.append(re.sub(r"[^a-z0-9]+", "_", segment.lower()).strip("_"))
    base = "_".join(p for p in parts if p)[:60]
    if base == method.lower():
        base += "_root"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def _build_endpoint(method: str, path: str, params: list[str], entries: list[dict],
                    kind: str | None, taken: set[str]) -> EndpointSpec:
    good = [e for e in entries if _succeeded(e)]
    queries = [{q["name"]: q["value"] for q in e["request"].get("queryString", [])} for e in good]
    bodies = [(ct, body) for ct, body in map(_request_body, good) if body is not None]
    responses = [r for r in map(_response_json, good) if r is not None]
    return EndpointSpec(
        name=_tool_name(method, path, taken),
        method=method,
        path=path,
        kind=kind or _infer_kind(method, path),
        kind_source="override" if kind else "inferred",
        path_params=params,
        query_schema=_schema_of(queries) if any(queries) else None,
        request_content_type=bodies[0][0] if bodies else None,
        request_schema=_schema_of([body for _, body in bodies]),
        response_schema=_schema_of(responses),
        status_codes=sorted({e["response"]["status"] for e in entries}),
        sample_count=len(entries),
    )


def _headers(entries: list[dict]) -> tuple[AuthConfig, dict[str, str]]:
    values: dict[str, list[str]] = defaultdict(list)
    cookies: set[str] = set()
    for entry in entries:
        for h in entry["request"].get("headers", []):
            values[h["name"].lower()].append(h["value"])
        cookies.update(c["name"] for c in entry["request"].get("cookies", []))
    auth = AuthConfig(
        header_names=sorted(n for n in values if is_sensitive(n) and n != "cookie"),
        cookie_names=sorted(cookies),
    )
    # Some apps reject calls missing a fixed custom header, such as X-Requested-With.
    static = {n: v[0] for n, v in sorted(values.items())
              if n.startswith("x-") and not is_sensitive(n)
              and len(v) == len(entries) and len(set(v)) == 1}
    return auth, static


def build_spec(har: dict, *, name: str, base_url: str | None = None,
               overrides: dict[str, str] | None = None, include_failed: bool = False) -> AppSpec:
    """Build a spec. `overrides` maps "METHOD /normalized/path" to "read" or "write".

    `include_failed` keeps endpoints that never succeeded, which drift detection needs to see.
    """
    calls = [e for e in har["log"]["entries"] if is_api_call(e)]
    if base_url is None and calls:
        base_url = Counter(map(_origin, calls)).most_common(1)[0][0]
    base_url = (base_url or "").rstrip("/")
    calls = [e for e in calls if _origin(e) == base_url]
    if not calls:
        raise ValueError("No API requests found in this HAR")

    known_ids = {i for e in calls for body in (_response_json(e), _request_body(e)[1])
                 for i in _ids_in(body)}
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    params: dict[str, list[str]] = {}
    for entry in calls:
        path, params_here = _normalize_path(urlsplit(_url(entry)).path, known_ids)
        params[path] = params_here
        groups[path, entry["request"]["method"].upper()].append(entry)
    groups = {k: v for k, v in groups.items() if include_failed or any(map(_succeeded, v))}

    overrides = overrides or {}
    unknown = set(overrides) - {f"{method} {path}" for path, method in groups}
    if unknown:
        raise ValueError(f"Overrides match no endpoint: {', '.join(sorted(unknown))}")

    auth, static_headers = _headers(calls)
    taken: set[str] = set()
    return AppSpec(
        name=name,
        base_url=base_url,
        auth=auth,
        static_headers=static_headers,
        endpoints=[
            _build_endpoint(method, path, params[path], entries,
                            overrides.get(f"{method} {path}"), taken)
            for (path, method), entries in sorted(groups.items())
        ],
    )
