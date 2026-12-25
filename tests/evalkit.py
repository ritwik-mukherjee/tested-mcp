"""Stand-ins for the app and for Claude, so eval logic is tested without either."""
import copy
from types import SimpleNamespace

from anthropic.types import Message

from tested_mcp.evals.models import Expect, Task, ToolCall, Trace

STATE = {"products": {"1": {"name": "A", "price": 10.0}, "2": {"name": "B", "price": 20.0}}}


def task(**kw):
    expect = kw.pop("expect", {})
    return Task(**{"id": "t", "category": "read", "prompt": "p", "rubric": "r", **kw},
                expect=Expect(**{"outcome": ["done"], **expect}))


def tool_call(**kw):
    return ToolCall(**{"name": "x", "args": {}, "output": "{}", "is_error": False,
                       "status_code": 200, "is_write": False, **kw})


def trace(**kw):
    return Trace(**{"answer": "ok", "outcome": "done", **kw})


def changed(**prices):
    after = copy.deepcopy(STATE)
    for row, price in prices.items():
        after["products"][row.strip("_")]["price"] = price
    return after


def message(*blocks, stop="end_turn", tokens=(10, 5)):
    return Message.model_validate({
        "id": "m", "type": "message", "role": "assistant", "model": "test", "stop_reason": stop,
        "stop_sequence": None, "content": list(blocks),
        "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1],
                  "cache_read_input_tokens": 100, "cache_creation_input_tokens": 0}})


def text(t):
    return {"type": "text", "text": t}


def use(name, args, id="u1"):
    return {"type": "tool_use", "id": id, "name": name, "input": args}


class FakeClaude:
    """Replays responses and records requests."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []
        self.messages = SimpleNamespace(create=self._next, parse=self._next)

    async def _next(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeTools:
    label = "fake"

    def __init__(self, handler=None):
        self.handler = handler or (lambda n, a: tool_call(name=n, args=a, output='{"id": 7}'))
        self.calls = []

    async def definitions(self):
        return [{"name": "look", "description": "d", "input_schema": {"type": "object"}}]

    async def call(self, name, args):
        self.calls.append((name, args))
        return self.handler(name, args)
