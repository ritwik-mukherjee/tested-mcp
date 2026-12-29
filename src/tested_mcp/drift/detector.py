"""Compares an app's current behaviour with its saved spec."""
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict

from ..har_ingest.models import AppSpec, EndpointSpec, JsonSchema
from ..har_ingest.parser import build_spec, infer_schema
from ..mcp_gen.client import AppClient, classify_error

Severity = Literal["BREAKING", "INCONCLUSIVE", "NON_BREAKING", "INFO"]


class Finding(BaseModel):
    severity: Severity
    kind: str
    endpoint: str
    location: str = ""
    detail: str


class DriftReport(BaseModel):
    app: str
    source: str
    checked: int
    findings: list[Finding]

    def count(self, severity: Severity) -> int:
        return sum(f.severity == severity for f in self.findings)

    @property
    def exit_code(self) -> int:
        """1 for breaking drift, 2 if something could not be checked, else 0."""
        return 1 if self.count("BREAKING") else 2 if self.count("INCONCLUSIVE") else 0


def _types(schema: JsonSchema) -> set[str]:
    t = schema["type"]
    return set(t) if isinstance(t, list) else {t}


def _diff_schema(old: JsonSchema, new: JsonSchema, where: str) -> list[tuple[Severity, str, str, str]]:
    old_types, new_types = _types(old) - {"null"}, _types(new) - {"null"}
    if not new_types:
        return []  # Null here may only mean this record has no value.
    if not old_types:
        return [("NON_BREAKING", "type_learned", where, f"was only ever null, now {_name(new_types)}")]
    # PHP and others write an empty object as [], so an empty list proves nothing.
    if new_types == {"array"} and "items" not in new:
        return []
    extra = new_types - old_types
    if "integer" in old_types:
        extra -= {"number"}
    if "number" in old_types:
        extra -= {"integer"}
    if extra:
        return [("BREAKING", "type_changed", where, f"was {_name(old_types)}, now {_name(new_types)}")]

    found = []
    if "properties" in old and "properties" in new:
        before, after = old["properties"], new["properties"]
        for key in sorted(old["required"]):
            if key not in after:
                found.append(("BREAKING", "key_removed", f"{where}.{key}", "was always present"))
            elif key not in new["required"]:
                found.append(("NON_BREAKING", "key_now_optional", f"{where}.{key}",
                              "was always present, now sometimes missing"))
        for key in sorted(set(after) - set(before)):
            found.append(("NON_BREAKING", "key_added", f"{where}.{key}",
                          f"new field, {_name(_types(after[key]))}"))
        for key in sorted(set(before) & set(after)):
            found += _diff_schema(before[key], after[key], f"{where}.{key}")
    if "items" in new:
        if "items" in old:
            found += _diff_schema(old["items"], new["items"], f"{where}[]")
        else:
            found.append(("NON_BREAKING", "type_learned", f"{where}[]",
                          "was always empty, now has items"))
    return found


def _name(types: set[str]) -> str:
    return " or ".join(sorted(types))


def _new_required(old: JsonSchema | None, new: JsonSchema | None) -> list[str]:
    known = set((old or {}).get("properties", {}))
    return sorted(set((new or {}).get("required", [])) - known)


def _succeeded(ep: EndpointSpec) -> bool:
    return any(s < 400 for s in ep.status_codes)


