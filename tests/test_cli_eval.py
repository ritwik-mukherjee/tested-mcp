"""`tested-mcp eval` wiring, with Claude and the suite runner replaced by stand-ins."""
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tested_mcp.cli import app

TARGETS = Path(__file__).parents[1] / "targets"


class FakeAnthropic:
    def __init__(self, **_kw):
        self.models = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return None

    async def retrieve(self, _model):
        return None


@pytest.mark.parametrize(("target", "expected", "unexpected"), [
    ("licence-portal", "licence portal", "Invoice Ninja"),
    ("invoiceninja", "Invoice Ninja", "licence portal")])
def test_eval_tells_claude_which_app_it_is_using(monkeypatch, tmp_path, target, expected, unexpected):
    seen = {}

    async def run_suite(_target, _tasks, agent, _judge, **_kw):
        seen["system"] = agent._system
        return []

    monkeypatch.setattr("anthropic.AsyncAnthropic", FakeAnthropic)
    monkeypatch.setattr("tested_mcp.evals.baseline.run_suite", run_suite)
    monkeypatch.setattr("tested_mcp.evals.baseline.write_scorecard", lambda *a, **k: tmp_path / "s.md")
    result = CliRunner().invoke(app, ["eval", str(TARGETS / target), "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert expected in seen["system"] and unexpected not in seen["system"]
