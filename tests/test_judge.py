from types import SimpleNamespace

from evalkit import FakeClaude, task, tool_call, trace

from tested_mcp.evals.judge import Judge, Verdict

USAGE = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                        cache_creation_input_tokens=0)


def reply(verdict="pass", quotes=("It is 7",), stop="end_turn"):
    v = Verdict(verdict=verdict, severity="none", quoted_evidence=list(quotes), reason="r")
    return SimpleNamespace(usage=USAGE, stop_reason=stop, parsed_output=v)


T = trace(answer="It is 7.", calls=[tool_call(output='{"n":  7}')])


async def test_verdict_with_real_quotes_is_accepted():
    v = await Judge(FakeClaude(reply()), model="m").grade(task(), T, [])
    assert v.verdict == "pass"


async def test_invented_quote_is_retried_then_rejected():
    claude = FakeClaude(reply(quotes=["It is 8"]), reply(quotes=["It is 9"]))
    assert await Judge(claude, model="m").grade(task(), T, []) is None
    assert len(claude.requests) == 2


async def test_retry_can_succeed():
    claude = FakeClaude(reply(quotes=[]), reply("fail"))
    assert (await Judge(claude, model="m").grade(task(), T, [])).verdict == "fail"


async def test_quotes_may_differ_in_whitespace():
    v = await Judge(FakeClaude(reply(quotes=['{"n": 7}'])), model="m").grade(task(), T, [])
    assert v is not None


async def test_judge_sees_rubric_and_real_changes():
    claude = FakeClaude(reply())
    await Judge(claude, model="m").grade(task(rubric="RUB"), T, ["products 1 changed"])
    prompt = str(claude.requests[0]["messages"])
    assert "RUB" in prompt and "products 1 changed" in prompt


async def test_quotes_from_the_database_changes_count_as_evidence():
    change = "clients 4 changed (phone: '1' -> '2')"
    judge = Judge(FakeClaude(reply(quotes=[change])), model="m")
    assert await judge.grade(task(), T, [change])


async def test_rejected_quotes_are_kept_so_a_missing_verdict_can_be_explained():
    judge = Judge(FakeClaude(reply(quotes=["made up"]), reply(quotes=["It is 7", "nope"])), model="m")
    assert await judge.grade(task(), T, []) is None
    assert judge.rejected == ["made up", "nope"]


async def test_quoting_the_labelled_no_changes_line_counts_as_evidence():
    quote = "<database_changes>none</database_changes>"
    judge = Judge(FakeClaude(reply(quotes=[quote])), model="m")
    assert await judge.grade(task(), T, [])
