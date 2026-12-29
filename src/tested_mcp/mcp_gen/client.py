"""Sends requests described by a spec to the app and shapes what comes back for an agent."""
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote, urlencode

import httpx

from ..har_ingest.models import AppSpec, EndpointSpec
from ..har_ingest.parser import FORM
from ..har_ingest.secrets import is_sensitive, redact


@dataclass
class Session:
    """The signed-in user's credentials. Kept out of specs, previews and tool results."""

    headers: dict[str, str] = field(default_factory=dict)
    cookies: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, spec: AppSpec, path: Path | None) -> Self:
        """From a JSON file, else from TESTED_MCP_HEADER_<NAME> / TESTED_MCP_COOKIE_<NAME>."""
        if path:
            return cls(**json.loads(path.read_text()))

        def from_env(kind: str, names: list[str]) -> dict[str, str]:
            keys = {n: f"TESTED_MCP_{kind}_" + re.sub(r"\W", "_", n).upper() for n in names}
            return {n: os.environ[k] for n, k in keys.items() if k in os.environ}

        return cls(from_env("HEADER", spec.auth.header_names),
                   from_env("COOKIE", spec.auth.cookie_names))


class ToolError(Exception):
    """A failure the agent should see as {error, status_code, endpoint, hint}."""

    def __init__(self, error: str, hint: str, *, endpoint: str = "",
                 status_code: int | None = None, details: Any = None) -> None:
        super().__init__(hint)
        self.payload = {"error": error, "status_code": status_code, "endpoint": endpoint,
                        "hint": hint}
        if details:
            self.payload["details"] = details


@dataclass(frozen=True)
class PreparedRequest:
    endpoint: str
    method: str
    url: str
    headers: dict[str, str]
    body: Any
    content: bytes | None

    @property
    def fingerprint(self) -> str:
        """Identifies the effect of the request: same method, URL and body."""
        return json.dumps([self.method, self.url, self.body], sort_keys=True)

    def preview(self) -> dict:
        shown = {k: "[redacted]" if is_sensitive(k) else v for k, v in self.headers.items()}
        return {"method": self.method, "url": self.url, "headers": shown, "body": self.body}


_AUTH_HINT = ("The session has expired or lacks permission. Ask the user to sign in again. "
              "Do not guess what the data would have been.")


def classify_error(response: httpx.Response) -> tuple[str, str] | None:
    status = response.status_code
    to_login = re.search(r"log-?in|sign-?in", response.headers.get("location", ""), re.I)
    if status in (401, 403) or (response.is_redirect and to_login):
        return "auth_expired", _AUTH_HINT
    if status < 400:
        return None
    if status in (404, 410):
        return "not_found", "Nothing exists at this address. Check the id with a list tool."
    if status in (400, 409, 422):
        return "validation_failed", "The app rejected these values. See details, then correct them."
    if status == 429:
        return "rate_limited", "Too many requests. Wait before trying again."
    if status >= 500:
        return "server_error", "The app failed. The request may or may not have taken effect."
    return "http_error", "The app refused the request."


def _drop_empty(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_empty(v) for k, v in value.items() if v not in ("", None, [], {})}
    if isinstance(value, list):
        return [_drop_empty(v) for v in value]
    return value


class AppClient:
    def __init__(self, spec: AppSpec, session: Session, *, max_items: int = 25,
                 max_chars: int = 24_000, transport: httpx.AsyncBaseTransport | None = None,
                 timeout: float = 30) -> None:
        self._spec, self._session = spec, session
        self._max_items, self._max_chars = max_items, max_chars
        self._http = httpx.AsyncClient(transport=transport, timeout=timeout,
                                       follow_redirects=False)

    async def aclose(self) -> None:
        await self._http.aclose()

    def prepare(self, ep: EndpointSpec, path_args: dict[str, Any], query: dict | None,
                body: Any) -> PreparedRequest:
        path = ep.path
        for name in ep.path_params:
            value = str(path_args.get(name, ""))
            if value in ("", ".", ".."):
                raise ToolError("invalid_arguments", f"{name} must be a real id",
                                endpoint=f"{ep.method} {ep.path}")
            path = path.replace("{" + name + "}", quote(value, safe=""))
        url = self._spec.base_url + path
        if query:
            url += "?" + urlencode(query, doseq=True)
        headers = {"accept": "application/json", **self._spec.static_headers,
                   **{k.lower(): v for k, v in self._session.headers.items()}}
        if self._session.cookies:
            headers["cookie"] = "; ".join(f"{k}={v}" for k, v in self._session.cookies.items())
        content = None
        if body is not None:
            is_form = ep.request_content_type == FORM
            # Some apps tell formats apart by type, such as application/json-patch+json.
            headers["content-type"] = ep.request_content_type or "application/json"
            content = (urlencode(body, doseq=True) if is_form else json.dumps(body)).encode()
        return PreparedRequest(f"{ep.method} {ep.path}", ep.method, url, headers, body, content)

    async def fetch(self, request: PreparedRequest) -> httpx.Response:
        return await self._http.request(request.method, request.url, headers=request.headers,
                                        content=request.content)

    async def send(self, request: PreparedRequest) -> dict:
        """The shaped response, or ToolError."""
        try:
            response = await self.fetch(request)
        except httpx.HTTPError as e:
            raise ToolError("unreachable", "The app did not answer. If this was a write, check "
                            "whether it took effect before retrying.",
                            endpoint=request.endpoint, details=type(e).__name__) from None
        try:
            data = redact(response.json())
        except ValueError:
            data = None
        if failure := classify_error(response):
            details = _drop_empty(data) if isinstance(data, dict) else None
            raise ToolError(*failure, endpoint=request.endpoint,
                            status_code=response.status_code, details=details)
        return {"status_code": response.status_code, **self._fit(data)}

    def _fit(self, data: Any) -> dict:
        """Drop empty fields and shorten the main list so results stay readable."""
        total = None
        if isinstance(data, dict):
            page = (data.get("meta") or {}).get("pagination") or {}
            total = page.get("total") if isinstance(page, dict) else None
        data = _drop_empty(data)
        key = next((k for k, v in data.items() if isinstance(v, list)), None) \
            if isinstance(data, dict) else None
        items = data if isinstance(data, list) else data[key] if key else None
        if items is None:
            return {"data": data}
        kept, size = [], 0
        for item in items[:self._max_items]:
            size += len(json.dumps(item))
            if kept and size > self._max_chars:
                break
            kept.append(item)
        total = total if isinstance(total, int) and key == "data" else len(items)
        out: dict[str, Any] = {"data": {**data, key: kept} if key else kept}
        if len(kept) < total:
            out["truncated"] = [{"path": key or "", "returned_count": len(kept),
                                 "total_count": total}]
        return out
