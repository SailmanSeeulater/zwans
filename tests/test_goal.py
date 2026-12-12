import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from test_server import Server, connect, handshake, say, until

from zwans import copies
from zwans.budget import Budget
from zwans.cli.commands import Commands
from zwans.cli.render import Renderer
from zwans.config import Config
from zwans.events import Event, GoalChanged, ToolResult
from zwans.goal import DEFAULT_ROUNDS, Goal, GoalError, command, run_goal
from zwans.loop import user_text
from zwans.messages import Message, TextBlock, ToolUseBlock
from zwans.pricing import CostMeter
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.runtime import OpenedSession, open_session
from zwans.session import Session
from zwans.store import SessionStore
from zwans.tools.base import ToolContext
from zwans.tools.goal import GoalTool
from zwans.tools.task import TaskTool


def reply(text: str, output_tokens: int = 0) -> ModelResponse:
    return ModelResponse(
        content=[TextBlock(text=text)],
        stop_reason="end_turn",
        output_tokens=output_tokens,
        model="claude-opus-5-5",
    )


def mark(status: str, reason: str, call: str = "g1") -> ModelResponse:
    block = ToolUseBlock(id=call, name="Goal", input={"status": status, "reason": reason})
    return ModelResponse(content=[block], stop_reason="tool_use", model="claude-opus-5-5")


def session_with(
    ctx: ToolContext, script: list[ModelResponse], seen: list[Event] | None = None
) -> tuple[Session, FakeProvider]:
    provider = FakeProvider(script)
    listeners = [seen.append] if seen is not None else []
    return Session(provider, [GoalTool()], ctx, "S", listeners=listeners), provider


def last_texts(message: Message) -> list[str]:
    return [b.text for b in message.content if isinstance(b, TextBlock)]


def status(session: Session) -> str:
    """The goal's status, read afresh: a command may have changed it."""
    return session.goal.status if session.goal is not None else "none"


def results(seen: list[Event]) -> list[ToolResult]:
    return [e for e in seen if isinstance(e, ToolResult)]


