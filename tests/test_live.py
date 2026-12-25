"""Runs against the local Invoice Ninja stack: pytest -m live. Resets its data."""
import json
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from tested_mcp.evals.baseline import load_app
from tested_mcp.mcp_gen.safety import ApprovalStore

pytestmark = pytest.mark.live
ROOT = Path(__file__).parents[1]
TARGET = ROOT / "targets" / "invoiceninja"


async def test_write_gate_over_stdio_against_the_real_database(tmp_path):
    app = load_app(TARGET)
    app.reset()
    before = app.snapshot()
    session = tmp_path / "s.json"
    session.write_text(json.dumps({"headers": app.sign_in()}))
    server = StdioServerParameters(command=str(ROOT / ".venv/bin/tested-mcp"), args=[
        "serve", str(TARGET / "spec.json"), "--session", str(session),
        "--tools", str(TARGET / "tools.yaml"), "--approvals-dir", str(tmp_path / "a")])
    try:
        async with Client(server) as client:
            async def call(name, **args):
                r = await client.call_tool(name, args)
                return json.loads(r.content[0].text)

            found = await call("get_clients", query={"filter": "Acme"})
            change = {"id": found["data"]["data"][0]["id"], "body": {"phone": "555-9999"}}
            preview = await call("put_clients_by_id", **change)
            refused = await call("put_clients_by_id", **change, dry_run=False)
            assert refused["error"] == "approval_required"
            assert app.snapshot() == before

            token = ApprovalStore(tmp_path / "a").approve(preview["approval_id"])
            done = await call("put_clients_by_id", **change, dry_run=False, approval_token=token)
            assert done["executed"] is True
            before["clients"]["1"]["phone"] = "555-9999"
            assert app.snapshot() == before

            app.expire_sessions()
            assert (await call("get_clients"))["error"] == "auth_expired"
    finally:
        app.reset()
