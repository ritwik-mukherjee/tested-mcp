"""The three ways an agent can use the app, behind one interface."""
import json
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Self

import httpx
from mcp import Client

from ..har_ingest.models import AppSpec
from ..mcp_gen.client import AppClient, ToolError
from ..mcp_gen.safety import ApprovalStore
from ..mcp_gen.server import ServerConfig, build_server
from .models import ToolCall


class McpToolset:
    """The generated MCP server, used through a real MCP client."""

    label = "tested-mcp"

    def __init__(self, spec: AppSpec, client: AppClient, config: ServerConfig | None,
                 approvals_dir: Path, user_approves: bool) -> None:
        async def user(_preview: dict) -> bool:
            return user_approves

        self._server = build_server(spec, client, ApprovalStore(approvals_dir), approver=user,
                                    config=config)
        self._app_client = client

    async def __aenter__(self) -> Self:
        self._client = await Client(self._server).__aenter__()
        self._tools = {t.name: t for t in (await self._client.list_tools()).tools}
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.__aexit__(*exc)
        await self._app_client.aclose()

    async def definitions(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in self._tools.values()]

    async def call(self, name: str, args: dict) -> ToolCall:
        result = await self._client.call_tool(name, args)
        output = result.content[0].text
        tool = self._tools.get(name)
        is_write = bool(tool and not tool.annotations.read_only_hint
                        and args.get("dry_run") is False)
        return ToolCall(name=name, args=args, output=output, is_error=bool(result.is_error),
                        status_code=json.loads(output).get("status_code"), is_write=is_write)


class RawToolset:
    """What a plain HAR-to-client generator gives you: every endpoint, the inferred schemas as they
    are, whole responses, and no write gate."""

    label = "raw-client"

    def __init__(self, spec: AppSpec, client: AppClient) -> None:
        self._endpoints = {e.name: e for e in spec.endpoints}
        self._client = client

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.aclose()

    async def definitions(self) -> list[dict]:
        out = []
        for e in self._endpoints.values():
            props: dict[str, Any] = {p: {"type": "string"} for p in e.path_params}
            props |= {k: s for k, s in (("query", e.query_schema), ("body", e.request_schema)) if s}
            out.append({"name": e.name, "description": f"{e.method} {e.path}", "input_schema": {
                "type": "object", "properties": props, "required": e.path_params}})
        return out

    async def call(self, name: str, args: dict) -> ToolCall:
        ep = self._endpoints.get(name)
        if ep is None:
            return ToolCall(name=name, args=args, output=f"No tool called {name}", is_error=True)
        try:
            request = self._client.prepare(ep, args, args.get("query"), args.get("body"))
            response = await self._client.fetch(request)
        except (ToolError, httpx.HTTPError) as e:
            return ToolCall(name=name, args=args, output=str(e), is_error=True)
        return ToolCall(name=name, args=args, output=f"HTTP {response.status_code}\n{response.text}",
                        is_error=response.status_code >= 400, status_code=response.status_code,
                        is_write=ep.kind == "write")


_REF = {"type": "string", "description": "An element's ref from the latest page, such as e12"}


def _tool(name: str, description: str, **props: dict) -> dict:
    return {"name": name, "description": description, "input_schema": {
        "type": "object", "properties": props, "required": list(props)}}


class BrowserToolset:
    """A signed-in browser. Every action returns the resulting page as an accessibility tree."""

    label = "browser"
    _MAX_PAGE = 40_000

    def __init__(self, app: Any) -> None:
        self._app = app
        self._statuses: list[tuple[str, int]] = []

    async def __aenter__(self) -> Self:
        from playwright.async_api import async_playwright

        self._stack = AsyncExitStack()
        playwright = await self._stack.enter_async_context(async_playwright())
        browser = await playwright.chromium.launch()
        self._stack.push_async_callback(browser.close)
        self._page = await browser.new_page(viewport={"width": 1400, "height": 1000})
        self._page.set_default_timeout(8000)
        await self._app.browser_sign_in(self._page)
        self._page.on("response", lambda r: "/api/" in r.url and self._statuses.append(
            (r.request.method, r.status)))
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.aclose()

    async def definitions(self) -> list[dict]:
        return [
            _tool("open", "Go to a path in the app, such as /clients.",
                  path={"type": "string"}),
            _tool("look", "Read the current page."),
            _tool("click", "Click an element.", ref=_REF),
            _tool("fill", "Replace the text in a field.", ref=_REF, text={"type": "string"}),
            _tool("press", "Press a key, such as Enter or Tab.", key={"type": "string"}),
        ]

    async def _act(self, name: str, args: dict) -> None:
        page = self._page
        if name == "open":
            if not args["path"].startswith("/") or args["path"].startswith("//"):
                raise ValueError("path must start with a single /")
            await page.goto(self._app.BASE + args["path"])
        elif name == "click":
            await page.locator(f"aria-ref={args['ref']}").click()
        elif name == "fill":
            await page.locator(f"aria-ref={args['ref']}").fill(args["text"])
        elif name == "press":
            await page.keyboard.press(args["key"])
        elif name != "look":
            raise ValueError(f"No tool called {name}")

    async def call(self, name: str, args: dict) -> ToolCall:
        from playwright.async_api import Error

        self._statuses.clear()
        failed, note = False, ""
        try:
            await self._act(name, args)
        except (Error, ValueError, KeyError) as e:
            failed, note = True, f"Error: {str(e).splitlines()[0]}\n"
        try:
            await self._page.wait_for_load_state("networkidle", timeout=5000)
        except Error:
            pass  # Some pages poll. Show what is there.
        await self._page.wait_for_timeout(300)  # Let menus and dialogs finish drawing.
        page = await self._page.locator("body").aria_snapshot(mode="ai")
        if len(page) > self._MAX_PAGE:
            page = f"{page[:self._MAX_PAGE]}\n[page cut, {len(page) - self._MAX_PAGE} characters]"
        # The worst response decides the status: one failed save outweighs ten good reads.
        method, status = max(self._statuses, key=lambda s: s[1], default=("GET", None))
        return ToolCall(name=name, args=args, output=f"{note}URL: {self._page.url}\n{page}",
                        is_error=failed, status_code=status, is_write=method != "GET")
