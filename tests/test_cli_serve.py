from typer.testing import CliRunner

from tested_mcp import cli
from tested_mcp.mcp_gen.safety import ApprovalStore

run = CliRunner().invoke


def test_approve_shows_the_request_and_prints_a_working_token(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_is_interactive", lambda: True)
    store = ApprovalStore(tmp_path)
    rid = store.request("fp", {"method": "POST", "url": "http://a/x", "body": {"n": 1}})
    r = run(cli.app, ["approve", rid, "--approvals-dir", str(tmp_path)], input="y\n")
    assert r.exit_code == 0 and "http://a/x" in r.output
    store.consume(r.output.strip().splitlines()[-1], "fp")


def test_declining_issues_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_is_interactive", lambda: True)
    rid = ApprovalStore(tmp_path).request("fp", {})
    r = run(cli.app, ["approve", rid, "--approvals-dir", str(tmp_path)], input="n\n")
    assert r.exit_code == 1 and not (tmp_path / "approved").exists()


def test_approve_refuses_piped_input(tmp_path):
    rid = ApprovalStore(tmp_path).request("fp", {})
    r = run(cli.app, ["approve", rid, "--approvals-dir", str(tmp_path)], input="y\n")
    assert r.exit_code == 2 and "terminal" in r.output
    assert not (tmp_path / "approved").exists()
