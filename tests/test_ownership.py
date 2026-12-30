"""Whose changes are whose: undo and Ship take the agent's, and leave the person's alone."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_server import AUTH, Server, _run, say, write

from zwans.checkpoints import Change, CheckpointError, Checkpoints, YoursError
from zwans.config import Config
from zwans.copies import CopyError, fork
from zwans.ownership import Edit, State, whose
from zwans.providers.fake import FakeProvider
from zwans.runtime import open_session
from zwans.shipping import ShipError, ShipFile, choose, ship, shippable

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.txt").write_text("one\n")
    (root / "mine.txt").write_text("mine\n")
    return root


@pytest.fixture
def kept(folder: Path, tmp_path: Path) -> Checkpoints:
    return Checkpoints(folder, tmp_path / "home", "s1")


async def turn(kept: Checkpoints, number: int, **files: str | None) -> None:
    """A turn that writes these files, or deletes those that are None."""
    async with kept.during(number):
        put(kept.workspace, **files)


def put(folder: Path, **files: str | None) -> None:
    for name, text in files.items():
        path = folder / f"{name}.txt"
        if text is None:
            path.unlink()
        else:
            path.write_text(text, newline="\n")  # as the agent writes, on Windows too


def test_undo_leaves_what_the_person_did_alone(folder: Path, kept: Checkpoints) -> None:
    async def go() -> list[Change]:
        await turn(kept, 1, app="two\n", made="by the agent\n")
        put(folder, mine="edited since\n", notes="new, and mine\n")
        await turn(kept, 2, app="three\n")
        put(folder, later="mine too\n")
        return await kept.restore(1)

    undone = asyncio.run(go())
    assert undone == [Change("changed", "app.txt"), Change("deleted", "made.txt")]
    assert {p.name: p.read_text() for p in folder.iterdir()} == {
        "app.txt": "one\n",
        "mine.txt": "edited since\n",
        "notes.txt": "new, and mine\n",
        "later.txt": "mine too\n",
    }


def test_a_file_both_changed_stops_the_undo_until_told_to(folder: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app="two\n", other="agent\n")
        put(folder, app="two\nand a line of mine\n")
        undo = await kept.undoing(1)
        assert [c.path for c in undo.changes] == ["app.txt", "other.txt"]
        assert undo.yours == ["app.txt"]
        with pytest.raises(YoursError, match=r"app\.txt has changed since") as stopped:
            await kept.restore(1)
        assert stopped.value.paths == ["app.txt"]
        assert (folder / "app.txt").read_text() == "two\nand a line of mine\n"
        assert (folder / "other.txt").exists()  # nothing at all was undone

        undone = await kept.restore_keeping(1, overwrite=True)
        assert (folder / "app.txt").read_text() == "one\n" and not (folder / "other.txt").exists()
        await kept.reapply(undone.before, undone.after)
        assert (folder / "app.txt").read_text() == "two\nand a line of mine\n"

    asyncio.run(go())


def test_an_edit_the_person_took_back_is_no_conflict(folder: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app="two\n")
        put(folder, app="mine\n")
        await turn(kept, 2, other="agent\n")
        put(folder, app="two\n")
        await kept.restore(1)

    asyncio.run(go())
    assert (folder / "app.txt").read_text() == "one\n"


def test_going_back_only_to_the_later_turn(folder: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app="two\n")
        put(folder, app="mine\n")
        await turn(kept, 2, app="three\n")
        await kept.restore(2)  # the person's edit was before the turn, so it's what's kept
        assert (folder / "app.txt").read_text() == "mine\n"
        with pytest.raises(YoursError):
            await kept.restore(1)

    asyncio.run(go())


def test_an_undone_turn_counts_for_nothing_and_a_redone_one_is_the_agents(
    folder: Path, kept: Checkpoints
) -> None:
    async def owners() -> dict[str, str]:
        ledger, _ = await kept.ledger()
        return {path: ledger.whose(path) for path in ledger.files}

    async def go() -> None:
        assert await owners() == {}  # it can be asked before any turn
        await turn(kept, 1, app="two\n")
        put(folder, mine="edited\n")
        undone = await kept.restore_keeping(1)
        assert await owners() == {"mine.txt": "you"}
        await kept.reapply(undone.before, undone.after)
        assert await owners() == {"app.txt": "agent", "mine.txt": "you"}
        await kept.restore(1)
        assert (folder / "app.txt").read_text() == "one\n"
        assert (folder / "mine.txt").read_text() == "edited\n"

    asyncio.run(go())


def test_a_folder_in_the_way_is_the_persons(folder: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app=None)
        (folder / "app.txt").mkdir()
        (folder / "app.txt" / "inside").write_text("mine\n")
        with pytest.raises(YoursError):
            await kept.restore(1)

    asyncio.run(go())
    assert (folder / "app.txt" / "inside").read_text() == "mine\n"


def test_a_turn_that_waited_and_work_outside_the_turns_are_the_agents(
    folder: Path, kept: Checkpoints
) -> None:
    async def go() -> dict[str, str]:
        await turn(kept, 1, app="two\n")
        put(folder, mine="while it waited\n")
        async with kept.during(1, resumed=True):
            put(folder, app="three\n")
        async with kept.working():
            put(folder, helper="a subagent's\n")
        ledger, _ = await kept.ledger()
        await kept.restore(1)
        return {path: ledger.whose(path) for path in ledger.files}

    assert asyncio.run(go()) == {"app.txt": "agent", "mine.txt": "you", "helper.txt": "agent"}
    assert sorted(p.name for p in folder.iterdir()) == ["app.txt", "mine.txt"]


def test_a_subagent_still_at_work_when_the_turn_ends(folder: Path, kept: Checkpoints) -> None:
    async def go() -> dict[str, str]:
        async with kept.during(1):
            helper = kept.working()
            await helper.__aenter__()
        put(folder, helper="written after the turn\n")
        await helper.__aexit__(None, None, None)
        put(folder, notes="mine\n")
        ledger, _ = await kept.ledger()
        return {path: ledger.whose(path) for path in ledger.files}

    assert asyncio.run(go()) == {"helper.txt": "agent", "notes.txt": "you"}


def test_sessions_from_before_turns_ends_were_noted_still_undo(
    folder: Path, kept: Checkpoints
) -> None:
    async def go() -> None:
        await kept.save(1)
        put(folder, app="two\n")
        await kept.save(2)
        put(folder, app="three\n")
        await kept.restore(1)

    asyncio.run(go())
    assert (folder / "app.txt").read_text() == "one\n"


def test_snapshots_at_once_wait_for_each_other(folder: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app="two\n")
        await asyncio.gather(turn(kept, 2, app="three\n"), *(kept.ledger() for _ in range(6)))

    asyncio.run(go())
    assert kept.problem is None


def test_only_a_snapshot_can_be_compared_with(kept: Checkpoints) -> None:
    async def go() -> None:
        await turn(kept, 1, app="two\n")
        for bad in ("--output=x", "HEAD", "0" * 40):
            with pytest.raises(CheckpointError):
                await kept.changed_since(bad)

    asyncio.run(go())


def test_undo_in_the_terminal_names_the_files_and_all_takes_them_too(
    folder: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from zwans.cli.commands import Commands, Reopen

    script = [say("Looked."), write("app.txt", "two\n"), say("Done.")]
    opened = open_session(
        Config(home=tmp_path / "home"),
        {},
        workspace=folder,
        mode="auto",
        make_provider=lambda config, model: FakeProvider(script),
    )

    async def go() -> None:
        await opened.session.send("Change it")
        await opened.session.send("And again")
        put(folder, app="mine\n")
        commands = Commands(opened)
        assert await commands.run("/undo") is None
        assert await commands.run("/undo everything") is None
        assert (folder / "app.txt").read_text() == "mine\n"
        with pytest.raises(CopyError, match=r"app\.txt changed since.*/fork 1 --keep-files"):
            await fork(opened.config, opened.id, 1)
        assert (folder / "app.txt").read_text() == "mine\n"
        assert isinstance(await commands.run("/undo all"), Reopen)
        await opened.close()

    asyncio.run(go())
    out = capsys.readouterr().out
    assert "app.txt has changed since" in out and "Nothing was undone." in out
    assert "/undo all takes them back as well" in out
    assert "/undo takes back the last turn" in out
    assert (folder / "app.txt").read_text() == "one\n"


# ---- Ship


@pytest.fixture
def project(folder: Path) -> Path:
    git(folder, "init", "--initial-branch=main")
    git(folder, "config", "user.email", "test@example.com")
    git(folder, "config", "user.name", "Test")
    git(folder, "config", "core.autocrlf", "false")
    git(folder, "add", ".")
    git(folder, "commit", "-m", "Start")
    return folder


async def files_of(kept: Checkpoints) -> dict[str, tuple[str, str]]:
    ledger, _ = await kept.ledger()
    found = await shippable(kept.workspace, ledger.files, kept.content)
    return {file.path: (file.status, file.whose) for file in found}


def test_files_are_sorted_by_whose_uncommitted_changes_they_hold(
    project: Path, kept: Checkpoints
) -> None:
    async def go() -> None:
        put(project, mine="changed before the session\n")
        await turn(kept, 1, app="two\n", mine="and by the agent\n", made="new\n")
        put(project, notes="the person's\n", made="new\nwith a line of mine\n")
        assert await files_of(kept) == {
            "app.txt": ("changed", "agent"),
            "made.txt": ("added", "both"),
            "mine.txt": ("changed", "both"),
            "notes.txt": ("added", "you"),
        }
        git(project, "add", "app.txt", "made.txt")
        git(project, "commit", "-m", "Some of it")
        put(project, app="mine now\n")
        assert await files_of(kept) == {
            "app.txt": ("changed", "you"),  # the agent's part is committed already
            "mine.txt": ("changed", "both"),
            "notes.txt": ("added", "you"),
        }

    asyncio.run(go())


def test_line_endings_git_changes_dont_look_like_the_persons_edits(
    project: Path, kept: Checkpoints
) -> None:
    git(project, "config", "core.autocrlf", "true")
    (project / "app.txt").write_bytes(b"one\r\n")  # as a checkout on Windows has it

    async def go() -> dict[str, tuple[str, str]]:
        async with kept.during(1):
            (project / "app.txt").write_bytes(b"two\r\n")
        return await files_of(kept)

    assert asyncio.run(go()) == {"app.txt": ("changed", "agent")}


@pytest.mark.skipif(sys.platform == "win32", reason="no executable bit, nor * in names")
def test_a_new_mode_ships_and_a_star_is_only_a_name(project: Path, kept: Checkpoints) -> None:
    async def go() -> None:
        async with kept.during(1):
            (project / "app.txt").chmod(0o755)
            (project / "*").write_text("a star\n")
        put(project, notes="mine\n")
        ledger, _ = await kept.ledger()
        files = await shippable(project, ledger.files, kept.content)
        chosen = choose(files, None)
        assert [file.path for file in chosen] == ["*", "app.txt"]
        await ship(project, chosen, branch="b", title="T", body="", push=False, pull_request=False)

    asyncio.run(go())
    assert git(project, "show", "--name-only", "--format=", "HEAD").split() == ["*", "app.txt"]
    assert git(project, "status", "--short") == "?? notes.txt"


def test_choosing_what_to_commit() -> None:
    files = [ShipFile("added", "a", "agent"), ShipFile("changed", "b", "both")]
    assert choose(files, None) == files[:1]
    assert choose(files, ["b"]) == files[1:]
    for paths, problem in ((["gone"], "nothing to commit in gone"), ([], "at least one file")):
        with pytest.raises(ShipError, match=problem):
            choose(files, paths)
    with pytest.raises(ShipError, match="only the agent's changes: there is b"):
        choose(files[1:], None)


def test_whose() -> None:
    state: State = ("100644", "0")
    agent, you = (Edit(by, None, state, 0, "") for by in ("agent", "you"))
    assert [whose(e) for e in ([agent], [you], [agent, you])] == ["agent", "you", "both"]


# ---- over the server


@pytest.fixture
def server(tmp_path: Path) -> Any:
    server = Server(tmp_path)
    with server.client:
        yield server


def test_the_page_ships_what_was_shown_and_only_the_agents(server: Server) -> None:
    ws = server.workspace
    git(ws, "init", "--initial-branch=main")
    git(ws, "config", "user.email", "test@example.com")
    git(ws, "config", "user.name", "Test")
    git(ws, "commit", "--allow-empty", "-m", "Start")
    session_id = server.new_session(FakeProvider([write("new.txt", "hi\n"), say("Added.")]))
    base = f"/api/sessions/{session_id}"
    before = server.client.get(f"{base}/git", headers=AUTH).json()
    assert (before["files"], before["seen"]) == ([], "")  # no turns yet
    _run(server, session_id, "Add a file")
    put(ws, notes="mine\n")
    found = server.client.get(f"{base}/git", headers=AUTH).json()
    assert [(f["path"], f["whose"]) for f in found["files"]] == [
        ("new.txt", "agent"),
        ("notes.txt", "you"),
    ]
    assert "notes.txt" not in found["draft"]["body"]

    body = {"branch": "work", "title": "Add", "push": False, "seen": found["seen"]}
    body["files"] = ["new.txt"]
    put(ws, new="hi, and a secret\n")
    moved = server.client.post(f"{base}/ship", json=body, headers=AUTH)
    assert moved.status_code == 400 and "new.txt changed since" in moved.json()["detail"]
    assert git(ws, "branch", "--show-current") == "main"
    put(ws, new="hi\n", secrets="made after looking\n")
    shipped = server.client.post(f"{base}/ship", json=body, headers=AUTH)
    assert shipped.status_code == 200, shipped.text
    assert git(ws, "show", "--name-only", "--format=", "HEAD") == "new.txt"

    also = {**body, "files": ["notes.txt"]}
    assert server.client.post(f"{base}/ship", json=also, headers=AUTH).status_code == 200
    assert git(ws, "show", "--name-only", "--format=", "HEAD") == "notes.txt"
    assert git(ws, "status", "--short") == "?? secrets.txt"


def test_the_page_asks_before_an_undo_takes_the_persons_changes(server: Server) -> None:
    session_id = server.new_session(FakeProvider([write("a.txt", "1"), say("Wrote it.")]))
    base = f"/api/sessions/{session_id}"
    _run(server, session_id, "Write a")
    put(server.workspace, a="1, and mine", notes="mine")
    undoing = server.client.get(f"{base}/undoing/1", headers=AUTH)
    assert undoing.json() == {
        "changes": [{"status": "deleted", "path": "a.txt"}],
        "yours": ["a.txt"],
    }
    assert server.client.get(f"{base}/undoing/9", headers=AUTH).status_code == 400
    refused = server.client.post(f"{base}/rewind", json={"turn": 1}, headers=AUTH)
    assert refused.status_code == 409 and "a.txt has changed since" in refused.json()["detail"]
    assert (server.workspace / "a.txt").read_text() == "1, and mine"
    body = {"turn": 1, "overwrite": True}
    server.scripts += [FakeProvider([]), FakeProvider([])]  # for the reopened sessions
    assert server.client.post(f"{base}/rewind", json=body, headers=AUTH).status_code == 200
    assert [p.name for p in server.workspace.iterdir()] == ["notes.txt"]
    assert server.client.post(f"{base}/redo", headers=AUTH).status_code == 200
    assert (server.workspace / "a.txt").read_text() == "1, and mine"


def test_the_changes_say_whose_they_are(server: Server) -> None:
    session_id = server.new_session(FakeProvider([write("a.txt", "1"), say("Wrote it.")]))
    _run(server, session_id, "Write a")
    put(server.workspace, notes="mine")
    found = server.client.get(f"/api/sessions/{session_id}/changes", headers=AUTH).json()
    assert [(c["path"], c["whose"]) for c in found["changes"]] == [
        ("a.txt", "agent"),
        ("notes.txt", "you"),
    ]
    assert json.dumps(found["diff"]).count("diff --git") == 2
