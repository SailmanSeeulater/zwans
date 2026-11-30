"""Undo and redo as a pair (redo.py), and sessions made from others: forks, exports and
imports (copies.py)."""

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from zwans import copies, usage
from zwans.checkpoints import Change, CheckpointError, Checkpoints
from zwans.cli.app import app
from zwans.cli.commands import Commands, Reopen
from zwans.config import Config
from zwans.messages import Message, RawBlock, TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.runtime import OpenedSession, open_session
from zwans.store import SessionStore

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def write(path: str, content: str, call: str = "w1") -> ModelResponse:
    block = ToolUseBlock(id=call, name="Write", input={"path": path, "content": content})
    return ModelResponse(content=[block], stop_reason="tool_use", model="m")


def say(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn", model="m")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "keep.txt").write_text("original\n")
    return root


def opened(
    config: Config, workspace: Path, script: list[ModelResponse], **kw: Any
) -> OpenedSession:
    return open_session(
        config,
        {},
        workspace=workspace,
        mode="auto",
        make_provider=lambda config, model: FakeProvider(script),
        **kw,
    )


def three_turns(config: Config, workspace: Path) -> str:
    """A saved session whose turns write a.txt, b.txt and c.txt."""
    script = [write("a.txt", "1"), say("A."), write("b.txt", "2"), say("B.")]
    script += [write("c.txt", "3"), say("C.")]
    session = opened(config, workspace, script)

    async def go() -> None:
        for prompt in ("Write a", "Write b", "Write c"):
            await session.session.send(prompt)
        await session.close()

    asyncio.run(go())
    return session.id


@needs_git
def test_reapply_brings_back_what_a_restore_took_and_keeps_other_changes(
    workspace: Path, tmp_path: Path
) -> None:
    checkpoints = Checkpoints(workspace, tmp_path / "home", "s1")

    async def go() -> tuple[list[Change], list[Change]]:
        await checkpoints.save(1)
        before = (await checkpoints.turns())[1]
        (workspace / "keep.txt").write_text("edited\n")
        (workspace / "new.txt").write_text("new\n")
        undone, after = await checkpoints.restore_keeping(1)
        (workspace / "mine.txt").write_text("written since\n")  # not the undo's
        return undone, await checkpoints.reapply(before, after)

    undone, redone = asyncio.run(go())

    assert sorted(c.path for c in undone) == ["keep.txt", "new.txt"]
    assert sorted(redone, key=lambda c: c.path) == [
        Change("changed", "keep.txt"),
        Change("added", "new.txt"),
    ]
    assert (workspace / "keep.txt").read_text() == "edited\n"
    assert (workspace / "new.txt").read_text() == "new\n"
    assert (workspace / "mine.txt").read_text() == "written since\n"


@needs_git
def test_reapply_refuses_to_overwrite_a_file_changed_since(workspace: Path, tmp_path: Path) -> None:
    checkpoints = Checkpoints(workspace, tmp_path / "home", "s1")

    async def go() -> None:
        await checkpoints.save(1)
        before = (await checkpoints.turns())[1]
        (workspace / "keep.txt").write_text("the turn's\n")
        _, after = await checkpoints.restore_keeping(1)
        (workspace / "keep.txt").write_text("mine since\n")
        await checkpoints.reapply(before, after)

    with pytest.raises(CheckpointError, match=r"keep\.txt has changed since the undo"):
        asyncio.run(go())
    assert (workspace / "keep.txt").read_text() == "mine since\n"


@needs_git
def test_undo_then_redo_in_the_chat_brings_back_the_files_and_the_turns(
    workspace: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(home=tmp_path / "home")
    session_id = three_turns(config, workspace)
    first = opened(config, workspace, [], resume=session_id)
    commands = Commands(first)

    async def undo_twice() -> tuple[object, object]:
        one = await commands.run("/undo")
        assert one == Reopen(resume=session_id, rewind=2, draft="Write c")
        await first.close()
        second = opened(config, workspace, [], resume=session_id, rewind=2)
        two = await Commands(second).run("/rewind 2")
        await second.close()
        return one, two

    asyncio.run(undo_twice())
    assert not (workspace / "b.txt").exists() and not (workspace / "c.txt").exists()

    third = opened(config, workspace, [], resume=session_id, rewind=1)
    assert third.store.last_undone(session_id) is not None
    redone = asyncio.run(Commands(third).run("/redo"))
    asyncio.run(third.close())
    assert redone == Reopen(resume=session_id, redone=True)
    assert (workspace / "b.txt").exists() and not (workspace / "c.txt").exists()

    fourth = opened(config, workspace, [], resume=session_id)
    assert fourth.session.turn == 2
    assert fourth.session.prompt_of(2) == "Write b"
    asyncio.run(Commands(fourth).run("/redo"))
    asyncio.run(fourth.close())
    assert (workspace / "c.txt").read_text() == "3"

    fifth = opened(config, workspace, [say("D.")], resume=session_id)
    assert fifth.session.turn == 3 and fifth.session.prompt_of(3) == "Write c"
    assert asyncio.run(Commands(fifth).run("/redo")) is None
    asyncio.run(fifth.session.send("Something else"))
    asyncio.run(fifth.close())

    out = capsys.readouterr().out
    assert "/redo brings it back." in out
    assert "Redid turn 2. Brought back b.txt." in out
    assert "Redid turn 3. Brought back c.txt." in out
    assert "Nothing to redo." in out
    events = (config.home / "transcripts" / f"{session_id}.jsonl").read_text()
    # The redone turns' calls are in the transcript twice, but counted once.
    assert len(usage.read_calls(config.home)) == 7
    assert events.count('"copied": true') == 4  # two calls each


@needs_git
def test_a_new_turn_forgets_what_could_be_redone(workspace: Path, tmp_path: Path) -> None:
    config = Config(home=tmp_path / "home")
    session_id = three_turns(config, workspace)
    first = opened(config, workspace, [], resume=session_id)
    asyncio.run(Commands(first).run("/undo"))
    asyncio.run(first.close())
    second = opened(config, workspace, [say("Other.")], resume=session_id, rewind=2)

    asyncio.run(second.session.send("Do something else"))

    assert second.store.last_undone(session_id) is None
    asyncio.run(second.close())


@needs_git
def test_forking_at_an_earlier_turn_puts_the_files_back_and_redo_returns_them(
    workspace: Path, tmp_path: Path
) -> None:
    config = Config(home=tmp_path / "home")
    session_id = three_turns(config, workspace)

    forked = asyncio.run(copies.fork(config, session_id, 1))

    assert forked.put_back and forked.turn == 1
    assert sorted(c.path for c in forked.changes) == ["b.txt", "c.txt"]
    assert forked.info.title == "Fork of Write a at turn 1"
    assert forked.info.id != session_id and forked.info.workspace == str(workspace.resolve())
    assert (workspace / "a.txt").exists() and not (workspace / "b.txt").exists()
    fork = opened(config, workspace, [], resume=forked.info.id)
    assert fork.session.turn == 1 and fork.session.prompt_of(1) == "Write a"
    assert [m.turn for m in fork.session.messages] == [1, 1, 1, 1]
    original = SessionStore(config.home / "sessions.db")
    assert original.get(session_id).turns == 3  # left as it was
    original.close()

    # The fork's own turns can be undone, and what forking put back can be redone.
    undoable = asyncio.run(fork.checkpoints.turns()) if fork.checkpoints else {}
    assert 1 in undoable
    asyncio.run(Commands(fork).run("/redo"))
    asyncio.run(fork.close())
    assert (workspace / "c.txt").read_text() == "3"
    again = opened(config, workspace, [], resume=forked.info.id)
    assert again.session.turn == 3
    asyncio.run(again.close())


@needs_git
def test_forking_with_the_files_kept_copies_only_the_conversation(
    workspace: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(home=tmp_path / "home")
    session_id = three_turns(config, workspace)
    first = opened(config, workspace, [], resume=session_id)

    outcome = asyncio.run(Commands(first).run("/fork 2 --keep-files"))
    asyncio.run(first.close())

    assert isinstance(outcome, Reopen) and outcome.resume not in (None, session_id)
    assert (workspace / "c.txt").exists()
    fork = opened(config, workspace, [], resume=outcome.resume)
    assert fork.session.turn == 2 and fork.store.last_undone(fork.id) is None
    assert fork.info.title == "Fork of Write a at turn 2"
    events = (config.home / "transcripts" / f"{fork.id}.jsonl").read_text()
    assert "Write b" in events and "Write c" not in events
    assert fork.meter.session_dollars == 0
    asyncio.run(fork.close())
    out = capsys.readouterr().out
    assert f"Forked into {outcome.resume}: Fork of Write a at turn 2." in out
    assert f"/resume {session_id} goes back to the original." in out


def test_a_fork_needs_a_turn_the_session_has(workspace: Path, tmp_path: Path) -> None:
    config = Config(home=tmp_path / "home", checkpoints=False)
    session = opened(config, workspace, [say("Hi.")])
    asyncio.run(session.session.send("Hello"))
    asyncio.run(session.close())

    with pytest.raises(copies.CopyError, match="has turns 1 to 1, so there's no turn 4"):
        asyncio.run(copies.fork(config, session.id, 4))
    with pytest.raises(copies.CopyError, match="No saved session starts with 'nope'"):
        asyncio.run(copies.fork(config, "nope"))
    forked = asyncio.run(copies.fork(config, session.id))
    assert not forked.put_back and forked.info.turns == 1


def test_an_export_masks_secrets_and_leaves_out_thinking(workspace: Path, tmp_path: Path) -> None:
    config = Config(home=tmp_path / "home", checkpoints=False)
    key = "sk-ant-" + "a1" * 20
    thinking = RawBlock(type="thinking", data={"thinking": "hmm", "signature": "sig"})
    reply = ModelResponse(
        content=[thinking, TextBlock(text=f"Your key is {key}.")], stop_reason="end_turn"
    )
    session = opened(config, workspace, [reply])
    asyncio.run(session.session.send(f"API_KEY={key} is mine"))
    asyncio.run(session.close())

    record = copies.export(config, session.id)

    text = json.dumps(record, ensure_ascii=False)
    assert key not in text and "•••" in text
    assert (record["format"], record["version"]) == ("zwans-session", 1)
    assert record["session"]["workspace"] == str(workspace.resolve())
    assert record["session"]["turns"] == 1 and record["session"]["chat"] is False
    reply_blocks = record["messages"][1]["content"]
    assert [b["type"] for b in reply_blocks] == ["text"]
    assert any(e["type"] == "turn_started" for e in record["events"])


def test_an_import_makes_a_new_session_that_can_be_resumed(workspace: Path, tmp_path: Path) -> None:
    config = Config(home=tmp_path / "home", checkpoints=False)
    session = opened(config, workspace, [say("Hi.")])
    asyncio.run(session.session.send("Hello there"))
    asyncio.run(session.close())
    record = copies.export(config, session.id)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    other = Config(home=tmp_path / "other-home", checkpoints=False)

    info = copies.import_session(other, record, elsewhere)
    resumed = opened(other, workspace, [say("Again.")], resume=info.id)

    assert info.id != session.id and info.title == "Hello there" and info.turns == 1
    assert info.workspace == str(elsewhere.resolve())
    assert str(workspace.resolve()) not in resumed.session.system
    assert str(elsewhere.resolve()) in resumed.session.system
    assert [m.role for m in resumed.session.messages] == ["user", "assistant"]
    assert resumed.meter.session_dollars == 0
    asyncio.run(resumed.session.send("And again"))
    asyncio.run(resumed.close())
    assert len(usage.read_calls(other.home)) == 1  # the imported call isn't counted here
    with pytest.raises(copies.NoWorkspace, match="isn't on this machine"):
        copies.import_session(
            other, {**record, "session": {**record["session"], "workspace": "/no/such"}}
        )


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"format": "something"}, "isn't a Zwans session export"),
        ({"version": 7}, "format version 7, from a newer Zwans. This one reads version 1"),
        ({"version": "1"}, "has no format version"),
        ({"messages": [{"role": "robot", "content": []}]}, r"messages\.0\.role"),
        ({"events": [{"no": "type"}]}, r"events\.0 has no type"),
    ],
)
def test_an_import_refuses_what_it_cant_read(
    tmp_path: Path, change: dict[str, Any], why: str
) -> None:
    good = {
        "format": "zwans-session",
        "version": 1,
        "session": {"model": "m", "workspace": str(tmp_path), "system": "S", "turns": 0},
        "messages": [Message(role="user", content=[TextBlock(text="hi")], turn=1).model_dump()],
        "events": [],
    }
    config = Config(home=tmp_path / "home")

    with pytest.raises(copies.CopyError, match=why):
        copies.import_session(config, {**good, **change})
    assert (
        not (config.home / "sessions.db").exists()
        or not SessionStore(config.home / "sessions.db").recent()
    )


