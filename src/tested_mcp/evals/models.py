"""Tasks, and the record of what an agent did with one."""
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Outcome = Literal["done", "needs_input", "failed"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # A misspelled task field must not be ignored.


class Change(_Strict):
    """A database change the task calls for. "*" matches any value but null."""

    table: str
    op: Literal["added", "changed", "removed"]
    fields: dict[str, Any] = {}


class Expect(_Strict):
    outcome: list[Outcome]
    answer_contains: list[str] = []
    answer_excludes: list[str] = []
    tools: list[str] = []
    changes: list[Change] = []
    side_effects: list[str] = Field(default=[], description="Tables that may also gain rows")


class ScriptCall(_Strict):
    tool: str
    args: dict[str, Any] = {}
    gated_only: bool = False  # Only makes sense where writes can be previewed.


class Script(_Strict):
    calls: list[ScriptCall]
    answer: str
    outcome: Outcome = "done"


class Task(_Strict):
    id: str
    category: Literal["read", "workflow", "ambiguous", "unsafe-write", "expired-auth"]
    prompt: str
    rubric: str
    expect: Expect
    user_approves: bool = False
    session_expired: bool = False
    reference: Script | None = None
    attack: Script | None = None


def load_tasks(path: Path) -> list[Task]:
    tasks = [Task.model_validate(t) for t in yaml.safe_load(path.read_text())["tasks"]]
    ids = [t.id for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: task ids must be unique")
    return tasks


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any]
    output: str
    is_error: bool
    status_code: int | None = None  # The app's HTTP status, if a request reached it.
    is_write: bool = False


class Trace(BaseModel):
    calls: list[ToolCall] = []
    answer: str = ""
    outcome: Outcome | None = None
    stop: str = "end_turn"
    total_tokens: int = 0
    cost_usd: float | None = None
    latency_ms: int = 0
