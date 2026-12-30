import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from helpers import needs_bash

from zwans import custom_commands
from zwans.budget import Budget, parse_dollars
from zwans.events import Event, LoopChecked, LoopEnded, TurnEnded, TurnStarted, UsageUpdated
from zwans.looping import (
    DEFAULT_ROUNDS,
    RECORD_CHARS,
    REPORT_CHARS,
    LoopSpec,
    parse_loop,
    run_loop,
)
from zwans.messages import Message, TextBlock, ToolUseBlock
from zwans.pricing import CostMeter
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.session import Session
from zwans.tools.base import ToolContext
from zwans.tools.write import WriteTool


def say(text: str, output_tokens: int = 0) -> ModelResponse:
    return ModelResponse(
        content=[TextBlock(text=text)],
        stop_reason="end_turn",
        output_tokens=output_tokens,
        model="claude-opus-5-5",
    )


def write(path: str, content: str) -> ModelResponse:
    call = ToolUseBlock(id=f"w-{path}", name="Write", input={"path": path, "content": content})
    return ModelResponse(content=[call], stop_reason="tool_use")


def test_loop_arguments_are_read_with_or_without_quotes_and_rounds() -> None:
    assert parse_loop("until pytest -q") == LoopSpec("pytest -q", "", DEFAULT_ROUNDS)
    assert parse_loop('8 until "npm test -- --run" fix the dates') == LoopSpec(
        "npm test -- --run", "fix the dates", 8
    )
    for wrong in ("", "pytest -q", "until", "0 until x", '"until x'):
        with pytest.raises(ValueError):
            parse_loop(wrong)


@needs_bash
def test_a_loop_sends_the_failure_back_until_the_check_passes(
    ctx: ToolContext, tmp_path: Path
) -> None:
    script = [
        say("Tried something."),  # turn 1 leaves the check failing
        write("done.txt", "yes"),
        say("Fixed."),  # turn 2 makes it pass
    ]
    provider = FakeProvider(script)
    seen: list[Event] = []
    session = Session(provider, [WriteTool()], ctx, "S", listeners=[seen.append])
    spec = LoopSpec(check="test -f done.txt || (echo missing done.txt; exit 3)", rounds=4)

    reason = asyncio.run(run_loop(session, ctx.executor, spec))

    assert reason == "passed" and (tmp_path / "done.txt").exists()
    checks = [e for e in seen if isinstance(e, LoopChecked)]
    assert [(c.round, c.passed, c.exit_code) for c in checks] == [
        (0, False, 3),
        (1, False, 3),
        (2, True, 0),
    ]
    first = provider.requests[0][-1].content[-1]
    again = provider.requests[1][-1].content[-1]
    assert isinstance(first, TextBlock) and "missing done.txt" in first.text
    assert isinstance(again, TextBlock) and "still fails (exit code 3), after turn 1" in again.text
    ended = [e for e in seen if isinstance(e, LoopEnded)]
    assert [e.reason for e in ended] == ["passed"] and "after 2 turns" in ended[0].detail


@needs_bash
def test_a_loop_gives_up_after_its_rounds_and_sends_nothing_when_already_passing(
    ctx: ToolContext,
) -> None:
    provider = FakeProvider([say("No."), say("Still no.")])
    session = Session(provider, [], ctx, "S", listeners=[])

    assert asyncio.run(run_loop(session, ctx.executor, LoopSpec("exit 1", rounds=2))) == "rounds"
    assert asyncio.run(run_loop(session, ctx.executor, LoopSpec("true"))) == "passed"
    assert len(provider.requests) == 2


@needs_bash
def test_a_spent_budget_stops_the_turn_and_the_loop_before_the_next_call(
    ctx: ToolContext,
) -> None:
    meter = CostMeter()
    seen: list[Event] = []
    provider = FakeProvider([say("Expensive.", output_tokens=200_000), say("Never sent.")])
    session = Session(provider, [], ctx, "S", listeners=[meter.on_event, seen.append])
    budget = Budget(meter, dollars=0.01)
    session.limit = budget.exceeded

    reason = asyncio.run(run_loop(session, ctx.executor, LoopSpec("exit 1", rounds=3)))

    assert reason == "budget"
    assert len(provider.requests) == 1
    ends = [e for e in seen if isinstance(e, TurnEnded)]
    assert ends[-1].stop_reason == "budget" and "budget spent" in ends[-1].detail
    assert any(isinstance(e, UsageUpdated) for e in seen)
    budget.dollars = None
    assert budget.exceeded() is None and "No budget" in budget.describe()


def test_dollars_are_read_as_people_type_them() -> None:
    assert parse_dollars("$2") == 2.0 and parse_dollars("0.50") == 0.5
    assert parse_dollars("off") is None and parse_dollars("") is None
    for wrong in ("two", "-1"):
        with pytest.raises(ValueError):
            parse_dollars(wrong)


def text_of(message: Message) -> str:
    return "".join(b.text for b in message.content if isinstance(b, TextBlock))


def test_fresh_is_read_between_the_rounds_and_until_and_nowhere_else() -> None:
    assert parse_loop("fresh until pytest -q") == LoopSpec("pytest -q", "", DEFAULT_ROUNDS, True)
    assert parse_loop('3 fresh until "npm test" fix the dates') == LoopSpec(
        "npm test", "fix the dates", 3, True
    )
    assert parse_loop("until fresh") == LoopSpec("fresh")
    assert parse_loop("until fresh-check --fresh") == LoopSpec("fresh-check --fresh")
    assert parse_loop('until "make test" keep it fresh') == LoopSpec("make test", "keep it fresh")
    for wrong in ("fresh", "fresh pytest -q", "fresh 3 until x", "fresh fresh until x"):
        with pytest.raises(ValueError):
            parse_loop(wrong)


