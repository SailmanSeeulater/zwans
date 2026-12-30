"""Races: one task given to two sides at once, each in its own copy of the project, so
they can be watched side by side and the better result kept. A side is a model, and can be
an agent type too (ext/agents.py, primary.py), so a race can also compare two agent types
on the same model.

A race's copies live under the home folder's `races/<id>/`, one folder per model, made
with the project's files and its git history. Dependency folders such as node_modules and
.venv are linked rather than copied: they're large, and the models' work doesn't usually
touch them. Keeping a model's result copies the files its session changed back into the
project, and deletes the ones it deleted.

A race can have a check: a command, such as the project's tests, run in each side's copy
once that side's turn ends, with the same executor its session used. Its exit code says
whether that side passed, judged the same way for both.
"""

import json
import secrets
import shutil
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from zwans.budget import unpriced
from zwans.checkpoints import Change
from zwans.executor.base import Executor

if TYPE_CHECKING:
    from zwans.runtime import OpenedSession

RACES = "races"
LANES = "ab"  # a race's copies, by letter
# Folders left out of the copies: caches nobody needs twice.
SKIPPED = {"__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next", ".turbo"}
# Folders the copies link to instead of copying: dependencies, big and rebuilt by tools.
LINKED = {"node_modules", ".venv", "venv", "target", ".gradle"}
MOST_FILES = 20_000  # a project bigger than this is refused, not copied twice
CHECK_TIMEOUT = 300  # seconds a race's check may run, as an eval task's may
CHECK_OUTPUT_CHARS = 2_000  # the end of the check's output, kept with the race
NO_AGENT = {"", "off", "none"}  # what a side with no agent type is given as


class RaceError(Exception):
    """A race that can't be started, or a result that can't be kept."""


@dataclass
class Checked:
    """What a race's check said about one side."""

    exit_code: int | None  # None when its timeout stopped it
    output: str  # the end of what it printed
    at: str  # when it ran

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


@dataclass
class Lane:
    model: str
    folder: str  # the copy it works in
    session_id: str = ""
    agent: str = ""  # the agent type it works as, or "" for none
    checked: Checked | None = None  # what the race's check said, once it ran


@dataclass
class Race:
    id: str
    prompt: str
    workspace: str  # the project the copies were made from
    created_at: str
    lanes: list[Lane] = field(default_factory=list)
    kept: str = ""  # the session whose result was copied back, once one was
    budget: float | None = None  # the most both sessions may cost between them
    check: str = ""  # the command that judges each side, or "" for none

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


def new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def copy_project(source: Path, dest: Path) -> None:
    """Copy `source` to `dest` for a race: caches left out, dependency folders linked.
    Raises RaceError for a project too big to copy."""
    count = 0
    for path in source.rglob("*"):
        if any(part in SKIPPED or part in LINKED for part in path.relative_to(source).parts):
            continue
        count += 1
        if count > MOST_FILES:
            raise RaceError(
                f"{source} has more than {MOST_FILES:,} files, too many to copy for a race."
            )

    def ignore(folder: str, names: list[str]) -> set[str]:
        return {name for name in names if name in SKIPPED or name in LINKED}

    shutil.copytree(source, dest, symlinks=True, ignore=ignore)
    for name in LINKED:
        found = source / name
        if found.is_dir():
            (dest / name).symlink_to(found.resolve(), target_is_directory=True)
    # Linked folders deeper down, such as a monorepo's packages' node_modules.
    for found in source.rglob("*"):
        rel = found.relative_to(source)
        if len(rel.parts) > 1 and found.name in LINKED and found.is_dir():
            if any(part in LINKED or part in SKIPPED for part in rel.parts[:-1]):
                continue
            target = dest / rel
            if not target.exists():
                target.symlink_to(found.resolve(), target_is_directory=True)


# The server saves a race while pages ask for it, and Windows won't replace a file being read.
FILES = threading.Lock()


