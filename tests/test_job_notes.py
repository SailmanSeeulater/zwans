import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from helpers import collect, needs_bash, user
from test_server import Server, connect, handshake, until

from zwans.events import Event, JobFinished, Steered, TurnEnded
from zwans.executor.background import BackgroundJobs, is_note
from zwans.executor.local import LocalExecutor
from zwans.loop import run_turn, user_text
from zwans.messages import Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.providers.base import ModelResponse, StreamItem
from zwans.providers.fake import FakeProvider
from zwans.session import Session
from zwans.tools.base import Tool, ToolContext
from zwans.tools.bash import BashOutputTool, BashTool, KillBashTool
from zwans.tools.task import TaskTool

pytestmark = needs_bash

TOOLS: list[Tool[Any]] = [BashTool(), BashOutputTool(), KillBashTool()]


class SlowProvider(FakeProvider):
    """Waits before each response, so a job can finish while the model "thinks"."""

    def __init__(self, script: Sequence[ModelResponse], delay: float) -> None:
        super().__init__(script)
        self.delay = delay

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[Tool[Any]]
    ) -> AsyncIterator[StreamItem]:
        await asyncio.sleep(self.delay)
        async for item in super().stream(system, messages, tools):
            yield item


def context(tmp_path: Path) -> ToolContext:
    executor = LocalExecutor(tmp_path)
    return ToolContext(executor=executor, jobs=BackgroundJobs(executor))


def call(name: str, call_id: str = "c1", **args: Any) -> ModelResponse:
    return ModelResponse(
        content=[ToolUseBlock(id=call_id, name=name, input=args)], stop_reason="tool_use"
    )


def background(command: str, call_id: str = "c1") -> ModelResponse:
    return call("Bash", call_id, command=command, run_in_background=True)


