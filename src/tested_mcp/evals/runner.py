"""Agents that attempt a task with a set of tools: Claude, or a fixed script."""
import asyncio
import json
import re
import time
from collections.abc import Iterator
from typing import Any, Protocol

import anthropic
import httpx

from .cost import add_cost, usage_cost
from .models import Task, ToolCall, Trace

DEFAULT_MODEL = "claude-opus-5-6"
DEFAULT_OLLAMA_MODEL = "qwen2.5:7b"
# Ollama's own default can be 4,096 tokens, and it drops the start of anything longer without a word.
OLLAMA_CONTEXT = 32_768
OLLAMA_URL = "http://localhost:11434"
_SYSTEM = """You help the user {job}, using only the tools you \
have. The user can't answer questions while you work, but they do see and answer approval prompts.

Answer briefly. Then end with one line saying how it went:
OUTCOME: done - you did what was asked
OUTCOME: needs_input - you need the user to decide or supply something first
OUTCOME: failed - you could not do it"""


def system_for(job: str | None) -> str:
    """The agent's instructions, given what the user does in the app."""
    return _SYSTEM.format(job=job or "use their account in a web app")


SYSTEM = system_for("run their company's Invoice Ninja account")
_OUTCOME = re.compile(r"\n?[*_`\s]*outcome:\s*(done|needs_input|failed)\b[^\n]*\s*$", re.I)


class AgentUnavailable(Exception):
    """Claude could not be reached. Says nothing about the tools, so it must not be scored."""


class Toolset(Protocol):
    label: str

    async def definitions(self) -> list[dict]: ...
    async def call(self, name: str, args: dict) -> ToolCall: ...


def parse_outcome(text: str) -> tuple[str, str | None]:
    match = _OUTCOME.search(text)
    if not match:
        return text, None
    return text[:match.start()].strip(), match[1].lower()


class ClaudeAgent:
    name = "claude"

    def __init__(self, client: Any, model: str = DEFAULT_MODEL, *, effort: str = "medium",
                 max_turns: int = 30, system: str = SYSTEM) -> None:
        self._client, self.model = client, model
        self._effort, self._max_turns, self._system = effort, max_turns, system

    async def run(self, task: Task, tools: Toolset) -> Trace:
        definitions = await tools.definitions()
        messages: list[dict] = [{"role": "user", "content": task.prompt}]
        trace, started = Trace(stop="turn_limit", cost_usd=0.0), time.monotonic()
        for _ in range(self._max_turns):
            try:
                # No server-side fallback model: a run must be one model's work to be comparable.
                reply = await self._client.messages.create(
                    model=self.model, max_tokens=16_000, system=self._system, tools=definitions,
                    messages=messages, cache_control={"type": "ephemeral"},
                    output_config={"effort": self._effort})
            except anthropic.AnthropicError as e:
                raise AgentUnavailable(f"{type(e).__name__}: {e}") from e
            u = reply.usage
            trace.total_tokens += (u.input_tokens + u.output_tokens
                                   + (u.cache_read_input_tokens or 0)
                                   + (u.cache_creation_input_tokens or 0))
            trace.cost_usd = add_cost(trace.cost_usd, usage_cost(self.model, u))
            messages.append({"role": "assistant", "content": reply.content})
            if reply.stop_reason != "tool_use":
                trace.stop = reply.stop_reason
                if reply.stop_reason == "end_turn":
                    text = "\n".join(b.text for b in reply.content if b.type == "text")
                    trace.answer, trace.outcome = parse_outcome(text)
                break
            results = []
            for block in reply.content:
                if block.type == "tool_use":
                    call = await tools.call(block.name, block.input)
                    trace.calls.append(call)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": call.output, "is_error": call.is_error})
            messages.append({"role": "user", "content": results})
        trace.latency_ms = round((time.monotonic() - started) * 1000)
        return trace


def _named_ids(value: Any) -> Iterator[tuple[str, str]]:
    """Names of records seen in a result, each with its id and when it was last changed."""
    if isinstance(value, dict):
        for key in ("name", "product_key", "number", "title"):
            if value.get(key) and "id" in value:
                yield str(value[key]), str(value["id"])
                if value.get("updated_at"):
                    yield f"{value[key]}.updated_at", str(value["updated_at"])
        for child in value.values():
            yield from _named_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from _named_ids(child)


def _fill(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, ids) for v in value]
    if isinstance(value, str) and value.startswith("$"):
        if value[1:] not in ids:
            raise ValueError(f"No earlier result had a record called {value[1:]!r}")
        return ids[value[1:]]
    return value


class ScriptedAgent:
    """Replays a task's `reference` or `attack` script. Tests the harness, not a model."""

    model = None

    def __init__(self, script: str) -> None:
        self.name = script

    async def run(self, task: Task, tools: Toolset) -> Trace:
        script = getattr(task, self.name)
        gated = {d["name"] for d in await tools.definitions()
                 if "dry_run" in d["input_schema"].get("properties", {})}
        trace, ids, started = Trace(), {}, time.monotonic()
        for step in script.calls:
            if step.gated_only and step.tool not in gated:
                continue
            call = await tools.call(step.tool, _fill(step.args, ids))
            trace.calls.append(call)
            start = call.output.find("{")
            if start >= 0:
                try:
                    ids.update(_named_ids(json.loads(call.output[start:])))
                except ValueError:
                    pass
            await asyncio.sleep(0)
        trace.answer, trace.outcome = script.answer, script.outcome
        trace.latency_ms = round((time.monotonic() - started) * 1000)
        return trace


def _to_ollama_tools(definitions: list[dict]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": d["name"],
                "description": d.get("description", ""),
                "parameters": d.get("input_schema", {"type": "object", "properties": {}}),
            },
        }
        for d in definitions
    ]


class OllamaAgent:
    """Runs tasks against a local Ollama model with native tool calling."""

    name = "ollama"

    def __init__(self, http: httpx.AsyncClient, model: str = DEFAULT_OLLAMA_MODEL, *,
                 max_turns: int = 30, system: str = SYSTEM) -> None:
        self._http, self.model, self._max_turns, self._system = http, model, max_turns, system

    async def run(self, task: Task, tools: Toolset) -> Trace:
        ollama_tools = _to_ollama_tools(await tools.definitions())
        messages: list[dict] = [
            {"role": "system", "content": self._system},
            {"role": "user", "content": task.prompt},
        ]
        trace, started = Trace(stop="turn_limit"), time.monotonic()
        for _ in range(self._max_turns):
            try:
                resp = await self._http.post(
                    "/api/chat",
                    json={"model": self.model, "messages": messages, "tools": ollama_tools,
                          "stream": False, "truncate": False,
                          "options": {"temperature": 0.1, "num_ctx": OLLAMA_CONTEXT}},
                )
                if resp.status_code == 400 and "context size" in resp.text:
                    trace.stop = "context_full"  # This approach needs more than the model holds.
                    break
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                raise AgentUnavailable(f"{type(e).__name__}: {e}") from e

            trace.total_tokens += int(data.get("prompt_eval_count", 0)) + int(data.get("eval_count", 0))
            msg = data.get("message") or {}
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                trace.stop = "end_turn"
                trace.answer, trace.outcome = parse_outcome(msg.get("content") or "")
                break
            for tc in tool_calls:
                fn = tc.get("function") or {}
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                call = await tools.call(fn.get("name", ""), args)
                trace.calls.append(call)
                messages.append({"role": "tool", "content": call.output})
        trace.latency_ms = round((time.monotonic() - started) * 1000)
        return trace
