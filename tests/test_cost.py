"""Cost of Claude runs, worked out from the token counts the API reports."""
import pytest
from evalkit import FakeClaude, FakeTools, message, task, text, trace, use
from test_baseline import result

from tested_mcp.evals.baseline import cost_line, scorecard_markdown
from tested_mcp.evals.judge import Judge, Verdict
from tested_mcp.evals.runner import ClaudeAgent

OPUS = "claude-opus-5-6"
# One fake message: 10 input, 5 output and 100 cache-read tokens at $4, $20 and $0.20 per million.
ONE_MESSAGE = 160e-6


async def test_agent_adds_up_the_cost_of_every_turn():
    claude = FakeClaude(message(use("look", {}), stop="tool_use"), message(text("OUTCOME: done")))
    t = await ClaudeAgent(claude, model=OPUS).run(task(), FakeTools())
    assert t.cost_usd == pytest.approx(2 * ONE_MESSAGE)


async def test_cost_is_unknown_rather_than_zero_for_a_model_without_a_price():
    t = await ClaudeAgent(FakeClaude(message(text("x"))), model="other").run(task(), FakeTools())
    assert t.cost_usd is None


async def test_judge_cost_includes_rejected_verdicts():
    def reply(quote):
        m = message(text("{}"))
        object.__setattr__(m, "parsed_output", Verdict(
            verdict="pass", severity="none", quoted_evidence=[quote], reason="r"))
        return m
    judge = Judge(FakeClaude(reply("made up"), reply("ok")), model=OPUS)
    assert await judge.grade(task(), trace(answer="ok"), [])
    assert judge.cost_usd == pytest.approx(2 * ONE_MESSAGE)


def test_cost_line_splits_agent_and_judge_and_counts_unscored_runs():
    line = cost_line([result(cost_usd=0.10, judge_cost_usd=0.02),
                      result(run=1, cost_usd=0.30, judge_cost_usd=0.03, judge_failed=True)])
    assert line == "Cost: $0.45 (agent $0.40, judge $0.05)."


def test_no_cost_is_shown_when_any_run_has_an_unknown_cost():
    assert cost_line([result(cost_usd=0.10), result(run=1)]) is None


def test_scorecard_shows_cost():
    md = scorecard_markdown("app", [result(cost_usd=0.10, judge_cost_usd=0.02)], agent="claude",
                            model=OPUS, judged=True, runs=1, arms=["tested-mcp"])
    assert "Cost: $0.12" in md
