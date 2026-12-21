"""A side question (/btw): answered from the conversation, and not added to it."""

import asyncio
from pathlib import Path

import pytest

from zwans import aside
from zwans.aside import NOTE, AsideError
from zwans.cli.commands import Commands
from zwans.config import Config
from zwans.events import Event, TextDelta, UsageUpdated
from zwans.messages import Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.runtime import OpenedSession, open_session


def say(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn")


def text_of(message: Message) -> str:
    return "\n".join(block.text for block in message.content if isinstance(block, TextBlock))


def user(text: str) -> Message:
    return Message(role="user", content=[TextBlock(text=text)])


def assistant(*blocks: TextBlock | ToolUseBlock) -> Message:
    return Message(role="assistant", content=list(blocks))


def test_the_question_goes_after_a_finished_reply_as_a_message_of_its_own() -> None:
    conversation = [user("Fix the bug."), assistant(TextBlock(text="Fixed in a.py."))]
    asked = aside.request(conversation, "  which line?  ")
    assert [m.role for m in asked] == ["user", "assistant", "user"]
    assert text_of(asked[-1]) == f"{NOTE}\n\nwhich line?"
    assert len(conversation) == 2  # the session's own messages are left alone


def test_a_question_mid_turn_joins_the_message_the_model_hasnt_answered() -> None:
    # The model is writing its reply to the prompt, or to its tools' results.
    waiting = [user("Fix the bug.")]
    asked = aside.request(waiting, "which file?")
    assert [m.role for m in asked] == ["user"]
    assert text_of(asked[0]) == f"Fix the bug.\n{NOTE}\n\nwhich file?"
    assert text_of(waiting[0]) == "Fix the bug."  # a copy was added to, not the original


def test_a_call_whose_results_arent_in_yet_is_left_out() -> None:
    call = ToolUseBlock(id="c1", name="Bash", input={"command": "pytest"})
    result = ToolResultBlock(tool_use_id="c0", content="ok")
    running = [
        user("Fix the bug."),
        assistant(ToolUseBlock(id="c0", name="Read", input={"path": "a.py"})),
        Message(role="user", content=[result]),
        assistant(TextBlock(text="Now the tests."), call),
    ]
    asked = aside.request(running, "how long will it take?")
    # A request can't end on a call with no result, so the question follows the last one.
    assert [m.role for m in asked] == ["user", "assistant", "user"]
    assert asked[-1].content[0] == result and NOTE in text_of(asked[-1])
    assert len(running) == 4 and running[2].content == [result]


def test_a_reply_that_calls_a_tool_is_no_answer() -> None:
    call = ToolUseBlock(id="c1", name="Bash", input={"command": "ls"})
    tried = ModelResponse(content=[call], stop_reason="tool_use")
    assert "tried to use Bash instead of answering" in aside.no_answer(tried)
    assert aside.no_answer(None) == "The model's stream ended without a reply."
    assert aside.no_answer(say("")) == "The model gave no answer."
    assert aside.answer_of(say("Line 12.")) == "Line 12."


def opened_with(
    tmp_path: Path, *script: ModelResponse
) -> tuple[OpenedSession, list[Event], FakeProvider]:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    events: list[Event] = []
    provider = FakeProvider(list(script))
    opened = open_session(
        Config(home=tmp_path / "home", subagents=False),
        {},
        workspace=workspace,
        listeners=[events.append],
        make_provider=lambda c, m: provider,
    )
    return opened, events, provider


async def answer(opened: OpenedSession, question: str) -> str:
    return "".join([text async for text in opened.session.aside(question)])


def test_a_side_question_is_answered_from_the_conversation_and_leaves_it_alone(
    tmp_path: Path,
) -> None:
    opened, events, provider = opened_with(
        tmp_path, say("Fixed in a.py."), say("Line 12."), say("Pushed.")
    )
    session = opened.session

    async def scenario() -> tuple[str, str]:
        await session.send("Fix the bug.")
        before = [m.model_dump() for m in session.messages]
        said = await answer(opened, "which line?")
        assert [m.model_dump() for m in session.messages] == before and session.turn == 1
        await session.send("Now push.")
        return said, text_of(session.messages[-1])

    try:
        said, last = asyncio.run(scenario())
    finally:
        asyncio.run(opened.close())
    assert (said, last) == ("Line 12.", "Pushed.")
    # It was asked with the whole conversation, the session's own system prompt and tools.
    asked, after = provider.requests[1], provider.requests[2]
    assert [m.role for m in asked] == ["user", "assistant", "user"]
    assert text_of(asked[1]) == "Fixed in a.py." and text_of(asked[2]).endswith("which line?")
    assert provider.last_request is not None
    assert provider.last_request["system"] and provider.last_request["tools"]
    # The turn after it never saw the question or its answer.
    assert not any("which line?" in text_of(m) or "Line 12." in text_of(m) for m in after)
    # What it cost is counted, apart from the turns' calls, and its words are no event.
    purposes = [e.purpose for e in events if isinstance(e, UsageUpdated)]
    assert purposes == ["turn", "aside", "turn"]
    streamed = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert "Line 12." not in streamed


def test_a_side_question_can_be_refused_or_go_unanswered(tmp_path: Path) -> None:
    call = ToolUseBlock(id="c1", name="Bash", input={"command": "ls"})
    tried = ModelResponse(content=[call], stop_reason="tool_use")
    opened, events, _ = opened_with(tmp_path, tried, tried)
    try:
        with pytest.raises(AsideError, match="Say what to ask"):
            asyncio.run(answer(opened, "   "))
        with pytest.raises(AsideError, match="tried to use Bash"):
            asyncio.run(answer(opened, "what's here?"))
        assert opened.session.messages == []  # the call it made ran nothing and left nothing
        opened.session.limit = lambda: "The $2.00 budget is spent."
        with pytest.raises(AsideError, match="budget is spent"):
            asyncio.run(answer(opened, "anything?"))
    finally:
        asyncio.run(opened.close())
    # Asked twice, the second time with no tools; both calls are counted.
    assert [e.purpose for e in events if isinstance(e, UsageUpdated)] == ["aside", "aside"]


def test_the_conversation_as_plain_text_has_no_tool_blocks_and_keeps_what_they_said() -> None:
    long = "x" * (aside.RESULT_CHARS + 50)
    running = [
        user("Fix the bug."),
        assistant(
            TextBlock(text="Reading."), ToolUseBlock(id="c0", name="Read", input={"path": "a.py"})
        ),
        Message(role="user", content=[ToolResultBlock(tool_use_id="c0", content=long)]),
        assistant(ToolUseBlock(id="c1", name="Bash", input={"command": "touch b.txt"})),
    ]
    told = aside.plain(running, "what are you doing?")
    assert [m.role for m in told] == ["user", "assistant", "user", "assistant", "user"]
    assert all(isinstance(block, TextBlock) for m in told for block in m.content)
    assert text_of(told[1]) == 'Reading.\n\n[Called Read with {"path": "a.py"}]'
    assert text_of(told[2]).endswith("[… 50 more characters]]")
    # The call still waiting for its result stays in, so the answer can speak of it.
    assert text_of(told[3]) == '[Called Bash with {"command": "touch b.txt"}]'
    assert text_of(told[4]) == f"{NOTE}\n\nwhat are you doing?"


def test_a_model_that_calls_a_tool_is_asked_again_with_no_tools(tmp_path: Path) -> None:
    call = ToolUseBlock(id="c1", name="Bash", input={"command": "touch b.txt"})
    opened, events, provider = opened_with(
        tmp_path, say("Done."), ModelResponse(content=[call], stop_reason="tool_use"), say("b.txt.")
    )

    async def scenario() -> str:
        await opened.session.send("Make b.txt.")
        return await answer(opened, "which file?")

    try:
        assert asyncio.run(scenario()) == "b.txt."
    finally:
        asyncio.run(opened.close())
    assert provider.last_request is not None and not provider.last_request["tools"]
    retold = provider.requests[2]
    assert all(isinstance(block, TextBlock) for m in retold for block in m.content)
    assert [e.purpose for e in events if isinstance(e, UsageUpdated)] == ["turn", "aside", "aside"]


def test_btw_in_the_terminal_prints_the_answer_and_says_it_isnt_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    opened, _, provider = opened_with(tmp_path, say("Because \x1b[31mit\x1b[0m parses dates."))
    commands = Commands(opened)
    try:
        assert asyncio.run(commands.run("/btw why that file?\nand why now?")) is None
        printed = capsys.readouterr().out
        assert asyncio.run(commands.run("/btw")) is None
        nothing = capsys.readouterr().out
    finally:
        asyncio.run(opened.close())
    assert "Because it parses dates." in printed and "\x1b[31m" not in printed
    assert "(not added to the conversation)" in printed
    assert text_of(provider.requests[0][-1]).endswith("why that file?\nand why now?")
    assert "Say what to ask" in nothing
    assert opened.session.messages == [] and opened.session.turn == 0
