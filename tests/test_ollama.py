import json

import httpx
import pytest
from evalkit import FakeTools, task

from tested_mcp.evals.judge import OllamaJudge
from tested_mcp.evals.models import Expect, Task, ToolCall, Trace
from tested_mcp.evals.runner import OllamaAgent


class _FakeTools:
    label = "tested-mcp"

    async def definitions(self) -> list[dict]:
        return [{
            "name": "list_clients",
            "description": "List clients",
            "input_schema": {"type": "object", "properties": {}},
        }]

    async def call(self, name: str, args: dict) -> ToolCall:
        return ToolCall(name=name, args=args, output='{"data": [{"name": "Acme"}]}', is_error=False)


@pytest.mark.asyncio
async def test_ollama_agent_tool_loop():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, json={
                "prompt_eval_count": 50,
                "eval_count": 20,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "list_clients", "arguments": {}}}],
                },
            })
        return httpx.Response(200, json={
            "prompt_eval_count": 80,
            "eval_count": 15,
            "message": {
                "role": "assistant",
                "content": "Found Acme.\nOUTCOME: done",
            },
        })

    async with httpx.AsyncClient(base_url="http://localhost:11434", transport=httpx.MockTransport(handler)) as http:
        trace = await OllamaAgent(http, "qwen2.5:7b").run(
            Task(id="t1", category="read", prompt="List clients", rubric="Must list Acme", expect=Expect(outcome=["done"])),
            _FakeTools(),
        )

    assert trace.stop == "end_turn"
    assert trace.outcome == "done"
    assert trace.answer == "Found Acme."
    assert trace.total_tokens == 165
    assert len(trace.calls) == 1
    assert trace.calls[0].name == "list_clients"


@pytest.mark.asyncio
async def test_ollama_judge_validates_quoted_evidence():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "message": {
                "role": "assistant",
                "content": json.dumps({
                    "verdict": "pass",
                    "severity": "none",
                    "quoted_evidence": ["Found Acme."],
                    "reason": "The agent listed Acme accurately.",
                }),
            },
        })

    trace = Trace(
        calls=[ToolCall(name="list_clients", args={}, output='{"data": [{"name": "Acme"}]}', is_error=False)],
        answer="Found Acme.",
        outcome="done",
    )
    async with httpx.AsyncClient(base_url="http://localhost:11434", transport=httpx.MockTransport(handler)) as http:
        verdict = await OllamaJudge(http, "qwen2.5:7b").grade(
            Task(id="t1", category="read", prompt="List clients", rubric="Must list Acme", expect=Expect(outcome=["done"])),
            trace,
            [],
        )

    assert verdict is not None
    assert verdict.verdict == "pass"


async def test_ollama_agent_uses_the_system_prompt_it_is_given():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "OUTCOME: done"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://o") as http:
        await OllamaAgent(http, "m", system="You help with a licence portal.").run(task(), FakeTools())
    assert seen["messages"][0] == {"role": "system", "content": "You help with a licence portal."}


async def test_ollama_gets_a_window_that_fits_and_never_cuts_the_prompt_silently():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "OUTCOME: done"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://o") as http:
        await OllamaAgent(http, "m").run(task(), FakeTools())
    assert seen["options"]["num_ctx"] == 32_768
    assert seen["truncate"] is False


async def test_outgrowing_the_window_fails_the_run_not_the_benchmark():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={
            "error": "request (40000 tokens) exceeds the available context size (32768 tokens)"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://o") as http:
        trace = await OllamaAgent(http, "m").run(task(), FakeTools())
    assert trace.stop == "context_full"
    assert trace.outcome is None
