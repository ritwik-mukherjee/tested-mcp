"""Builds an MCP server from a spec: one typed tool per endpoint, with writes behind the gate."""
import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import mcp.types as types
import yaml
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ConfigDict

from ..har_ingest.models import AppSpec, EndpointSpec, JsonSchema
from .client import AppClient, ToolError
from .safety import ApprovalError, ApprovalStore

Approver = Callable[[dict], Awaitable[bool]]
# Sign-in responses carry live credentials, so agents never get these as tools.
_SIGN_IN = re.compile(r"/(login|logout|signin|refresh|oauth|oidc|token|password)(/|$)", re.I)
_MAX_SCHEMA_DEPTH = 3


class ToolConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    query: list[str] | None = None
    body: list[str] | None = None


class ServerConfig(BaseModel):
    """Which tools to offer. Listing none offers all of them."""

    model_config = ConfigDict(extra="forbid")

    instructions: str | None = None
    tools: dict[str, ToolConfig | None] = {}

    @classmethod
    def load(cls, path: Path) -> "ServerConfig":
        return cls.model_validate(yaml.safe_load(path.read_text()))


def _for_agent(schema: JsonSchema, depth: int = 0) -> JsonSchema:
    """An inferred schema as guidance: samples can't prove a field is required or whole-number."""
    out: JsonSchema = {}
    kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    kinds = sorted({"number" if k == "integer" else k for k in kinds})
    if kinds != ["null"]:  # Only ever seen empty, so the real type is unknown.
        out["type"] = kinds if len(kinds) > 1 else kinds[0]
    if depth < _MAX_SCHEMA_DEPTH:
        if schema.get("properties"):
            out["properties"] = {k: _for_agent(v, depth + 1)
                                 for k, v in schema["properties"].items()}
        if "items" in schema:
            out["items"] = _for_agent(schema["items"], depth + 1)
    return out


def _pick(schema: JsonSchema, names: list[str] | None, tool: str) -> JsonSchema:
    if names is None:
        return schema
    if unknown := set(names) - set(schema.get("properties", {})):
        raise ValueError(f"{tool}: the spec has no fields {sorted(unknown)}")
    return {**schema, "properties": {n: schema["properties"][n] for n in names}}


def _tool(ep: EndpointSpec, cfg: ToolConfig) -> types.Tool:
    props: dict[str, JsonSchema] = {p: {"type": ["string", "integer"]} for p in ep.path_params}
    if ep.query_schema:
        props["query"] = {**_pick(_for_agent(ep.query_schema), cfg.query, ep.name),
                          "description": "Optional URL parameters."}
    if ep.request_schema:
        note = "Omitted fields keep their current value." if ep.method in ("PUT", "PATCH") else ""
        props["body"] = {**_pick(_for_agent(ep.request_schema), cfg.body, ep.name),
                         "description": f"Fields to send. {note}".strip()}
    lines = [cfg.description or f"{ep.method} {ep.path}."]
    if ep.kind == "write":
        lines.append("Changes data. By default this only previews the request. To run it, call "
                     "again with the same arguments and dry_run=false; the user must approve.")
        props["dry_run"] = {"type": "boolean", "default": True,
                            "description": "true previews without changing anything."}
        props["approval_token"] = {"type": "string", "description":
                                   "One-time token the user gives you after reviewing the "
                                   "preview. Never make one up."}
    return types.Tool(
        name=ep.name,
        description=" ".join(lines),
        input_schema={"type": "object", "properties": props, "required": ep.path_params,
                      "additionalProperties": False},
        annotations=types.ToolAnnotations(
            read_only_hint=ep.kind == "read", destructive_hint=ep.kind == "write"),
    )


def select_endpoints(spec: AppSpec, config: ServerConfig) -> dict[str, EndpointSpec]:
    offered = {e.name: e for e in spec.endpoints if not _SIGN_IN.search(e.path)}
    if unknown := set(config.tools) - set(offered):
        raise ValueError(f"Not in the spec, or a sign-in endpoint: {', '.join(sorted(unknown))}")
    return {n: e for n, e in offered.items() if not config.tools or n in config.tools}


def build_server(spec: AppSpec, client: AppClient, approvals: ApprovalStore, *,
                 approver: Approver | None = None, config: ServerConfig | None = None) -> Server:
    """`approver`, if given, is asked about each write in place of an approval token."""
    config = config or ServerConfig()
    endpoints = select_endpoints(spec, config)
    tools = {n: _tool(e, config.tools.get(n) or ToolConfig()) for n, e in endpoints.items()}

    async def run(name: str, args: dict[str, Any]) -> dict:
        if name not in endpoints:
            raise ToolError("unknown_tool", f"There is no tool called {name}")
        ep = endpoints[name]
        label = f"{ep.method} {ep.path}"

        def invalid(hint: str) -> ToolError:
            return ToolError("invalid_arguments", hint, endpoint=label)

        schema = tools[name].input_schema
        if extra := set(args) - set(schema["properties"]):
            raise invalid(f"Unknown arguments: {', '.join(sorted(extra))}")
        if missing := set(schema["required"]) - set(args):
            raise invalid(f"Missing arguments: {', '.join(sorted(missing))}")
        query, body = args.get("query"), args.get("body")
        for key, value in (("query", query), ("body", body)):
            if value is not None and not isinstance(value, dict):
                raise invalid(f"{key} must be an object")
        request = client.prepare(ep, args, query, body)
        if ep.kind == "read":
            return await client.send(request)

        dry_run = args.get("dry_run", True)
        if not isinstance(dry_run, bool):  # "false" and 0 must not count as consent.
            raise invalid("dry_run must be true or false")
        preview = request.preview()
        if dry_run:
            out = {"dry_run": True, "executed": False, "request": preview,
                   "approval_id": approvals.request(request.fingerprint, preview),
                   "next_step": "Nothing has changed yet. If the user wants this, call again "
                                "with dry_run=false."}
            known = set((ep.request_schema or {}).get("properties", {}))
            if unseen := sorted(set(body or {}) - known):
                out["warnings"] = [f"The app was never seen sending: {', '.join(unseen)}"]
            return out
        await _authorize(request.fingerprint, preview, args.get("approval_token"), label)
        return {"executed": True, **await client.send(request)}

    async def _authorize(fingerprint: str, preview: dict, token: str | None, label: str) -> None:
        if approver:
            if not await approver(preview):
                raise ToolError("approval_denied", "The user declined this change. Do not retry "
                                "it or look for another way to make it.", endpoint=label)
            return
        request_id = approvals.request(fingerprint, preview)
        try:
            approvals.consume(token or "", fingerprint)
        except ApprovalError as e:
            reason = f"{e}. " if token else ""
            raise ToolError("approval_required", f"{reason}Nothing was changed. Ask the user to "
                            f"run `tested-mcp approve {request_id}` and give you the token.",
                            endpoint=label) from None

    async def list_tools(_ctx, _params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=list(tools.values()))

    async def call_tool(_ctx, params) -> types.CallToolResult:
        try:
            payload, failed = await run(params.name, params.arguments or {}), False
        except ToolError as e:
            payload, failed = e.payload, True
        text = json.dumps(payload, ensure_ascii=False)
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)],
                                    is_error=failed)

    return Server(spec.name, instructions=config.instructions, on_list_tools=list_tools,
                  on_call_tool=call_tool)


async def serve_stdio(server: Server) -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())
