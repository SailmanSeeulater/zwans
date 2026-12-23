import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zwans.checkpoints import Change
from zwans.cli.app import app
from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.races import (
    Checked,
    Lane,
    Race,
    RaceError,
    agent_name,
    copy_project,
    keep,
    label,
    load,
    recent,
    save,
    sides,
)


def test_a_copy_has_the_files_and_history_links_dependencies_and_skips_caches(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "app.py").write_text("print(1)\n")
    (project / ".git").mkdir()
    (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (project / "node_modules" / "left-pad").mkdir(parents=True)
    (project / "web" / "node_modules").mkdir(parents=True)
    (project / "src" / "__pycache__").mkdir()
    (project / "src" / "__pycache__" / "app.pyc").write_bytes(b"\0")

    copy = tmp_path / "copy"
    copy_project(project, copy)

    assert (copy / "src" / "app.py").read_text() == "print(1)\n"
    assert (copy / ".git" / "HEAD").exists()
    assert (copy / "node_modules").is_symlink()
    assert (copy / "node_modules").resolve() == (project / "node_modules").resolve()
    assert (copy / "web" / "node_modules").is_symlink()
    assert not (copy / "src" / "__pycache__").exists()


def test_keeping_a_result_copies_its_changes_back_and_deletes_what_it_deleted(
    tmp_path: Path,
) -> None:
    project, copy = tmp_path / "project", tmp_path / "copy"
    for folder in (project, copy):
        folder.mkdir()
        (folder / "old.txt").write_text("old\n")
    (project / "gone.txt").write_text("x\n")
    (copy / "old.txt").write_text("new\n")
    (copy / "pkg").mkdir()
    (copy / "pkg" / "added.py").write_text("x = 1\n")
    race = Race(id="r", prompt="p", workspace=str(project), created_at="now")
    lane = Lane(model="m", folder=str(copy))
    changes = [
        Change("changed", "old.txt"),
        Change("added", "pkg/added.py"),
        Change("deleted", "gone.txt"),
    ]

    kept = keep(race, lane, changes)

    assert kept == changes
    assert (project / "old.txt").read_text() == "new\n"
    assert (project / "pkg" / "added.py").read_text() == "x = 1\n"
    assert not (project / "gone.txt").exists()
    with pytest.raises(RaceError, match="outside the project"):
        keep(race, lane, [Change("changed", "../escape.txt")])


def test_a_race_is_saved_and_loaded(tmp_path: Path) -> None:
    race = Race(id="20261122-1200-abcd", prompt="Fix it", workspace="/w", created_at="now")
    race.lanes.append(Lane(model="a", folder="/a", session_id="s1"))
    save(tmp_path, race)

    assert load(tmp_path, race.id) == race
    with pytest.raises(RaceError):
        load(tmp_path, "missing")
    with pytest.raises(RaceError):
        load(tmp_path, "../etc")


def test_each_side_gets_its_own_or_a_shared_model_and_agent_type() -> None:
    assert sides([], "m") == ["m", "m"]
    assert sides(["x"], "m") == ["x", "x"]
    assert sides(["x", "y"], "m") == ["x", "y"]
    with pytest.raises(RaceError, match="at most 2"):
        sides(["x", "y", "z"], "m")
    assert [agent_name(name) for name in (None, "", "off", "None", " coder ")] == [
        "",
        "",
        "",
        "",
        "coder",
    ]
    assert label(Lane(model="m", folder="/a", agent="coder")) == "m as coder"
    assert label(Lane(model="m", folder="/a")) == "m"


def test_a_race_keeps_its_check_and_what_it_said_about_each_side(tmp_path: Path) -> None:
    race = Race(id="r1", prompt="Fix it", workspace="/w", created_at="now", check="pytest -q")
    race.lanes.append(
        Lane(
            model="a",
            folder="/a",
            agent="reviewer",
            checked=Checked(exit_code=1, output="1 failed", at="now"),
        )
    )
    race.lanes.append(Lane(model="b", folder="/b"))
    save(tmp_path, race)

    loaded = load(tmp_path, race.id)

    assert loaded == race
    assert loaded.lanes[0].checked is not None and not loaded.lanes[0].checked.passed
    assert loaded.lanes[1].checked is None


READER = """---
name: reader
description: Reads the code and changes nothing.
permissions: read-only
---
Only read.
"""


def _script(tmp_path: Path, *responses: ModelResponse) -> Path:
    path = tmp_path / "script.json"
    path.write_text(json.dumps([r.model_dump(mode="json") for r in responses]))
    return path


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_zwans_race_runs_two_agent_types_and_judges_both_with_the_check(tmp_path: Path) -> None:
    workspace = tmp_path / "work"
    (workspace / ".zwans" / "agents").mkdir(parents=True)
    (workspace / ".zwans" / "agents" / "reader.md").write_text(READER)
    write = ToolUseBlock(id="w1", name="Write", input={"path": "hello.txt", "content": "hi\n"})
    # Both sides replay this: the reader's write is refused, the other side's isn't.
    script = _script(
        tmp_path,
        ModelResponse(content=[write], stop_reason="tool_use"),
        ModelResponse(content=[TextBlock(text="Done.")], stop_reason="end_turn"),
    )
    home = tmp_path / "home"

    result = CliRunner().invoke(
        app,
        [
            "race",
            "Write hello.txt",
            "-w",
            str(workspace),
            "--agent",
            "reader",
            "--agent",
            "off",
            "--check",
            "test -f hello.txt",
            "--mode",
            "auto",
            "--budget",
            "1",
            "--fake-script",
            str(script),
        ],
        env={"ZWANS_HOME": str(home)},
    )

    assert result.exit_code == 0, result.output
    [saved] = recent(home)
    a, b = saved.lanes
    assert (a.agent, b.agent) == ("reader", "")
    assert saved.check == "test -f hello.txt" and saved.budget == 1
    assert a.checked is not None and not a.checked.passed
    assert b.checked is not None and b.checked.passed
    assert not (Path(a.folder) / "hello.txt").exists()
    assert (Path(b.folder) / "hello.txt").read_text() == "hi\n"
    assert not (workspace / "hello.txt").exists()  # the project itself is untouched
    assert "as reader" in result.output
    assert "check failed (exit 1)" in result.output and "check passed" in result.output


def test_zwans_race_refuses_an_agent_type_that_isnt_there(tmp_path: Path) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    script = _script(tmp_path)

    result = CliRunner().invoke(
        app,
        ["race", "Hi", "-w", str(workspace), "--agent", "nobody", "--fake-script", str(script)],
        env={"ZWANS_HOME": str(tmp_path / "home")},
    )

    assert result.exit_code == 2
    assert "no agent type called nobody" in result.output
    assert recent(tmp_path / "home") == []
    assert not list((tmp_path / "home" / "races").glob("*/a"))


def test_a_race_can_be_read_while_its_being_saved(tmp_path: Path) -> None:
    race = Race(id="r1", prompt="Fix it " * 20_000, workspace="/w", created_at="now")
    save(tmp_path, race)

    def keep_saving() -> None:
        for _ in range(200):
            save(tmp_path, race)

    with ThreadPoolExecutor(1) as pool:
        saving = pool.submit(keep_saving)
        while not saving.done():
            assert load(tmp_path, "r1").prompt == race.prompt
        saving.result()