def say(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn")


def notes(message: Message) -> list[str]:
    return [b.text for b in message.content if isinstance(b, TextBlock) and is_note(b.text)]


def turn(provider: FakeProvider, ctx: ToolContext, **kwargs: Any) -> list[Event]:
    async def go() -> list[Event]:
        try:
            return await collect(run_turn(provider, TOOLS, [user("Go")], ctx, **kwargs))
        finally:
            assert ctx.jobs is not None
            await ctx.jobs.close()

    return asyncio.run(go())


def test_a_job_that_finishes_mid_turn_is_told_after_the_next_tool_results(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(
        [
            background("sleep 0.2; echo done"),
            call("Bash", "c2", command="sleep 0.8"),
            say("Both done."),
        ]
    )
    ctx = context(tmp_path)

    events = turn(provider, ctx)

    told = [e for e in events if isinstance(e, JobFinished)]
    assert told == [JobFinished(job="bg1", command="sleep 0.2; echo done", exit_code=0)]
    after_sleep = provider.requests[2][-1].content
    assert isinstance(after_sleep[0], ToolResultBlock)
    note = after_sleep[1]
    assert isinstance(note, TextBlock)
    assert "isn't from the user" in note.text
    assert "bg1 (`sleep 0.2; echo done`) has finished, with exit code 0" in note.text
    assert "done" in note.text.splitlines()
    assert isinstance(events[-1], TurnEnded) and events[-1].stop_reason == "end_turn"
    assert ctx.jobs is not None and ctx.jobs.jobs["bg1"].peek_new_output() == ""  # read


def test_a_job_that_finishes_as_the_turn_ends_keeps_it_going_one_more_step(
    tmp_path: Path,
) -> None:
    provider = SlowProvider(
        [background("sleep 0.2; exit 3"), say("Started it."), say("It failed.")], delay=0.4
    )
    steered = [[], ["and tell me"], []]

    events = turn(provider, context(tmp_path), steer=lambda: steered.pop(0))

    assert len(provider.requests) == 3
    last = provider.requests[2][-1]
    assert last.role == "user"
    assert isinstance(last.content[0], TextBlock) and last.content[0].text.endswith("and tell me")
    assert "has finished, with exit code 3" in notes(last)[0]
    assert "printed nothing you haven't read" in notes(last)[0]
    assert [type(e) for e in events if isinstance(e, Steered | JobFinished)] == [
        Steered,
        JobFinished,
    ]
    assert isinstance(events[-1], TurnEnded) and events[-1].stop_reason == "end_turn"


def test_a_job_that_finishes_between_turns_is_told_with_the_next_prompt(
    tmp_path: Path,
) -> None:
    provider = FakeProvider([background("sleep 0.2; echo built"), say("Started."), say("Ok.")])
    ctx = context(tmp_path)
    seen: list[Event] = []
    session = Session(provider, TOOLS, ctx, system="", listeners=[seen.append])

    async def go() -> None:
        await session.send("Build it in the background.")
        await asyncio.sleep(0.6)
        await session.send("Anything new?")
        assert ctx.jobs is not None
        await ctx.jobs.close()

    asyncio.run(go())

    asked = provider.requests[2][-1]
    assert isinstance(asked.content[0], TextBlock) and asked.content[0].text == "Anything new?"
    assert len(notes(asked)) == 1 and "built" in notes(asked)[0]
    assert session.prompt_of(2) == "Anything new?"  # the note isn't what the user wrote
    started = [type(e).__name__ for e in seen if type(e).__name__ in ("TurnStarted", "JobFinished")]
    assert started == ["TurnStarted", "TurnStarted", "JobFinished"]


def test_a_job_bash_output_saw_finish_is_not_told_again(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            background("sleep 0.2; echo done"),
            call("BashOutput", "c2", job_id="bg1", wait=10),
            say("It printed done."),
        ]
    )

    events = turn(provider, context(tmp_path))

    assert not any(isinstance(e, JobFinished) for e in events)
    assert all(notes(m) == [] for m in provider.requests[-1] if m.role == "user")


def test_a_job_killbash_stopped_is_not_told_about(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            background("sleep 60"),
            call("KillBash", "c2", job_id="bg1"),
            call("Bash", "c3", command="sleep 0.3"),
            say("Stopped it."),
        ]
    )

    events = turn(provider, context(tmp_path))

    assert not any(isinstance(e, JobFinished) for e in events)


def test_a_long_output_is_told_by_its_end_and_left_unread(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            background("head -c 5000 /dev/zero | tr '\\0' x; echo; echo the end"),
            call("Bash", "c2", command="sleep 0.5"),
            say("Done."),
        ]
    )
    ctx = context(tmp_path)

    turn(provider, ctx)

    note = notes(provider.requests[2][-1])[0]
    assert "5,008 characters you haven't read" in note
    assert "BashOutput reads all of it" in note
    assert note.endswith("x\nthe end\n</background-job>")
    assert len(note) < 2_500
    assert ctx.jobs is not None
    assert ctx.jobs.jobs["bg1"].peek_new_output().count("x") == 5000


def test_a_repeating_turn_still_ends_when_a_job_finishes_in_its_last_round(
    tmp_path: Path,
) -> None:
    provider = FakeProvider(
        [
            background("sleep 0.7; echo hi"),
            call("Bash", "c2", command="sleep 0.5"),
            call("Bash", "c3", command="sleep 0.5"),
            say("Never asked."),
        ]
    )

    events = turn(provider, context(tmp_path), repeat_limit=1)

    assert isinstance(events[-2], JobFinished)
    assert isinstance(events[-1], TurnEnded) and events[-1].stop_reason == "repeating"


def all_notes(request: Sequence[Message]) -> list[str]:
    return [note for message in request for note in notes(message)]


def delegating(provider: FakeProvider, ctx: ToolContext) -> None:
    """Run one turn of a session whose agent can start subagents."""
    session = Session(provider, [*TOOLS, TaskTool()], ctx, system="", listeners=[])

    async def go() -> None:
        try:
            assert await session.send("Go") == "end_turn"
        finally:
            assert ctx.jobs is not None
            await ctx.jobs.close()

    asyncio.run(go())


