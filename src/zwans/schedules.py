"""Scheduled runs: Zwans doing a task on a cron schedule, with nobody watching.

`zwans schedule add "0 9 * * 1-5" "Run the tests and tell me what broke" -w ~/code/app`
keeps the schedule in ~/.zwans/schedules.json. Once a minute, a background job (a launchd
agent on macOS, a crontab line on Linux) runs `zwans schedule tick`, which starts each
schedule that has come due as its own process: `zwans run` on the task, in the workspace,
with its output in ~/.zwans/schedule-logs. Each run is a saved session, so it can be
resumed, and a desktop notification says how it went.

Nobody is there to answer, so it's held in:
- A run that comes to something the policy would ask about stops there, saves its place and
  sends a notification. `zwans schedule answer <name>` shows what it wants to do, and the
  run goes on once it's answered, however much later (waiting.py). Nothing runs meanwhile,
  not even the schedule's next runs. A schedule can say to refuse such things instead.
- The mode is `ask` unless the schedule says otherwise: it reads and searches, and changes
  nothing unasked that a rule doesn't allow. `auto` lets it edit files and run local
  commands in its workspace; network commands still ask.
- Each run has a budget, $1 unless the schedule says otherwise, so a paid model can't run
  up a bill while you're away.
- A run doesn't start while the schedule's last one is still going.
- It runs from Zwans's home, not the workspace, and the background job is given PATH and
  where Zwans's home is, never a key: keys come from ~/.zwans/.env as in any session.
- A machine that slept through runs does one when it wakes, not one for each it missed.
"""

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from zwans.executor.local import pid_alive
from zwans.policy.engine import Approval
from zwans.store import SessionStore
from zwans.tools.base import ToolError
from zwans.tools.cron import local_zone, next_runs, parse
from zwans.waiting import EXIT_REFUSED, EXIT_WAITING, Waiting

if sys.platform != "win32":
    import fcntl

STORE = "schedules.json"
LOGS = "schedule-logs"
RUNNING = "schedule-runs"
KEEP_LOGS = 20  # per schedule
DEFAULT_BUDGET = 1.0
REMIND_AFTER = timedelta(hours=23)  # so a daily schedule reminds you each day
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
RESUME = re.compile(r"zwans --resume (\S+)")
Mode = Literal["read-only", "ask", "auto"]
OnAsk = Literal["wait", "refuse"]


class ScheduleError(Exception):
    pass


class Scheduled(BaseModel):
    name: str
    cron: str
    task: str
    workspace: str  # absolute
    mode: Mode = "ask"
    model: str | None = None
    budget: float = Field(default=DEFAULT_BUDGET, ge=0)
    created: datetime
    last_run: datetime | None = None  # the scheduled time of the last run started
    paused: bool = False
    # What a run does at something that needs approval: wait for the answer, or go on without.
    on_ask: OnAsk = "wait"
    reminded: datetime | None = None  # when you were last told that a run still waits


# -- the store


def load(home: Path) -> list[Scheduled]:
    path = home / STORE
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Scheduled.model_validate(item) for item in data]
    except (ValueError, TypeError) as exc:
        raise ScheduleError(f"{path} isn't a list of schedules: {exc}") from exc


def save(home: Path, schedules: list[Scheduled]) -> None:
    """Written whole and then moved into place, readable only by you."""
    home.mkdir(parents=True, exist_ok=True)
    path = home / STORE
    temporary = path.with_suffix(".json.tmp")
    data = [s.model_dump(mode="json") for s in schedules]
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


@contextlib.contextmanager
def locked(home: Path) -> Iterator[None]:
    """Held while the store is read and changed, so a tick and an add don't race."""
    home.mkdir(parents=True, exist_ok=True)
    with (home / "schedules.lock").open("w") as handle:
        if sys.platform != "win32":
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def add(
    home: Path,
    name: str,
    cron: str,
    task: str,
    workspace: Path,
    mode: Mode = "ask",
    model: str | None = None,
    budget: float = DEFAULT_BUDGET,
    now: datetime | None = None,
    on_ask: OnAsk = "wait",
) -> Scheduled:
    if not NAME.match(name):
        raise ScheduleError(
            f"{name!r} can't name a schedule: use lowercase letters, digits and dashes, as "
            "morning-tests."
        )
    if not task.strip():
        raise ScheduleError("Say what to do: the task is empty.")
    check_cron(cron)
    folder = workspace.expanduser().resolve()
    if not folder.is_dir():
        raise ScheduleError(f"{folder} isn't a folder, so there's nothing to work in.")
    if budget <= 0:
        raise ScheduleError("The budget is dollars per run, more than 0.")
    item = Scheduled(
        name=name,
        cron=cron.strip(),
        task=task.strip(),
        workspace=str(folder),
        mode=mode,
        model=model,
        budget=budget,
        created=now or datetime.now(UTC),
        on_ask=on_ask,
    )
    with locked(home):
        schedules = load(home)
        if any(s.name == name for s in schedules):
            raise ScheduleError(f"There's a schedule called {name} already.")
        save(home, [*schedules, item])
    return item


