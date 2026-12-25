import json
import os
import plistlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from zwans.cli import schedule as schedule_cli
from zwans.cli.app import app
from zwans.schedules import (
    Scheduled,
    ScheduleError,
    add,
    crontab_line,
    due,
    get,
    launch_agent,
    load,
    outcome,
    remove,
    run_argv,
    run_now,
    running,
    tick,
)

START = datetime(2027, 3, 1, 8, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "UTC")  # schedules run on this machine's clock


def make(home: Path, tmp_path: Path, cron: str = "0 9 * * *", **kwargs: Any) -> Scheduled:
    name = kwargs.pop("name", "tests")
    return add(home, name, cron, "Run the tests", tmp_path, now=START, **kwargs)


def test_adding_checks_what_it_is_given_and_keeps_it_private(tmp_path: Path) -> None:
    home = tmp_path / "home"
    item = make(home, tmp_path)
    assert item.workspace == str(tmp_path.resolve()) and item.mode == "ask" and item.budget == 1
    assert get(home, "tests") == item
    if sys.platform != "win32":  # no such file modes there
        assert (home / "schedules.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(ScheduleError, match="already"):
        make(home, tmp_path)
    with pytest.raises(ScheduleError, match="5 fields"):
        make(home, tmp_path, cron="every morning", name="bad")
    with pytest.raises(ScheduleError, match="lowercase"):
        make(home, tmp_path, name="Bad Name")
    with pytest.raises(ScheduleError, match="isn't a folder"):
        add(home, "x", "0 9 * * *", "go", tmp_path / "missing")
    with pytest.raises(ScheduleError, match="more than 0"):
        make(home, tmp_path, name="free", budget=0)
    assert remove(home, "tests") == []
    with pytest.raises(ScheduleError, match="no schedule called tests"):
        remove(home, "tests")


def test_a_run_comes_due_once_and_missed_ones_are_one_run(tmp_path: Path) -> None:
    item = make(tmp_path / "home", tmp_path)
    assert due(item, START + timedelta(minutes=59)) is None
    at_nine = due(item, START + timedelta(hours=1))
    assert at_nine == datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
    item.last_run = at_nine
    assert due(item, START + timedelta(hours=2)) is None
    # Asleep for three days: one run on waking, recorded as the latest one missed.
    woke = START + timedelta(days=3, hours=5)
    missed = due(item, woke)
    assert missed is not None and missed <= woke and missed > woke - timedelta(days=1)
    item.paused = True
    assert due(item, woke) is None


def test_tick_starts_whats_due_and_records_it(tmp_path: Path) -> None:
    home = tmp_path / "home"
    make(home, tmp_path, cron="*/5 * * * *", name="often")
    make(home, tmp_path, cron="0 0 1 1 *", name="yearly")
    started: list[str] = []
    notes = tick(home, START + timedelta(minutes=6), lambda item: started.append(item.name))
    assert started == ["often"] and notes == ["often: started"]
    assert load(home)[0].last_run is not None
    assert tick(home, START + timedelta(minutes=7), lambda item: started.append(item.name)) == []


def test_a_run_still_going_isnt_started_again(tmp_path: Path) -> None:
    home = tmp_path / "home"
    make(home, tmp_path, cron="* * * * *", name="busy")
    (home / "schedule-runs").mkdir(parents=True)
    (home / "schedule-runs" / "busy.pid").write_text(str(os.getpid()))  # alive: this process
    assert running(home, "busy")
    started: list[str] = []
    notes = tick(home, START + timedelta(minutes=2), lambda item: started.append(item.name))
    assert started == [] and notes == ["busy: skipped, the last run is still going"]
    (home / "schedule-runs" / "busy.pid").write_text("999999999")  # long gone
    assert not running(home, "busy")


def test_a_run_is_unattended_budgeted_and_from_zwans_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    item = make(home, tmp_path, name="check", mode="auto", model="ollama/qwen3:8b", budget=0.5)
    assert run_argv(item, ["zwans"]) == [
        "zwans", "run", "Run the tests", "-w", str(tmp_path.resolve()), "--mode", "auto",
        "--model", "ollama/qwen3:8b", "--schedule", "check",
    ]  # fmt: skip
    refusing = item.model_copy(update={"on_ask": "refuse"})
    assert "--schedule" not in run_argv(refusing, ["zwans"])
    # A stand-in for zwans that reports what it was given.
    fake = tmp_path / "fake_zwans.py"
    fake.write_text(
        "import json, os, sys\n"
        "print(json.dumps({'cwd': os.getcwd(), 'budget': os.environ.get('ZWANS_BUDGET'),"
        " 'stdin_tty': sys.stdin.isatty(), 'stdin': sys.stdin.read()}))\n"
        "print('To continue it: zwans --resume 20270301-0900-abcd')\n"
        "sys.exit(1)\n"
    )
    log = home / "schedule-logs" / "check" / "a.log"
    code, session = run_now(
        home,
        item,
        run_argv(item, [sys.executable, str(fake)]),
        log,
        {"PATH": os.environ["PATH"]},
    )
    assert code == 1 and session == "20270301-0900-abcd"
    said = json.loads(log.read_text().splitlines()[1])
    # Windows calls NUL, which DEVNULL opens, a terminal; it gives nothing all the same.
    tty = sys.platform == "win32"
    assert said == {"cwd": str(home.resolve()), "budget": "0.5", "stdin_tty": tty, "stdin": ""}
    assert not (home / "schedule-runs" / "check.pid").exists()
    assert outcome(item, code, session) == (
        "Stopped early (exit 1): Run the tests. zwans --resume 20270301-0900-abcd"
    )
    assert outcome(item, 0, "") == "Done: Run the tests"


def test_the_background_job_carries_no_keys(tmp_path: Path) -> None:
    plist = plistlib.loads(
        launch_agent(["/py", "-m", "zwans"], tmp_path, "/usr/bin:/bin", {"ZWANS_HOME": "/h"})
    )
    assert plist["ProgramArguments"] == ["/py", "-m", "zwans", "schedule", "tick"]
    assert plist["StartInterval"] == 60
    assert plist["EnvironmentVariables"] == {"PATH": "/usr/bin:/bin", "ZWANS_HOME": "/h"}
    if sys.platform == "win32":
        return  # cron is Linux's, with Linux paths
    assert crontab_line(["/py", "-m", "zwans"], Path("/home/me/.zwans")).startswith(
        "* * * * * cd /home/me/.zwans && /py -m zwans schedule tick"
    )


# -- the commands


@pytest.fixture
def background(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The background job, stood in for: tests never touch launchd or crontab."""
    calls: list[str] = []
    monkeypatch.setattr(schedule_cli, "_ensure_background", lambda home: calls.append("ensure"))
    monkeypatch.setattr(schedule_cli, "_stop_background", lambda home: calls.append("stop"))
    return calls


def test_the_commands_add_list_and_remove(tmp_path: Path, background: list[str]) -> None:
    env = {"ZWANS_HOME": str(tmp_path / "home"), "TZ": "UTC"}
    runner = CliRunner()
    added = runner.invoke(
        app, ["schedule", "add", "0 9 * * 1-5", "Run the tests", "-w", str(tmp_path)], env=env
    )
    assert added.exit_code == 0, added.output
    assert "Added run-the-tests" in added.output and "ask, $1 a run" in added.output
    assert "next:" in added.output and background == ["ensure"]
    assert "auto:" not in added.output  # the warning is for auto only

    again = runner.invoke(
        app,
        ["schedule", "add", "0 9 * * *", "Run the tests", "-w", str(tmp_path), "--mode", "auto"],
        env=env,
    )
    assert "Added run-the-tests-2" in again.output and "nobody watching" in again.output

    listed = runner.invoke(app, ["schedule", "list"], env=env)
    assert "run-the-tests:" in listed.output and "run-the-tests-2:" in listed.output
    assert "not run yet" in listed.output

    assert runner.invoke(app, ["schedule", "remove", "run-the-tests"], env=env).exit_code == 0
    assert background == ["ensure", "ensure"]  # one is left, so the job stays
    assert runner.invoke(app, ["schedule", "remove", "run-the-tests-2"], env=env).exit_code == 0
    assert background[-1] == "stop"
    assert "No schedules" in runner.invoke(app, ["schedule", "list"], env=env).output


def test_the_commands_say_whats_wrong_and_change_nothing(
    tmp_path: Path, background: list[str]
) -> None:
    env = {"ZWANS_HOME": str(tmp_path / "home")}
    runner = CliRunner()
    bad_cron = runner.invoke(app, ["schedule", "add", "hourly", "go", "-w", str(tmp_path)], env=env)
    bad_mode = runner.invoke(
        app, ["schedule", "add", "0 9 * * *", "go", "-w", str(tmp_path), "--mode", "yolo"], env=env
    )
    missing = runner.invoke(app, ["schedule", "remove", "nothing"], env=env)
    assert bad_cron.exit_code == 2 and "5 fields" in bad_cron.output
    assert bad_mode.exit_code == 2 and "read-only, ask or auto" in bad_mode.output
    assert missing.exit_code == 2 and "no schedule called nothing" in missing.output
    assert background == [] and load(tmp_path / "home") == []