def opened(
    config: Config, workspace: Path, script: list[ModelResponse], **kw: Any
) -> OpenedSession:
    return open_session(
        config,
        {},
        workspace=workspace,
        mode="auto",
        make_provider=lambda config, model: FakeProvider(script),
        ask_later=True,  # someone is there, so the session has the Goal tool
        **kw,
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


def test_a_goal_is_set_shown_paused_resumed_resized_and_cleared(ctx: ToolContext) -> None:
    seen: list[Event] = []
    session, _ = session_with(ctx, [], seen)

    assert "No goal." in command(session, "").said
    assert command(session, "Migrate the settings page").run
    assert session.goal == Goal("Migrate the settings page")
    shown = command(session, "").said
    assert "Goal (active): Migrate the settings page" in shown and "/goal pause" in shown
    with pytest.raises(GoalError, match="/goal clear"):
        command(session, "Something else")

    assert not command(session, "pause").run and status(session) == "paused"
    with pytest.raises(GoalError, match="no active goal"):
        command(session, "pause")
    with pytest.raises(GoalError, match="/goal clear"):
        command(session, "Something else")  # a paused goal isn't finished either
    assert not command(session, "rounds 3").run and session.goal.max_rounds == 3
    with pytest.raises(GoalError, match="from 1 to 50"):
        command(session, "rounds 51")
    assert command(session, "resume").run and status(session) == "active"

    command(session, "clear")
    assert session.goal is None
    for argument, problem in (("resume", "no goal"), ("clear", "no goal"), ("rounds 4", "no goal")):
        with pytest.raises(GoalError, match=problem):
            command(session, argument)
    statuses = [(e.status, e.max_rounds) for e in seen if isinstance(e, GoalChanged)]
    assert statuses == [
        ("active", DEFAULT_ROUNDS),
        ("paused", DEFAULT_ROUNDS),
        ("paused", 3),
        ("active", 3),
        ("cleared", DEFAULT_ROUNDS),
    ]


def test_only_the_bare_words_are_commands_and_longer_text_is_an_objective(
    ctx: ToolContext,
) -> None:
    session, _ = session_with(ctx, [])
    command(session, "clear out the old fixtures")
    assert session.goal is not None and session.goal.objective == "clear out the old fixtures"
    command(session, "clear")
    command(session, "rounds of review for the parser")
    assert session.goal is not None and session.goal.objective.startswith("rounds of review")


def test_a_session_without_the_goal_tool_refuses_a_goal(ctx: ToolContext) -> None:
    session = Session(FakeProvider([]), [], ctx, "S", listeners=[])
    with pytest.raises(GoalError, match="no Goal tool"):
        command(session, "Do it all")
    assert session.goal is None


def test_rounds_end_when_the_model_marks_the_goal_complete(ctx: ToolContext) -> None:
    seen: list[Event] = []
    script = [reply("Started."), mark("complete", "Moved all three forms."), reply("Done.")]
    session, provider = session_with(ctx, script, seen)
    command(session, "Migrate the forms")

    assert asyncio.run(run_goal(session)) == "complete"

    assert session.goal is not None and session.goal.reason == "Moved all three forms."
    assert session.goal.rounds_used == 2 and len(provider.requests) == 3
    first, again = provider.requests[0][-1], provider.requests[1][-1]
    assert last_texts(first)[0] == "Migrate the forms"
    assert "isn't marked complete yet (round 2 of 10)" in last_texts(again)[0]
    with pytest.raises(GoalError, match="already complete"):
        command(session, "resume")
    assert command(session, "A new goal").run  # a finished goal is replaced


def test_blocked_is_refused_in_the_first_round_and_accepted_in_the_second(
    ctx: ToolContext,
) -> None:
    seen: list[Event] = []
    script = [
        mark("blocked", "Too hard.", "g1"),
        reply("Tried."),
        mark("blocked", "Needs the staging password.", "g2"),
        reply("Stuck."),
    ]
    session, _ = session_with(ctx, script, seen)
    command(session, "Deploy to staging")

    assert asyncio.run(run_goal(session)) == "blocked"

    refused, accepted = results(seen)
    assert refused.is_error and "first round" in refused.content
    assert not accepted.is_error
    assert session.goal is not None and session.goal.reason == "Needs the staging password."


def test_rounds_stop_after_max_rounds_and_resume_gives_as_many_more(ctx: ToolContext) -> None:
    seen: list[Event] = []
    session, provider = session_with(ctx, [reply("1."), reply("2."), reply("3.")], seen)
    command(session, "Tidy the docs")
    command(session, "rounds 2")

    assert asyncio.run(run_goal(session)) == "rounds"
    assert session.goal is not None and session.goal.status == "active"
    assert "2 rounds ran out" in [e for e in seen if isinstance(e, GoalChanged)][-1].detail

    command(session, "rounds 1")
    command(session, "resume")
    assert asyncio.run(run_goal(session)) == "rounds"
    assert session.goal.rounds_used == 3 and len(provider.requests) == 3
    assert "round 1 of 1" in last_texts(provider.requests[2][-1])[0]


def test_a_turn_that_stops_early_ends_the_rounds_and_leaves_the_goal_active(
    ctx: ToolContext,
) -> None:
    meter = CostMeter()
    provider = FakeProvider([reply("Expensive.", output_tokens=200_000), reply("Never sent.")])
    session = Session(provider, [GoalTool()], ctx, "S", listeners=[meter.on_event])
    session.limit = Budget(meter, dollars=0.01).exceeded
    command(session, "Rewrite everything")

    assert asyncio.run(run_goal(session)) == "budget"
    assert session.goal is not None and session.goal.status == "active"
    assert len(provider.requests) == 1


def test_the_note_rides_with_every_prompt_while_the_goal_is_active(ctx: ToolContext) -> None:
    seen: list[Event] = []
    script = [reply("Round one."), reply("Sure."), mark("complete", "All done."), reply("Ok.")]
    script.append(reply("Plain."))
    session, provider = session_with(ctx, script, seen)
    command(session, "Port the CLI")
    command(session, "rounds 1")
    asyncio.run(run_goal(session))

    # The person's own message while the goal is active: one turn, the note with it, and a
    # Goal call in it counts.
    assert asyncio.run(session.send("What's left?")) == "end_turn"
    assert asyncio.run(session.send("Finish it")) == "end_turn"
    assert session.goal is not None and session.goal.status == "complete"
    assert len(provider.requests) == 4  # nothing carried on by itself
    asyncio.run(session.send("Thanks"))  # once it's complete, no note

    notes = [
        [t for t in last_texts(request[-1]) if t.startswith("<goal>")]
        for request in provider.requests
        if request[-1].role == "user" and isinstance(request[-1].content[0], TextBlock)
    ]
    assert [len(n) for n in notes] == [1, 1, 1, 0]
    assert "Port the CLI" in notes[0][0] and "call the Goal tool" in notes[0][0]
    assert user_text(provider.requests[1][-1]) == "What's left?"


def test_the_goal_tool_refuses_without_an_active_goal_and_wants_a_reason(
    ctx: ToolContext,
) -> None:
    seen: list[Event] = []
    script = [mark("complete", "Did it.", "g1"), reply("Hm."), mark("complete", " ", "g2")]
    script.append(reply("Hm."))
    session, _ = session_with(ctx, script, seen)
    asyncio.run(session.send("Do the thing"))
    command(session, "Do the thing")
    command(session, "pause")
    asyncio.run(session.send("Carry on"))  # paused: there's no active goal either
    with_reason, without = results(seen)
    assert with_reason.is_error and "no active goal" in with_reason.content
    assert without.is_error and "no active goal" in without.content

    seen.clear()
    session, _ = session_with(ctx, [mark("complete", ""), reply("Hm.")], seen)
    session.goal = Goal("Do the thing")
    asyncio.run(session.send("Go"))
    assert results(seen)[0].is_error and "what was done" in results(seen)[0].content


def test_subagents_do_not_get_the_goal_tool() -> None:
    task = TaskTool()
    kept = task._tools([GoalTool(), task], None)
    assert [tool.name for tool in kept] == []


def test_a_goal_is_saved_and_comes_back_paused_when_the_session_is_opened_again(
    workspace: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(home=tmp_path / "home")
    script = [reply("Working."), reply("Still working.")]
    first = opened(config, workspace, script, listeners=[Renderer().on_event])
    commands = Commands(first)

    async def go() -> None:
        await commands.run("/goal rounds 2")  # no goal yet: refused
        await commands.run("/goal Port the CLI\nto the new parser")
        await first.close()

    asyncio.run(go())
    out = capsys.readouterr().out
    assert "There's no goal yet" in out and "[goal: Round 2 of 10.]" in out
    assert "[goal: The turn ended early (error)" in out  # the script ran out

    again = opened(config, workspace, [], resume=first.id)
    goal = again.session.goal
    assert goal is not None and goal.objective == "Port the CLI\nto the new parser"
    assert goal.status == "paused" and goal.rounds_used == 3
    assert again.store.get(again.id).goal == goal.as_dict()  # saved as paused
    asyncio.run(Commands(again).run("/goal"))
    assert "Goal (paused): Port the CLI" in capsys.readouterr().out
    asyncio.run(again.close())


def test_a_fork_and_an_import_keep_the_goal_paused(workspace: Path, tmp_path: Path) -> None:
    config = Config(home=tmp_path / "home")
    first = opened(config, workspace, [reply("One.")])

    async def go() -> None:
        first.session.goal = Goal("Ship the release")
        await first.session.send("Start")
        first.session.emit(first.session.goal.changed("Set."))
        await first.close()

    asyncio.run(go())
    assert SessionStore(config.home / "sessions.db").get(first.id).goal == {
        "objective": "Ship the release",
        "status": "active",
        "reason": "",
        "rounds_used": 0,
        "max_rounds": DEFAULT_ROUNDS,
    }

    forked = asyncio.run(copies.fork(config, first.id))
    assert Goal.from_dict(forked.info.goal) == Goal("Ship the release", status="paused")

    exported = copies.export(config, first.id)
    assert exported["version"] == 1 and exported["session"]["goal"]["status"] == "active"
    imported = copies.import_session(config, exported)
    assert Goal.from_dict(imported.goal) == Goal("Ship the release", status="paused")
    del exported["session"]["goal"]  # an export from before goals
    assert copies.import_session(config, exported).goal is None


def test_an_older_database_without_goals_still_opens(tmp_path: Path) -> None:
    path = tmp_path / "sessions.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL, workspace TEXT NOT NULL, model TEXT NOT NULL,"
        " system TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',"
        " turns INTEGER NOT NULL DEFAULT 0, usage TEXT NOT NULL DEFAULT '{}',"
        " name TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0);"
        "INSERT INTO sessions (id, created_at, updated_at, workspace, model, system, title)"
        " VALUES ('old', 'x', 'x', '/w', 'm', 'S', 'Before goals');"
    )
    old.commit()
    old.close()

    store = SessionStore(path)
    assert store.get("old").goal is None
    store.set_goal("old", Goal("Now one").as_dict())
    assert Goal.from_dict(SessionStore(path).get("old").goal) == Goal("Now one")
    assert Goal.from_dict({"objective": "x", "status": "lost"}) is None


def test_a_goal_over_the_websocket(tmp_path: Path) -> None:
    server = Server(tmp_path)
    provider = FakeProvider([say("Looked."), mark("complete", "Wrote it."), say("Done.")])
    with server.client:
        session_id = server.new_session(provider)
        with connect(server, session_id) as ws:
            status, _ = handshake(ws)
            assert status["goal"] is None
            ws.send_json({"type": "goal", "argument": "resume"})
            refused = until(ws, "server_error")[-1]
            ws.send_json({"type": "goal", "argument": "Write a.txt"})
            seen = until(ws, "turn_ended") + until(ws, "turn_ended")
            final = until(ws, "status")[-1]
            while final["running"]:
                final = until(ws, "status")[-1]

    assert "no goal to resume" in refused["message"]
    changes = [(m["status"], m["rounds_used"]) for m in seen if m["type"] == "goal_changed"]
    assert changes == [("active", 0), ("active", 1), ("active", 2), ("complete", 2)]
    assert final["goal"]["reason"] == "Wrote it."