def remove(home: Path, name: str) -> list[Scheduled]:
    """Takes the schedule out; returns those left."""
    with locked(home):
        schedules = load(home)
        left = [s for s in schedules if s.name != name]
        if len(left) == len(schedules):
            raise ScheduleError(_unknown(name, schedules))
        save(home, left)
    return left


def get(home: Path, name: str) -> Scheduled:
    schedules = load(home)
    for item in schedules:
        if item.name == name:
            return item
    raise ScheduleError(_unknown(name, schedules))


def _unknown(name: str, schedules: list[Scheduled]) -> str:
    names = ", ".join(s.name for s in schedules) or "none yet"
    return f"There's no schedule called {name}. The schedules: {names}."


def check_cron(cron: str) -> None:
    try:
        parse(cron.strip())
    except ToolError as exc:
        raise ScheduleError(str(exc)) from exc


def upcoming(item: Scheduled, after: datetime, count: int = 3) -> list[datetime]:
    """The next run times, in this machine's time zone."""
    schedule, _ = parse(item.cron)
    zone, _ = local_zone()
    runs, _ = next_runs(schedule, zone, after, count)
    return [run.astimezone(zone) for run in runs]


# -- when they come due


def due(item: Scheduled, now: datetime) -> datetime | None:
    """The time of the run that has come due since the last one, or None. Runs missed while
    the machine slept are one run, not many."""
    if item.paused:
        return None
    since = item.last_run or item.created
    first = upcoming(item, since, 1)
    if not first or first[0] > now:
        return None
    latest = first[0]
    # The most recent of the missed ones, which is what's recorded as run.
    for run in upcoming(item, first[0], 500):
        if run > now:
            break
        latest = run
    return latest


def tick(
    home: Path,
    now: datetime,
    start: Callable[[Scheduled], None],
    remind: Callable[[Scheduled, Waiting], None] = lambda item, waiting: None,
) -> list[str]:
    """Start each schedule that has come due, and note it as run. Returns the names started,
    and for those still running from last time, a note. One whose last run waits for an
    answer isn't started either: `remind` is called about it, once a day at most."""
    notes: list[str] = []
    with locked(home):
        schedules = load(home)
        changed = False
        for item in schedules:
            when = due(item, now)
            if when is None:
                continue
            item.last_run = when
            changed = True
            if running(home, item.name):
                notes.append(f"{item.name}: skipped, the last run is still going")
                continue
            held = waiting_run(home, item.name)
            if held is not None:
                notes.append(f"{item.name}: skipped, the last run waits for your answer")
                told = item.reminded or datetime.fromisoformat(held[1].since)
                if now - told >= REMIND_AFTER:
                    item.reminded = now
                    remind(item, held[1])
                continue
            item.reminded = None
            start(item)
            notes.append(f"{item.name}: started")
        if changed:
            save(home, schedules)
    return notes


# -- one run


def running(home: Path, name: str) -> bool:
    """Whether the schedule's last run is still going, by its process id."""
    path = home / RUNNING / f"{name}.pid"
    try:
        pid = int(path.read_text())
    except (OSError, ValueError):
        return False
    return pid_alive(pid)


def waiting_run(home: Path, name: str) -> tuple[str, Waiting] | None:
    """The run of the schedule that waits for an answer: its session's id, and what it waits
    for. Kept with the session, so deleting that ends the wait."""
    if not (home / "sessions.db").exists():
        return None
    store = SessionStore(home / "sessions.db")
    try:
        for info in store.waiting():
            waiting = Waiting.from_dict(info.waiting)
            if waiting is not None and waiting.name == name:
                return info.id, waiting
    finally:
        store.close()
    return None


