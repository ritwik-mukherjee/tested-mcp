import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated

import typer
import yaml

from .drift.detector import DriftReport, Probe, diff_har, probe
from .drift.report import to_markdown, write_report
from .har_ingest.models import AppSpec
from .har_ingest.parser import build_spec, lost_bodies
from .har_ingest.scrub import scrub_har
from .mcp_gen.client import AppClient, Session
from .mcp_gen.safety import ApprovalError, ApprovalStore
from .mcp_gen.server import ServerConfig, build_server, serve_stdio

app = typer.Typer(no_args_is_help=True, help="Turn browser traffic into a tested MCP server.")
InFile = Annotated[Path, typer.Argument(exists=True, dir_okay=False)]
ApprovalsDir = Annotated[Path, typer.Option(help="Where pending approvals are kept")]
SessionFile = Annotated[Path | None, typer.Option(
    exists=True, help='JSON file: {"headers": {...}, "cookies": {...}}')]
DEFAULT_APPROVALS = Path.home() / ".tested-mcp" / "approvals"


def _fail(message: str) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(2)


def _load_har(path: Path) -> dict:
    try:
        har = json.loads(path.read_text(encoding="utf-8-sig"))
        har["log"]["entries"]
    except (ValueError, KeyError, TypeError):
        raise _fail(f"{path} is not a valid HAR file") from None
    return har


@app.command()
def ingest(
    har: InFile,
    name: Annotated[str, typer.Option(help="App name")],
    out: Annotated[Path, typer.Option(help="Where to write spec.json")],
    base_url: Annotated[str | None, typer.Option(help="App origin, if not the busiest")] = None,
    overrides: Annotated[Path | None, typer.Option(
        exists=True, help='JSON file such as {"POST /api/search": "read"}')] = None,
) -> None:
    """Build spec.json from a HAR capture."""
    try:
        kinds = json.loads(overrides.read_text()) if overrides else None
        capture = _load_har(har)
        spec = build_spec(capture, name=name, base_url=base_url, overrides=kinds)
    except ValueError as e:
        raise _fail(str(e)) from None
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(spec.model_dump_json(indent=2) + "\n")
    writes = sum(e.kind == "write" for e in spec.endpoints)
    typer.echo(f"{out}: {len(spec.endpoints) - writes} read, {writes} write endpoints "
               f"from {spec.base_url}")
    if lost := lost_bodies(capture):
        typer.echo("Warning: the capture is missing what was sent to these endpoints, so their "
                   f"tools can't be filled in: {', '.join(lost)}", err=True)


@app.command()
def scrub(har: InFile, out: Annotated[Path, typer.Option(help="Where to write it")]) -> None:
    """Write a copy of a HAR with credentials and emails removed."""
    out.write_text(json.dumps(scrub_har(_load_har(har))) + "\n")
    typer.echo(f"Wrote {out}. Check it for other personal data before sharing.")


@app.command()
def serve(
    spec: InFile,
    session: SessionFile = None,
    tools: Annotated[Path | None, typer.Option(exists=True, help="YAML choosing tools")] = None,
    approvals_dir: ApprovalsDir = DEFAULT_APPROVALS,
) -> None:
    """Run the MCP server over stdio."""
    app_spec = AppSpec.model_validate_json(spec.read_text())
    client = AppClient(app_spec, Session.load(app_spec, session))
    try:
        server = build_server(app_spec, client, ApprovalStore(approvals_dir),
                              config=ServerConfig.load(tools) if tools else None)
    except ValueError as e:
        raise _fail(str(e)) from None
    asyncio.run(serve_stdio(server))


def _is_interactive() -> bool:
    return sys.stdin.isatty()


@app.command()
def approve(request_id: str, approvals_dir: ApprovalsDir = DEFAULT_APPROVALS) -> None:
    """Review a write an agent wants to make and, if you agree, get its one-time token."""
    if not _is_interactive():
        raise _fail("approve must be run by a person in a terminal")
    store = ApprovalStore(approvals_dir)
    try:
        typer.echo(json.dumps(store.pending(request_id), indent=2))
        typer.confirm("Allow this exact request, once?", abort=True)
        typer.echo("Give this token to the agent:")
        typer.echo(store.approve(request_id))
    except ApprovalError as e:
        raise _fail(str(e)) from None