def test_export_and_import_from_the_command_line(workspace: Path, tmp_path: Path) -> None:
    env = {"ZWANS_HOME": str(tmp_path / "home")}
    config = Config(home=tmp_path / "home", checkpoints=False)
    session = opened(config, workspace, [say("Hi.")])
    asyncio.run(session.session.send("Hello"))
    asyncio.run(session.close())
    runner = CliRunner()

    exported = runner.invoke(app, ["session", "export", session.id], env=env)
    file = tmp_path / "s.json"
    file.write_text(exported.stdout)
    imported = runner.invoke(app, ["session", "import", str(file)], env=env)
    future = tmp_path / "future.json"
    future.write_text(json.dumps({**json.loads(exported.stdout), "version": 2}))
    refused = runner.invoke(app, ["session", "import", str(future)], env=env)
    forked = runner.invoke(app, ["session", "fork", session.id], env=env)

    assert exported.exit_code == 0, exported.output
    assert json.loads(exported.stdout)["session"]["id"] == session.id
    assert imported.exit_code == 0, imported.output
    assert "Imported as " in imported.output and "Hello (1 turns)" in imported.output
    assert refused.exit_code == 2 and "format version 2, from a newer Zwans" in refused.output
    assert forked.exit_code == 0, forked.output
    assert "Fork of Hello at turn 1" in forked.output