def start_detached(
    home: Path, item: Scheduled, zwans: list[str], options: Sequence[str] = ()
) -> None:
    """Start `zwans schedule run <name>` as a process of its own, so the tick returns at
    once and a long run doesn't hold up the next."""
    folder = home / LOGS / item.name
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{datetime.now():%Y%m%d-%H%M%S}.log"
    with log.open("ab") as out:
        subprocess.Popen(
            [*zwans, "schedule", "run", item.name, "--log", str(log), *options],
            cwd=home,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def run_argv(item: Scheduled, zwans: list[str]) -> list[str]:
    argv = [*zwans, "run", item.task, "-w", item.workspace, "--mode", item.mode]
    if item.model:
        argv += ["--model", item.model]
    if item.on_ask == "wait":
        argv += ["--schedule", item.name]
    return argv


def carry_on_argv(
    item: Scheduled, zwans: list[str], session: str, call_id: str, answer: Approval
) -> list[str]:
    """Finishes a run that waited, now that its call is answered. If it comes to another,
    it waits again."""
    argv = [*zwans, "carry-on", "--schedule", item.name]
    if item.model:
        argv += ["--model", item.model]
    return [*argv, "--", session, call_id, answer.value]


def run_now(
    home: Path,
    item: Scheduled,
    argv: list[str],
    log: Path,
    env: dict[str, str],
) -> tuple[int, str]:
    """Run the schedule's task to the end, unattended, with its output in `log`: `argv` is
    from run_argv, or carry_on_argv for one that waited. Returns the exit code and the
    session's id ("" when it didn't get as far as one)."""
    pids = home / RUNNING
    pids.mkdir(parents=True, exist_ok=True)
    marker = pids / f"{item.name}.pid"
    marker.write_text(str(os.getpid()))
    try:
        child_env = {**env, "ZWANS_BUDGET": f"{item.budget:g}"}
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as out:
            head = f"$ zwans run ({item.mode}, budget ${item.budget:g}) in {item.workspace}\n"
            out.write(head.encode())
            out.flush()
            child = subprocess.Popen(
                argv,
                cwd=home,  # not the workspace: its .env isn't Zwans's to read
                env=child_env,
                stdin=subprocess.DEVNULL,  # nobody to ask, so what would ask is refused
                stdout=out,
                stderr=subprocess.STDOUT,
            )
            try:
                code = child.wait()
            except KeyboardInterrupt:
                child.send_signal(signal.SIGINT)
                code = child.wait()
    finally:
        marker.unlink(missing_ok=True)
    text = log.read_text(encoding="utf-8", errors="replace")
    found = RESUME.findall(text)
    prune(log.parent)
    return code, found[-1] if found else ""


def prune(folder: Path) -> None:
    logs = sorted(folder.glob("*.log"))
    for old in logs[:-KEEP_LOGS]:
        old.unlink(missing_ok=True)


def waiting_text(item: Scheduled, waiting: Waiting) -> str:
    """The notification's text for a run that waits. The command comes first, as a long
    reason may be cut."""
    return (
        f"Needs your OK. Answer: zwans schedule answer {item.name}\n"
        f"{' '.join(waiting.reason.split())}"
    )


def outcome(item: Scheduled, code: int, session: str, waiting: Waiting | None = None) -> str:
    """The notification's text."""
    if code == EXIT_WAITING and waiting is not None:
        return waiting_text(item, waiting)
    what = item.task if len(item.task) <= 60 else item.task[:59] + "…"
    if code == 0:
        said = f"Done: {what}"
    elif code == EXIT_REFUSED:
        said = f"Finished, with calls refused: {what}"
    elif code == 2:
        said = f"Couldn't start: {what}"
    else:
        said = f"Stopped early (exit {code}): {what}"
    return f"{said}. zwans --resume {session}" if session else said


# -- the background job


LABEL = "dev.zwans.schedules"


def launch_agent(zwans: list[str], home: Path, path_env: str, extra: dict[str, str]) -> bytes:
    """The launchd agent that ticks once a minute. It's given PATH (for git, uv and the
    like) and where Zwans's home and config are, and nothing else: no keys."""
    import plistlib

    logs = home / LOGS
    agent = {
        "Label": LABEL,
        "ProgramArguments": [*zwans, "schedule", "tick"],
        "StartInterval": 60,
        "RunAtLoad": False,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "WorkingDirectory": str(home),
        "EnvironmentVariables": {"PATH": path_env, **extra},
        "StandardOutPath": str(logs / "tick.log"),
        "StandardErrorPath": str(logs / "tick.log"),
    }
    return plistlib.dumps(agent)


def crontab_line(zwans: list[str], home: Path) -> str:
    command = " ".join(_quote(part) for part in [*zwans, "schedule", "tick"])
    log = _quote(str(home / LOGS / "tick.log"))
    return f"* * * * * cd {_quote(str(home))} && {command} >> {log} 2>&1"


def _quote(text: str) -> str:
    import shlex

    return shlex.quote(text)
