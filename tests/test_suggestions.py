import asyncio
from pathlib import Path

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from zwans.cli.input import Composer, next_step
from zwans.events import (
    Event,
    SubagentEvent,
    Suggested,
    TextDelta,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
    TurnStarted,
)
from zwans.executor.local import LocalExecutor
from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.session import Session
from zwans.suggestions import Suggester
from zwans.tools.base import ToolContext
from zwans.tools.write import WriteTool


def turn(*events: Event, stop: str = "end_turn") -> list[str]:
    suggester = Suggester()
    for event in (TurnStarted(prompt="go"), *events):
        suggester.observe(event)
    return suggester.suggest(stop)


def call(call_id: str, name: str, content: str, error: bool = False, **args: object) -> list[Event]:
    return [
        ToolCallRequested(call_id=call_id, name=name, args=dict(args)),
        ToolResult(call_id=call_id, content=content, is_error=error),
    ]


def test_a_change_nothing_checked_offers_the_tests() -> None:
    assert turn(*call("1", "Edit", "Edited.", path="calc.py")) == [
        "Run the tests",
        "Review the changes for bugs",
    ]


def test_failing_tests_offer_a_fix_and_passing_ones_a_commit() -> None:
    edit = call("1", "Edit", "Edited.", path="calc.py")
    failed = call("2", "RunTests", "Tests failed.\n\n## pytest failed")
    passed = call("3", "Bash", "3 passed\n(exit code 0)", command="python -m pytest -q")
    assert turn(*edit, *failed)[0] == "Fix the failing tests"
    assert turn(*edit, *failed, *passed) == ["Commit this", "Review the changes for bugs"]
    committed = call("4", "Bash", "[main 1a2b] Fix\n(exit code 0)", command="git commit -am Fix")
    assert "Commit this" not in turn(*edit, *passed, *committed)


def test_a_change_after_the_tests_needs_them_again() -> None:
    edit = call("1", "Edit", "Edited.", path="calc.py")
    passed = call("2", "RunTests", "All tests passed.")
    again = call("3", "Write", "Wrote.", path="other.py")
    assert turn(*edit, *passed, *again)[0] == "Run the tests"


def test_docs_and_failed_edits_arent_changes_to_test() -> None:
    assert turn(*call("1", "Write", "Wrote.", path="README.md")) == []
    assert turn(*call("1", "Edit", "old_string not found", error=True, path="a.py")) == []


def test_an_offer_at_the_end_gets_a_yes_and_a_plain_answer_gets_nothing() -> None:
    offer = TextDelta(text="I found the bug in parse().\n\nWant me to fix it?")
    assert turn(offer) == ["Yes, go ahead"]
    assert turn(TextDelta(text="Python 3.13 added a new REPL.")) == []
    # A question that isn't an offer, such as one asked back, isn't answered with yes.
    assert turn(TextDelta(text="Which file do you mean?")) == []
    # Only the text after the last tool call is what the reply ended on.
    asked = [TextDelta(text="Shall I run it?"), *call("1", "Glob", "a.py"), TextDelta(text="Done.")]
    assert turn(*asked) == []


def test_a_cut_off_turn_offers_to_go_on_and_a_stopped_one_nothing() -> None:
    assert turn(TextDelta(text="Step one"), stop="max_tokens") == ["Keep going"]
    assert turn(stop="repeating") == ["Try a different approach"]
    assert turn(*call("1", "Edit", "Edited.", path="a.py"), stop="interrupted") == []


def test_a_subagents_changes_count_but_not_its_text() -> None:
    def sub(event: Event) -> SubagentEvent:
        return SubagentEvent(task="fix", event=event.model_dump())

    inner = [sub(e) for e in call("s1", "Edit", "Edited.", path="a.py")]
    asked = sub(TextDelta(text="Want me to go on?"))
    assert turn(*inner, asked, TextDelta(text="Done.")) == [
        "Run the tests",
        "Review the changes for bugs",
    ]


def test_each_turn_starts_fresh() -> None:
    suggester = Suggester()
    for event in call("1", "Edit", "Edited.", path="a.py"):
        suggester.observe(event)
    suggester.observe(TurnStarted(prompt="thanks"))
    suggester.observe(TextDelta(text="You're welcome."))
    assert suggester.suggest("end_turn") == []


def test_a_session_with_a_suggester_offers_next_steps_after_the_turn(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            ModelResponse(content=[TextBlock(text="Sure, want me to?")], stop_reason="end_turn"),
            ModelResponse(
                content=[
                    ToolUseBlock(id="w", name="Write", input={"path": "a.py", "content": "x"})
                ],
                stop_reason="tool_use",
            ),
            ModelResponse(content=[TextBlock(text="Wrote a.py.")], stop_reason="end_turn"),
        ]
    )
    events: list[Event] = []
    session = Session(
        provider=provider,
        tools=[WriteTool()],
        ctx=ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out")),
        system="",
        listeners=[events.append],
    )
    asyncio.run(session.send("Can you make a.py?"))
    assert not any(isinstance(e, Suggested) for e in events)  # off unless asked for

    session.suggester = Suggester()
    with create_pipe_input() as pipe:  # no console needed, as on a Windows CI machine
        composer = Composer([], tmp_path, None, input=pipe, output=DummyOutput())
        session.listeners.append(composer.on_event)
        events.clear()
        asyncio.run(session.send("Yes"))
    assert isinstance(events[-2], TurnEnded)
    assert events[-1] == Suggested(prompts=["Run the tests", "Review the changes for bugs"])
    assert composer.suggestions == ["Run the tests", "Review the changes for bugs"]


def test_the_input_line_shows_a_suggestion_ahead_of_what_is_typed() -> None:
    steps = ["Run the tests", "Review the changes for bugs"]
    first = next_step("", steps)
    assert first is not None and first.text == "Run the tests"
    picked = next_step("rev", steps)
    assert picked is not None and picked.text == "iew the changes for bugs"
    assert next_step("Fix it", steps) is None
    assert next_step("Run the tests", steps) is None  # already all there
    assert next_step("", []) is None