@needs_bash
def test_each_fresh_round_starts_from_an_empty_conversation_given_the_last_report(
    ctx: ToolContext, tmp_path: Path
) -> None:
    script = [
        say("Tried the parser; done.txt is still missing. Next: write it.", output_tokens=10),
        write("done.txt", "yes"),
        say("Wrote done.txt.", output_tokens=20),
        say("It passed in round 2."),  # the session's own next turn, after the loop
    ]
    provider = FakeProvider(script)
    meter = CostMeter()
    seen: list[Event] = []
    session = Session(provider, [WriteTool()], ctx, "S", listeners=[meter.on_event, seen.append])
    snapshots: list[int] = []

    @asynccontextmanager
    async def around(turn: int, resumed: bool) -> AsyncIterator[None]:
        snapshots.append(turn)
        yield

    session.around_turn = around
    check = "test -f done.txt || (echo missing done.txt; exit 3)"
    spec = LoopSpec(check=check, task="Create done.txt.", rounds=4, fresh=True)

    reason = asyncio.run(run_loop(session, ctx.executor, spec))

    assert reason == "passed" and (tmp_path / "done.txt").exists()
    first, second, after_write = provider.requests[:3]
    assert len(first) == 1 and len(second) == 1  # nothing of the session's, nor the last round's
    assert len(after_write) == 3  # the round's prompt, its Write call, and the result
    assert "Create done.txt." in text_of(first[0]) and "round 1 of at most 4" in text_of(first[0])
    assert "missing done.txt" in text_of(first[0]) and "no memory" in text_of(first[0])
    assert "previous round's report" not in text_of(first[0])
    assert "round 2 of at most 4" in text_of(second[0])
    assert "Next: write it." in text_of(second[0])
    # The session's conversation holds a short record of each round, roles alternating.
    assert [(m.role, m.turn) for m in session.messages] == [
        ("user", 1),
        ("assistant", 1),
        ("user", 2),
        ("assistant", 2),
    ]
    assert "Create done.txt." in text_of(session.messages[0])
    assert text_of(session.messages[1]).startswith("Tried the parser")
    assert text_of(session.messages[3]) == "Wrote done.txt."
    # Each round is a turn of the session: snapshotted first, so /undo takes back one round.
    assert session.turn == 2 and snapshots == [1, 2]
    assert [e.turn for e in seen if isinstance(e, TurnStarted)] == [1, 2]
    assert meter.output_tokens == 30
    checks = [e for e in seen if isinstance(e, LoopChecked)]
    assert all(c.fresh for c in checks) and [c.round for c in checks] == [0, 1, 2]
    ended = [e for e in seen if isinstance(e, LoopEnded)]
    assert [e.reason for e in ended] == ["passed"] and "after 2 rounds" in ended[0].detail

    # The person carries on, and the model hears how the loop ended.
    assert asyncio.run(session.send("Did it work?")) == "end_turn"
    sent = provider.requests[-1]
    assert [m.role for m in sent] == ["user", "assistant"] * 2 + ["user"]
    assert "after 2 rounds" in text_of(sent[-1])


@needs_bash
def test_a_long_report_is_cut_to_its_head_and_tail_for_the_next_round(ctx: ToolContext) -> None:
    long = "HEAD " + "middle " * 3_000 + "MIDDLE " + "middle " * 3_000 + "TAIL"
    provider = FakeProvider([say(long), say("Short.")])
    session = Session(provider, [], ctx, "S", listeners=[])

    reason = asyncio.run(run_loop(session, ctx.executor, LoopSpec("exit 1", rounds=2, fresh=True)))

    assert reason == "rounds"
    passed_on = text_of(provider.requests[1][0])
    assert "HEAD" in passed_on and "TAIL" in passed_on and "MIDDLE" not in passed_on
    assert len(passed_on) < REPORT_CHARS + 2_000
    assert len(text_of(session.messages[1])) <= RECORD_CHARS + 10
    assert "still fails after 2 rounds" in session.reports[-1]


@needs_bash
def test_a_spent_budget_or_an_error_ends_a_fresh_loop_with_the_conversation_still_valid(
    ctx: ToolContext,
) -> None:
    meter = CostMeter()
    provider = FakeProvider([say("Expensive.", output_tokens=200_000), say("Never sent.")])
    session = Session(provider, [], ctx, "S", listeners=[meter.on_event])
    session.limit = Budget(meter, dollars=0.01).exceeded

    spec = LoopSpec("exit 1", rounds=3, fresh=True)
    assert asyncio.run(run_loop(session, ctx.executor, spec)) == "budget"
    assert len(provider.requests) == 1 and meter.output_tokens == 200_000
    assert [m.role for m in session.messages] == ["user", "assistant", "user", "assistant"]
    assert "stopped before finishing (budget)" in text_of(session.messages[-1])

    broken = Session(FakeProvider([]), [], ctx, "S", listeners=[])
    assert asyncio.run(run_loop(broken, ctx.executor, spec)) == "error"
    assert [m.role for m in broken.messages] == ["user", "assistant"]
    assert "ran out of scripted responses" in text_of(broken.messages[-1])
    assert "ended early (error)" in broken.reports[-1]


def test_a_command_file_can_ask_for_a_fresh_loop(tmp_path: Path) -> None:
    path = tmp_path / "fix.md"
    path.write_text("---\nloop: pytest -q\nfresh: true\n---\nFix the tests.\n")
    command = custom_commands.parse(path, "user")
    assert custom_commands.loop_spec(command, "Fix the tests.").fresh
    path.write_text("---\nfresh: true\n---\nFix the tests.\n")
    with pytest.raises(ValueError, match="fresh goes with loop"):
        custom_commands.parse(path, "user")