@app.command("eval")
def eval_(
    target: Annotated[Path, typer.Argument(exists=True, file_okay=False)],
    agent: Annotated[str, typer.Option(help="claude, ollama, or the scripts reference / attack")] = "claude",
    model: Annotated[str, typer.Option(help="Claude model for the agent and judge")] = "",
    runs: Annotated[int, typer.Option(min=1, help="Runs per task, to find flaky ones")] = 3,
    arm: Annotated[list[str] | None, typer.Option(help="Approach to test; repeatable")] = None,
    task: Annotated[list[str] | None, typer.Option(help="Task id; repeatable")] = None,
    judge: Annotated[bool, typer.Option(help="Also grade with an LLM judge")] = True,
    resume: Annotated[bool, typer.Option(help="Skip runs already in the log")] = False,
    out: Annotated[Path, typer.Option(help="Where scorecards go")] = Path("benchmarks"),
) -> None:
    """Run a target's tasks through each approach and write a scorecard. Resets the target's data."""
    import anthropic
    import httpx

    from .evals.baseline import ARMS, load_app, run_suite, write_scorecard
    from .evals.judge import Judge, OllamaJudge
    from .evals.models import load_tasks
    from .evals.runner import (
        DEFAULT_MODEL,
        DEFAULT_OLLAMA_MODEL,
        OLLAMA_URL,
        AgentUnavailable,
        ClaudeAgent,
        OllamaAgent,
        ScriptedAgent,
        system_for,
    )

    tasks = load_tasks(target / "tasks.yaml")
    if unknown := set(task or []) - {t.id for t in tasks}:
        raise _fail(f"No such task: {', '.join(sorted(unknown))}")
    tasks = [t for t in tasks if not task or t.id in task]
    scripted = agent in ("reference", "attack")
    if not scripted and agent not in ("claude", "ollama"):
        raise _fail("--agent must be claude, ollama, reference or attack")
    arms = arm or [a for a in ARMS if not (scripted and a == "browser")]
    if set(arms) - set(ARMS) or (scripted and "browser" in arms):
        raise _fail(f"--arm must be one of {', '.join(ARMS)}; scripts can't drive the browser")
    if scripted:
        model = ""
    elif agent == "ollama":
        model = model or DEFAULT_OLLAMA_MODEL
    else:
        model = model or DEFAULT_MODEL
    system = system_for(getattr(load_app(target), "JOB", None))
    # Named by model, so --resume can't mix results from two.
    log = out / "runs" / f"{target.name}_{model or agent}.jsonl"

    async def main() -> Path:
        if scripted:
            chosen = [t for t in tasks if getattr(t, agent)]
            results = await run_suite(target, chosen, ScriptedAgent(agent), None, arms=arms,
                                      runs=runs, log=log, resume=resume, progress=typer.echo)
        elif agent == "ollama":
            async with httpx.AsyncClient(base_url=OLLAMA_URL, timeout=300) as http:
                try:
                    tags = (await http.get("/api/tags")).json().get("models", [])
                    names = {m.get("name", "") for m in tags}
                    if model not in names and f"{model}:latest" not in names:
                        raise AgentUnavailable(f"Ollama model {model!r} not pulled (found: {sorted(names)})")
                except AgentUnavailable:
                    raise
                except Exception as e:
                    raise AgentUnavailable(f"{type(e).__name__}: {e}") from e
                results = await run_suite(
                    target, tasks, OllamaAgent(http, model, system=system),
                    OllamaJudge(http, model) if judge else None,
                    arms=arms, runs=runs, log=log, resume=resume, progress=typer.echo)
        else:
            async with anthropic.AsyncAnthropic(max_retries=5) as client:
                try:
                    await client.models.retrieve(model)  # Free, and fails before any app reset.
                except Exception as e:
                    raise AgentUnavailable(f"{type(e).__name__}: {e}") from e
                results = await run_suite(
                    target, tasks, ClaudeAgent(client, model, system=system),
                    Judge(client, model) if judge else None,
                    arms=arms, runs=runs, log=log, resume=resume, progress=typer.echo)
        return write_scorecard(out, target.name, results, agent=agent,
                               model=model or None,
                               judged=judge and not scripted, runs=runs)

    try:
        typer.echo(f"Wrote {asyncio.run(main())}")
    except AgentUnavailable as e:
        if agent == "ollama":
            raise _fail(f"Can't use Ollama ({e}). Check that `ollama serve` is running. Finished "
                        "runs are kept; continue with --resume.") from None
        raise _fail(f"Can't use Claude ({e}). Sign in with `ant auth login` or set "
                    "ANTHROPIC_API_KEY. Finished runs are kept; continue with --resume.") from None


drift_app = typer.Typer(no_args_is_help=True, help="Check an app against its saved spec. Exits 1 "
                        "on breaking drift, 2 if checks could not run.")
app.add_typer(drift_app, name="drift")
ReportDir = Annotated[Path, typer.Option(help="Where drift_report.json and .md go")]


def _finish(report: DriftReport, out: Path) -> None:
    write_report(report, out)
    typer.echo(to_markdown(report))
    raise typer.Exit(report.exit_code)


@drift_app.command("har")
def drift_har(har: InFile, spec: InFile, out: ReportDir = Path(".")) -> None:
    """Compare a fresh HAR capture with the spec."""
    try:
        report = diff_har(AppSpec.model_validate_json(spec.read_text()), _load_har(har))
    except ValueError as e:
        raise _fail(str(e)) from None
    _finish(report, out)


@drift_app.command("probe")
def drift_probe(spec: InFile, probes: InFile, session: SessionFile = None,
                out: ReportDir = Path(".")) -> None:
    """Replay the GET requests listed in a probe file against the live app."""
    app_spec = AppSpec.model_validate_json(spec.read_text())
    listed = [Probe.model_validate(p) for p in yaml.safe_load(probes.read_text())]

    async def main() -> DriftReport:
        client = AppClient(app_spec, Session.load(app_spec, session))
        try:
            return await probe(app_spec, client, listed)
        finally:
            await client.aclose()

    try:
        report = asyncio.run(main())
    except ValueError as e:
        raise _fail(str(e)) from None
    _finish(report, out)
