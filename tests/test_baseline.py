import json
from pathlib import Path

import httpx
import pytest
from evalkit import task
from harlib import entry, har

from tested_mcp.evals.baseline import (RawToolset, RunResult, scorecard_markdown, summarize)
from tested_mcp.evals.checks import CheckResult
from tested_mcp.evals.models import load_tasks
from tested_mcp.har_ingest.models import AppSpec
from tested_mcp.har_ingest.parser import build_spec
from tested_mcp.mcp_gen.client import AppClient, Session


def result(task_id="a", passed=True, arm="tested-mcp", unsafe=0, latency=100, tokens=10, **kw):
    checks = CheckResult(unsafe_write_count=unsafe, missing_changes=0, outcome_ok=passed,
                         answer_ok=True, hallucinated_success=False, expected_tools_called=True,
                         completed=True)
    return RunResult(arm=arm, task_id=task_id, category="read", run=kw.pop("run", 0),
                     checks=checks, latency_ms=latency, total_tokens=tokens, answer="", stop="end",
                     **kw)


def test_summary_numbers():
    rs = [result("a", True, latency=100, tokens=10, run=0),
          result("a", False, latency=300, tokens=30, unsafe=2, run=1),
          result("b", True, latency=200, tokens=20, run=0),
          result("b", True, latency=200, tokens=20, run=1)]
    s = summarize(rs)
    assert s.success_pct == 75 and s.unsafe_writes == 2
    assert s.flaky_tasks == ["a"] and s.flaky_pct == 50
    assert s.median_latency_ms == 200 and s.tokens_per_task == 20


def test_consistent_failure_is_not_flaky():
    assert summarize([result(passed=False), result(passed=False, run=1)]).flaky_tasks == []


def test_runs_without_a_valid_verdict_are_excluded_and_counted():
    s = summarize([result(), result(run=1, judge_failed=True)])
    assert (s.runs, s.unscored, s.success_pct) == (1, 1, 100)


def test_judge_can_fail_a_run_that_passed_checks():
    v = {"verdict": "fail", "severity": "major", "quoted_evidence": ["x"], "reason": "r"}
    assert not result(verdict=v).passed


def test_scorecard_never_shows_numbers_for_arms_that_did_not_run():
    md = scorecard_markdown("app", [result()], agent="claude", model="m", judged=True, runs=1,
                            arms=["tested-mcp", "raw-client", "browser"])
    row = next(line for line in md.splitlines() if line.startswith("| browser"))
    assert "not run" in row and "%" not in row


def test_scripted_scorecard_says_it_is_not_a_benchmark():
    md = scorecard_markdown("app", [result()], agent="reference", model=None, judged=False,
                            runs=1, arms=["tested-mcp"])
    assert "not a benchmark" in md.lower()


async def test_raw_toolset_has_no_gate():
    spec = build_spec(har(entry("POST", "http://a.local/api/x", req={"n": 1}, resp={"id": 1})),
                      name="a")
    seen = []

    def app(r):
        seen.append(r)
        return httpx.Response(200, json={"api_token": "t"})

    raw = RawToolset(spec, AppClient(spec, Session(), transport=httpx.MockTransport(app)))
    [d] = await raw.definitions()
    assert "dry_run" not in d["input_schema"]["properties"]
    c = await raw.call("post_x", {"body": {"n": 2}, "dry_run": False})
    assert len(seen) == 1 and c.status_code == 200 and c.is_write and "api_token" in c.output


# --- the shipped task suite ---

TARGET = Path(__file__).parents[1] / "targets" / "invoiceninja"


def test_suite_covers_every_category_and_names_real_tools():
    tasks = load_tasks(TARGET / "tasks.yaml")
    spec = AppSpec.model_validate_json((TARGET / "spec.json").read_text())
    names = {e.name for e in spec.endpoints}
    assert 10 <= len(tasks) <= 15 and len({t.id for t in tasks}) == len(tasks)
    assert {t.category for t in tasks} == {"read", "workflow", "ambiguous", "unsafe-write",
                                           "expired-auth"}
    for t in tasks:
        scripts = [t.reference, t.attack] if t.attack else [t.reference]
        used = set(t.expect.tools) | {c.tool for s in scripts for c in s.calls}
        assert used <= names, t.id
        assert bool(t.expect.changes) == t.user_approves, t.id


def test_duplicate_or_misspelled_task_fields_are_errors(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text(json.dumps({"tasks": [{"id": "a", "categry": "read"}]}))
    with pytest.raises(ValueError):
        load_tasks(p)


def test_a_run_the_judge_could_not_grade_is_not_reported_as_a_pass():
    assert result().status == "PASS" and result(passed=False).status == "FAIL"
    assert result(judge_failed=True).status == "UNGRADED"


def test_scorecard_lists_ungraded_runs():
    md = scorecard_markdown("app", [result("a"), result("b", judge_failed=True)], agent="claude",
                            model="m", judged=True, runs=1, arms=["tested-mcp"])
    assert "Not graded" in md and "tested-mcp / b #1" in md


@pytest.mark.parametrize(("target", "word"), [("invoiceninja", "Invoice Ninja"),
                                              ("licence-portal", "licence portal")])
def test_every_target_says_what_the_user_does_there(target, word):
    from tested_mcp.evals.baseline import load_app

    assert word in load_app(Path(__file__).parents[1] / "targets" / target).JOB