def _compare(spec: AppSpec, seen: list[EndpointSpec], source: str,
             extra: list[Finding] | None = None) -> DriftReport:
    findings = list(extra or [])
    known = {(e.method, e.path): e for e in spec.endpoints}

    def add(ep: EndpointSpec, severity: Severity, kind: str, location: str, detail: str) -> None:
        findings.append(Finding(severity=severity, kind=kind, location=location, detail=detail,
                                endpoint=f"{ep.method} {ep.path}"))

    if seen and all(set(e.status_codes) <= {401, 403} for e in seen):
        expired = Finding(severity="INCONCLUSIVE", kind="session_expired", endpoint="all",
                          detail="Every request was refused. Sign in again and rerun.")
        return DriftReport(app=spec.name, source=source, checked=0, findings=[expired])

    for new in seen:
        old = known.get((new.method, new.path))
        if old is None:
            if _succeeded(new):
                add(new, "NON_BREAKING", "endpoint_added", "", "not in the spec")
            continue
        if not _succeeded(new):
            codes = set(new.status_codes)
            shown = ", ".join(map(str, sorted(codes)))
            if codes & {404, 410}:
                add(new, "BREAKING", "endpoint_gone", "", f"now returns {shown}")
            elif codes & {401, 403}:
                add(new, "BREAKING", "auth_rejected", "",
                    f"now returns {shown} while other endpoints still work")
            else:
                add(new, "INCONCLUSIVE", "request_failed", "", f"returned {shown}")
            continue
        for part, a, b in (("query", old.query_schema, new.query_schema),
                           ("body", old.request_schema, new.request_schema)):
            for name in _new_required(a, b):
                add(new, "BREAKING", "param_required", f"{part}.{name}",
                    "never sent before, now sent every time")
        if old.response_schema and new.response_schema:
            for finding in _diff_schema(old.response_schema, new.response_schema, "response"):
                add(new, *finding)
    return DriftReport(app=spec.name, source=source, checked=len(seen), findings=findings)


def diff_har(spec: AppSpec, har: dict) -> DriftReport:
    """Compare a fresh capture. Endpoints it didn't visit are listed but aren't drift."""
    seen = build_spec(har, name=spec.name, base_url=spec.base_url, include_failed=True).endpoints
    visited = {(e.method, e.path) for e in seen}
    missed = [Finding(severity="INFO", kind="not_observed", endpoint=f"{e.method} {e.path}",
                      detail="not used in this capture")
              for e in spec.endpoints if (e.method, e.path) not in visited]
    report = _compare(spec, seen, "har")
    report.findings += missed
    return report


class Probe(BaseModel):
    """One request that is safe to replay. Listing it here is what permits it."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    query: dict[str, Any] = {}
    id_from: str | None = None  # Take the id from the first record this earlier probe returned.


def _first_id(body: Any) -> Any:
    """From the main list, which apps call data, items, posts and so on."""
    rows = body if isinstance(body, list) else \
        next((v for v in body.values() if isinstance(v, list)), None) \
        if isinstance(body, dict) else None
    return rows[0].get("id") if isinstance(rows, list) and rows and isinstance(rows[0], dict) \
        else None


async def probe(spec: AppSpec, client: AppClient, probes: list[Probe]) -> DriftReport:
    """Replay listed GET requests against the live app."""
    endpoints = {e.name: e for e in spec.endpoints}
    for p in probes:
        ep = endpoints.get(p.tool)
        if ep is None or ep.kind != "read" or ep.method != "GET":
            raise ValueError(f"{p.tool} is not a read-only GET endpoint in the spec")
        if len(ep.path_params) != (1 if p.id_from else 0):
            raise ValueError(f"{p.tool}: set id_from if, and only if, the path takes one id")

    seen, failures, bodies = [], [], {}
    for p in probes:
        ep = endpoints[p.tool]
        label = f"{ep.method} {ep.path}"

        def inconclusive(kind: str, detail: str) -> None:
            failures.append(Finding(severity="INCONCLUSIVE", kind=kind, endpoint=label,
                                    detail=detail))

        args = {}
        if p.id_from:
            record_id = _first_id(bodies.get(p.id_from))
            if record_id is None:
                inconclusive("no_record", f"{p.id_from} returned no record to look up")
                continue
            args = {ep.path_params[0]: record_id}
        try:
            response = await client.fetch(client.prepare(ep, args, p.query, None))
        except httpx.HTTPError as e:
            inconclusive("unreachable", type(e).__name__)
            continue
        failure = classify_error(response)
        # A redirect to the login page is a refusal too.
        status = 401 if failure and failure[0] == "auth_expired" else response.status_code
        schema = None
        if not failure:
            try:
                bodies[p.tool] = response.json()
                schema = infer_schema(bodies[p.tool])
            except ValueError:
                schema = {"type": "string"}  # A page where data used to be.
        seen.append(EndpointSpec(name=ep.name, method=ep.method, path=ep.path, kind="read",
                                 response_schema=schema, status_codes=[status], sample_count=1))
    return _compare(spec, seen, "probe", failures)
