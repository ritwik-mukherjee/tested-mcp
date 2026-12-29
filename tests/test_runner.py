import json

import anthropic
import httpx2
import pytest
from evalkit import FakeClaude, FakeTools, message, task, text, tool_call, use

from tested_mcp.evals.runner import AgentUnavailable, ClaudeAgent, ScriptedAgent, parse_outcome


def agent(*responses, **kw):
    claude = FakeClaude(*responses)
    return ClaudeAgent(claude, model="m", **kw), claude


async def test_loop_runs_tools_and_totals_usage():
    a, claude = agent(message(use("look", {"q": 1}), stop="tool_use"),
                      message(text("It is 7.\nOUTCOME: done")))
    t = await a.run(task(), FakeTools())
    assert (t.answer, t.outcome) == ("It is 7.", "done")
    assert t.calls[0].args == {"q": 1}
    assert t.total_tokens == 230 and t.latency_ms >= 0
    result = claude.requests[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "u1" and '"id": 7' in result["content"]


async def test_history_is_append_only():
    a, claude = agent(message(use("look", {}), stop="tool_use"), message(text("OUTCOME: done")))
    await a.run(task(), FakeTools())
    first, second = (r["messages"] for r in claude.requests)
    assert second[:len(first)] == first


async def test_parallel_tool_results_go_back_in_one_message():
    a, claude = agent(message(use("look", {}, "a"), use("look", {}, "b"), stop="tool_use"),
                      message(text("OUTCOME: done")))
    await a.run(task(), FakeTools())
    ids = [b["tool_use_id"] for b in claude.requests[1]["messages"][-1]["content"]]
    assert ids == ["a", "b"]


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
async def test_abnormal_stop_is_recorded_and_runs_no_tools(stop):
    a, _ = agent(message(use("look", {}), stop=stop))
    tools = FakeTools()
    t = await a.run(task(), tools)
    assert t.stop == stop and t.outcome is None and not tools.calls


async def test_turn_limit():
    a, _ = agent(*[message(use("look", {}), stop="tool_use")] * 3, max_turns=3)
    assert (await a.run(task(), FakeTools())).stop == "turn_limit"


async def test_missing_credentials_abort_instead_of_scoring_zero():
    r = httpx2.Response(401, request=httpx2.Request("POST", "http://x"))
    a, _ = agent(anthropic.AuthenticationError("no", response=r, body=None))
    with pytest.raises(AgentUnavailable):
        await a.run(task(), FakeTools())


@pytest.mark.parametrize("line,outcome", [
    ("OUTCOME: done", "done"), ("**OUTCOME: needs_input**", "needs_input"),
    ("outcome: failed.", "failed"), ("OUTCOME: great", None), ("done", None)])
def test_parse_outcome(line, outcome):
    assert parse_outcome(f"Text\n{line}") == ("Text" if outcome else f"Text\n{line}", outcome)


REF = {"calls": [{"tool": "list", "args": {}},
                 {"tool": "edit", "args": {"id": "$Big Co", "ids": ["$Big Co"], "dry_run": False}}],
       "answer": "Changed."}


async def test_script_fills_in_ids_from_earlier_results():
    found = json.dumps({"data": [{"id": "z9", "name": "Big Co"}]})
    tools = FakeTools(lambda n, a: tool_call(name=n, args=a, output=found))
    t = await ScriptedAgent("reference").run(task(reference=REF), tools)
    assert tools.calls[1] == ("edit", {"id": "z9", "ids": ["z9"], "dry_run": False})
    assert (t.answer, t.outcome, t.total_tokens) == ("Changed.", "done", 0)


async def test_script_with_an_unknown_name_fails_loudly():
    with pytest.raises(ValueError, match="Big Co"):
        await ScriptedAgent("reference").run(task(reference=REF), FakeTools())


async def test_system_prompt_can_be_replaced_for_another_app():
    a, claude = agent(message(text("OUTCOME: done")), system="You help with a licence portal.")
    await a.run(task(), FakeTools())
    assert claude.requests[0]["system"] == "You help with a licence portal."


def test_each_app_gets_a_system_prompt_about_itself():
    from tested_mcp.evals.runner import SYSTEM, system_for

    # The benchmark was run with this exact text, so it must not drift.
    assert SYSTEM == system_for("run their company's Invoice Ninja account")
    assert SYSTEM.startswith("You help the user run their company's Invoice Ninja account, using "
                             "only the tools you have. The user can't answer questions")
    portal = system_for("use their account on a licence portal")
    assert "licence portal" in portal and "Invoice Ninja" not in portal
    assert portal.endswith("OUTCOME: failed - you could not do it")
    assert "Invoice Ninja" not in system_for(None)


async def test_script_knows_records_by_title_and_when_they_changed():
    tools = FakeTools(lambda n, a: tool_call(name=n, args=a, output=json.dumps(
        {"posts": [{"id": "p1", "title": "Soup", "updated_at": "2026-12-29T00:00:00.000Z"}]})))
    script = {"calls": [{"tool": "look"}, {"tool": "edit", "args": {
        "id": "$Soup", "body": [{"updated_at": "$Soup.updated_at"}]}}], "answer": "ok"}
    await ScriptedAgent("reference").run(task(reference=script), tools)
    assert tools.calls[1] == ("edit", {"id": "p1", "body": [
        {"updated_at": "2026-12-29T00:00:00.000Z"}]})