def save(home: Path, race: Race) -> None:
    folder = home / RACES
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{race.id}.json"
    temporary = path.with_suffix(".tmp")
    with FILES:
        temporary.write_text(json.dumps(race.as_json(), indent=2))
        temporary.replace(path)  # never a half-written race


def load(home: Path, race_id: str) -> Race:
    path = home / RACES / f"{race_id}.json"
    if "/" in race_id or not path.is_file():
        raise RaceError(f"There's no race {race_id}.")
    with FILES:
        data = json.loads(path.read_text())
    lanes = []
    for lane in data.pop("lanes", []):
        checked = lane.pop("checked", None)
        lanes.append(Lane(**lane, checked=Checked(**checked) if checked else None))
    return Race(**data, lanes=lanes)


def sides[T](given: Sequence[T], default: T) -> list[T]:
    """Each side's model or agent type from what was given: nothing gives both `default`,
    one gives both that one, two give one each. Raises RaceError for more."""
    if len(given) > len(LANES):
        raise RaceError(f"A race has {len(LANES)} sides, so give at most {len(LANES)}.")
    if not given:
        return [default] * len(LANES)
    if len(given) == 1:
        return [given[0]] * len(LANES)
    return list(given)


def agent_name(given: str | None) -> str:
    """A side's agent type as saved: "" for none, however that was said."""
    return "" if given is None or given.strip().lower() in NO_AGENT else given.strip()


def label(lane: Lane) -> str:
    """A side as people read it: its model, and its agent type when it has one."""
    return f"{lane.model} as {lane.agent}" if lane.agent else lane.model


async def run_check(executor: Executor, command: str) -> Checked:
    """Run a race's check in one side's copy, with the executor its session used."""
    result = await executor.run_shell(command, timeout=CHECK_TIMEOUT)
    return Checked(
        exit_code=None if result.timed_out else result.exit_code,
        output=result.output[-CHECK_OUTPUT_CHARS:],
        at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def share_budget(budget: float, opened: "Sequence[OpenedSession]") -> None:
    """Cap what a race's sessions spend between them, on top of each one's own cap: once
    their costs add up to `budget`, neither makes another model call."""

    def cap(own: Callable[[], str | None] | None) -> Callable[[], str | None]:
        def limit() -> str | None:
            spent = sum(side.meter.session_dollars for side in opened)
            if spent >= budget:
                return f"${spent:.2f} of the race's ${budget:.2f} budget spent"
            for side in opened:
                if why := unpriced(side.model):
                    return why
            return own() if own is not None else None

        return limit

    for side in opened:
        side.session.limit = cap(side.session.limit)


def project_of(home: Path, folder: str) -> str:
    """The project a race copy was made from, or `folder` itself when it isn't one."""
    path = Path(folder)
    if path.resolve().parent.parent != (home / RACES).resolve():
        return folder
    try:
        return load(home, path.parent.name).workspace
    except (RaceError, ValueError, TypeError):
        return folder


def recent(home: Path, limit: int = 30) -> list[Race]:
    """The races saved under `home`, newest first."""
    folder = home / RACES
    if not folder.is_dir():
        return []
    found: list[Race] = []
    for path in sorted(folder.glob("*.json"), reverse=True)[:limit]:
        try:
            found.append(load(home, path.stem))
        except (RaceError, ValueError, TypeError):
            continue  # a file from an older or newer Zwans, or half written
    return found


def keep(race: Race, lane: Lane, changes: list[Change]) -> list[Change]:
    """Copy what `lane`'s session changed back into the race's project. Returns what was
    copied or deleted."""
    project = Path(race.workspace).resolve()
    copy = Path(lane.folder).resolve()
    done: list[Change] = []
    for change in changes:
        target = (project / change.path).resolve()
        source = (copy / change.path).resolve()
        if not target.is_relative_to(project) or not source.is_relative_to(copy):
            raise RaceError(f"{change.path} is outside the project.")
        if change.status == "deleted":
            if target.is_file() or target.is_symlink():
                target.unlink()
                done.append(change)
            continue
        if not source.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        done.append(change)
    return done