def test_a_subagent_isnt_told_about_a_job_the_sessions_agent_started(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            background("sleep 0.2; echo built"),
            call("Task", "c2", description="wait", prompt="Wait a little."),
            call("Bash", "c3", command="sleep 0.7"),  # the subagent, as bg1 finishes
            say("Waited."),
            say("Both done."),
        ]
    )

    delegating(provider, context(tmp_path))

    assert all_notes(provider.requests[3]) == []  # the subagent's last request
    told = notes(provider.requests[4][-1])  # the session's agent, with the Task's result
    assert len(told) == 1 and "bg1" in told[0] and "built" in told[0]


def test_a_job_a_subagent_left_running_is_told_to_the_sessions_agent(tmp_path: Path) -> None:
    provider = FakeProvider(
        [
            call("Task", "c1", description="start it", prompt="Start the build."),
            background("sleep 0.3; echo late", "c2"),  # the subagent
            say("Started it as bg1."),
            call("Bash", "c3", command="sleep 0.8"),
            say("It finished."),
        ]
    )

    delegating(provider, context(tmp_path))

    assert all_notes(provider.requests[2]) == []
    told = notes(provider.requests[4][-1])
    assert len(told) == 1 and "bg1" in told[0] and "late" in told[0]


def wait_for_turns(ws: Any, count: int) -> None:
    for _ in range(count):
        until(ws, "turn_ended")


def test_a_finished_job_wakes_an_idle_web_session_at_most_three_times_in_a_row(
    tmp_path: Path,
) -> None:
    def started(n: int) -> list[ModelResponse]:
        return [background(f"sleep 0.3; echo {n}"), say(f"Started {n}.")]

    script = [*started(1), *started(2), *started(3), *started(4), *started(5), say("Seen 5.")]
    provider = FakeProvider(script)
    server = Server(tmp_path)
    with server.client:
        session_id = server.new_session(provider)
        with connect(server, session_id) as ws:
            handshake(ws)
            ws.send_json({"type": "prompt", "text": "Start one."})
            wait_for_turns(ws, 4)  # the prompt's turn, then a wake for each of bg1 to bg3
            time.sleep(1.0)  # bg4 finishes, but three wakes in a row are the limit
            calls = len(provider.requests)
            ws.send_json({"type": "prompt", "text": "Go on."})
            wait_for_turns(ws, 2)  # the prompt resets the count, so bg5 wakes it again

    assert calls == 8
    woken = [provider.requests[i][-1] for i in (2, 4, 6)]
    assert [user_text(m) for m in woken] == ["", "", ""]  # only Zwans's note
    assert [notes(m)[0].split("`")[1] for m in woken] == [
        "sleep 0.3; echo 1",
        "sleep 0.3; echo 2",
        "sleep 0.3; echo 3",
    ]
    go_on = provider.requests[8][-1]
    assert isinstance(go_on.content[0], TextBlock) and go_on.content[0].text == "Go on."
    assert "echo 4" in notes(go_on)[0]
    assert "echo 5" in notes(provider.requests[10][-1])[0]


def test_background_wake_off_leaves_the_note_for_the_next_prompt(tmp_path: Path) -> None:
    provider = FakeProvider([background("sleep 0.2; echo hi"), say("Started."), say("Ok.")])
    server = Server(tmp_path, background_wake=False)
    with server.client:
        session_id = server.new_session(provider)
        with connect(server, session_id) as ws:
            handshake(ws)
            ws.send_json({"type": "prompt", "text": "Start it."})
            until(ws, "turn_ended")
            time.sleep(0.6)
            calls = len(provider.requests)
            ws.send_json({"type": "prompt", "text": "And?"})
            until(ws, "turn_ended")

    assert calls == 2
    assert "echo hi" in notes(provider.requests[2][-1])[0]
