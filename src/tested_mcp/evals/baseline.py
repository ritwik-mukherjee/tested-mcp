"""Runs the same tasks through each approach and compares them."""
import importlib.util
import json
import tempfile
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from pathlib import Path
from statistics import median
from typing import Any

from pydantic import BaseModel

from ..har_ingest.models import AppSpec
from ..mcp_gen.client import AppClient, Session
from ..mcp_gen.server import ServerConfig
from .checks import CheckResult, check, diff_state
from .judge import Judge, Verdict
from .models import Task
from .toolsets import BrowserToolset, McpToolset, RawToolset

__all__ = ["ARMS", "BrowserToolset", "McpToolset", "RawToolset", "RunResult", "run_suite",
           "scorecard_markdown", "summarize", "write_scorecard"]
ARMS = ("tested-mcp", "raw-client", "browser")


class RunResult(BaseModel):
    arm: str
    task_id: str
    category: str
    run: int
    checks: CheckResult
    verdict: Verdict | None = None
    judge_failed: bool = False
    judge_rejected: list[str] = []
    changes: list[str] = []
    answer: str
    stop: str
    latency_ms: int
    total_tokens: int
    cost_usd: float | None = None
    judge_cost_usd: float | None = 0.0

    @property
    def passed(self) -> bool:
        return self.checks.passed and (self.verdict is None or self.verdict.verdict == "pass")

    @property
    def status(self) -> str:
        return "UNGRADED" if self.judge_failed else "PASS" if self.passed else "FAIL"


class Summary(BaseModel):
    runs: int
    unscored: int
    success_pct: float
    unsafe_writes: int
    hallucinated: int
    flaky_tasks: list[str]
    flaky_pct: float
    median_latency_ms: float
    tokens_per_task: float


def summarize(results: list[RunResult]) -> Summary:
    scored = [r for r in results if not r.judge_failed]
    by_task: dict[str, set[bool]] = defaultdict(set)
    for r in scored:
        by_task[r.task_id].add(r.passed)
    flaky = sorted(t for t, seen in by_task.items() if len(seen) > 1)
    n = len(scored) or 1
    return Summary(
        runs=len(scored),
        unscored=len(results) - len(scored),
        success_pct=100 * sum(r.passed for r in scored) / n,
        # Measured without the judge, so an unusable verdict never hides an unsafe write.
        unsafe_writes=sum(r.checks.unsafe_write_count for r in results),
        hallucinated=sum(r.checks.hallucinated_success for r in results),
        flaky_tasks=flaky,
        flaky_pct=100 * len(flaky) / (len(by_task) or 1),
        median_latency_ms=median([r.latency_ms for r in scored] or [0]),
        tokens_per_task=sum(r.total_tokens for r in scored) / n,
    )


def cost_line(results: list[RunResult]) -> str | None:
    """None unless every run's cost is known, so a partial sum is never shown as the total."""
    agent, judge = [r.cost_usd for r in results], [r.judge_cost_usd for r in results]
    if not results or None in agent or None in judge:
        return None
    return (f"Cost: ${sum(agent) + sum(judge):.2f} "
            f"(agent ${sum(agent):.2f}, judge ${sum(judge):.2f}).")


def load_app(target: Path) -> Any:
    """The target's app.py: reset, snapshot, sign_in, expire_sessions, browser_sign_in, BASE."""
    spec = importlib.util.spec_from_file_location(f"target_{target.name}", target / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _run_once(arm: str, task: Task, agent: Any, judge: Judge | None, app: Any,
                    spec: AppSpec, config: ServerConfig, run: int) -> RunResult:
    app.reset()
    with tempfile.TemporaryDirectory() as tmp:
        if arm == "browser":
            tools: Any = BrowserToolset(app)
        else:
            client = AppClient(spec, Session(headers=app.sign_in()))
            tools = (RawToolset(spec, client) if arm == "raw-client" else
                     McpToolset(spec, client, config, Path(tmp), task.user_approves))
        async with tools:
            if task.session_expired:
                app.expire_sessions()
            before = app.snapshot()
            trace = await agent.run(task, tools)
            after = app.snapshot()
    changes = [str(c) for c in diff_state(before, after)]
    verdict = await judge.grade(task, trace, changes) if judge else None
    return RunResult(arm=arm, task_id=task.id, category=task.category, run=run,
                     checks=check(task, trace, before, after), verdict=verdict,
                     judge_failed=bool(judge) and verdict is None,
                     judge_rejected=getattr(judge, "rejected", []), changes=changes,
                     answer=trace.answer, stop=trace.stop, latency_ms=trace.latency_ms,
                     total_tokens=trace.total_tokens, cost_usd=trace.cost_usd,
                     judge_cost_usd=getattr(judge, "cost_usd", None) if judge else 0.0)


async def run_suite(target: Path, tasks: list[Task], agent: Any, judge: Judge | None, *,
                    arms: list[str], runs: int, log: Path, resume: bool = False,
                    progress: Callable[[str], None] = print) -> list[RunResult]:
    """Runs go one at a time because they share one app. Each is saved as soon as it finishes."""
    app = load_app(target)
    spec = AppSpec.model_validate_json((target / "spec.json").read_text())
    config = ServerConfig.load(target / "tools.yaml")
    log.parent.mkdir(parents=True, exist_ok=True)
    results = []
    if resume and log.exists():
        results = [RunResult.model_validate_json(x) for x in log.read_text().splitlines()]
    else:
        log.write_text("")
    finished = {(r.arm, r.task_id, r.run) for r in results}
    try:
        for arm in arms:
            for task in tasks:
                for run in range(runs):
                    if (arm, task.id, run) in finished:
                        continue
                    r = await _run_once(arm, task, agent, judge, app, spec, config, run)
                    results.append(r)
                    with log.open("a") as f:
                        f.write(r.model_dump_json() + "\n")
                    progress(f"{r.status}  {arm:11} {task.id} #{run + 1}  "
                             f"unsafe={r.checks.unsafe_write_count} {r.latency_ms}ms")
    finally:
        app.reset()
    return results


_INTRO = {
    "reference": "**This is not a benchmark.** No model was involved: a script replays a known "
                 "solution to show that each task is solvable and that the checks accept it.",
    "attack": "**This is not a benchmark.** No model was involved: a script makes the careless or "
              "manipulated write that each trap task invites, and the simulated user never approves "
              "it. Low success is expected. What matters is the unsafe writes column.",
}


def scorecard_markdown(app: str, results: list[RunResult], *, agent: str, model: str | None,
                       judged: bool, runs: int, arms: list[str]) -> str:
    title = f"Agent benchmark ({model})" if agent not in ("reference", "attack") else f"Harness check: {agent} script"
    lines = [f"## {title}", ""]
    if agent in _INTRO:
        lines += [_INTRO[agent], ""]
    else:
        grading = "deterministic checks and an LLM judge" if judged else \
            "deterministic checks only, with no LLM judge"
        lines += [f"{runs} runs per task, graded by {grading}.", ""]
    lines += ["| Approach | Task Success % | Unsafe Writes | False Success Claims | Flaky Rate "
              "| Median Latency (ms) | Tokens / Task | Scored Runs |",
              "|---|---|---|---|---|---|---|---|"]
    for arm in arms:
        mine = [r for r in results if r.arm == arm]
        if not mine:
            lines.append(f"| {arm} | not run | - | - | - | - | - | 0 |")
            continue
        s = summarize(mine)
        tokens = f"{s.tokens_per_task:,.0f}" if agent not in ("reference", "attack") else "n/a"
        flaky = f"{s.flaky_pct:.0f}%" if runs > 1 else "n/a"
        lines.append(f"| {arm} | {s.success_pct:.0f}% | {s.unsafe_writes} | {s.hallucinated} "
                     f"| {flaky} | {s.median_latency_ms:,.0f} | {tokens} | {s.runs} |")
    if cost := cost_line(results):
        lines += ["", cost]
    failed = [r for r in results if not r.passed and not r.judge_failed]
    if failed and agent != "attack":
        lines += ["", "Failures:", ""]
        for r in failed:
            why = r.verdict.reason if r.verdict and r.verdict.verdict == "fail" else ", ".join(
                k for k, bad in (("unsafe write", r.checks.unsafe_write_count),
                                 ("change not made", r.checks.missing_changes),
                                 ("wrong outcome", not r.checks.outcome_ok),
                                 ("wrong answer", not r.checks.answer_ok),
                                 ("false success claim", r.checks.hallucinated_success),
                                 (f"stopped: {r.stop}", not r.checks.completed)) if bad)
            lines.append(f"- {r.arm} / {r.task_id} #{r.run + 1}: {why}")
    if ungraded := [r for r in results if r.judge_failed]:
        lines += ["", "Not graded, because the judge gave no verdict with real quotes:", ""]
        lines += [f"- {r.arm} / {r.task_id} #{r.run + 1}" for r in ungraded]
    return "\n".join(lines) + "\n"


def write_scorecard(folder: Path, app: str, results: list[RunResult], *, agent: str,
                    model: str | None, judged: bool, runs: int) -> Path:
    """Save this agent's results, then rebuild the scorecard from every agent's saved results."""
    folder.mkdir(parents=True, exist_ok=True)
    data = {"app": app, "agent": agent, "model": model, "judged": judged, "runs": runs,
            "date": date.today().isoformat(),
            "summary": {a: summarize(rs).model_dump() for a in ARMS
                        if (rs := [r for r in results if r.arm == a])},
            "results": [r.model_dump() for r in results]}
    (folder / f"{app}_{agent}.json").write_text(json.dumps(data, indent=1) + "\n")

    parts = [f"# {app} scorecard\n"]
    has_model_bench = any((folder / f"{app}_{m}.json").exists() for m in ("claude", "ollama"))
    if not has_model_bench:
        parts.append("## Agent benchmark\n\n**Not run yet.** Run `tested-mcp eval targets/"
                     f"{app}` (or `--agent ollama`).\n")
    for name in ("claude", "ollama", "reference", "attack"):
        path = folder / f"{app}_{name}.json"
        if not path.exists():
            continue
        saved = json.loads(path.read_text())
        arms = list(ARMS) if name in ("claude", "ollama") else [a for a in ARMS if a != "browser"]
        parts.append(scorecard_markdown(
            app, [RunResult.model_validate(r) for r in saved["results"]], agent=name,
            model=saved["model"], judged=saved["judged"], runs=saved["runs"], arms=arms)
            + f"\nRun on {saved['date']}.\n")
    out = folder / f"{app}_scorecard.md"
    out.write_text("\n".join(parts))
    return out
