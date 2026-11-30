import shutil
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from taskforge import Tracker
from taskforge.cli.main import main
from taskforge.clock import TickingClock

DATA = Path(__file__).parent / "data"
START = "2026-03-02T09:00:00Z"


def clock() -> TickingClock:
    return TickingClock(START, step=60)


@pytest.fixture
def tracker() -> Tracker:
    return Tracker.memory(clock=clock())


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "tracker.json"


def copy_data(tmp_path: Path, name: str) -> Path:
    target = tmp_path / name
    shutil.copy(DATA / name, target)
    return target


@pytest.fixture
def v1_file(tmp_path: Path) -> Path:
    """A copy of a data file written by taskforge 1.x."""
    return copy_data(tmp_path, "v1.json")


@pytest.fixture
def v2_file(tmp_path: Path) -> Path:
    """A copy of a data file written by taskforge 2.6, undo history and all."""
    return copy_data(tmp_path, "v2.json")


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("issue", "add", ...) -> (exit code, stdout, stderr), on a data file of its own."""
    target = tmp_path / "cli.json"
    monkeypatch.setenv("TASKFORGE_NOW", START)
    for name in ("TASKFORGE_DB", "TASKFORGE_PROJECT", "TASKFORGE_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        code = main(["--db", str(target), *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    run.path = target
    return run


def seed(tracker: Tracker) -> dict[str, str]:
    """Two projects, a milestone, a few issues in different states, comments.

    WEB (Website, lead sam): WEB-1 bug high, sam, labels auth+ui, 3 points, milestone 1.0,
    in review; WEB-2 story, kim, 5 points, milestone 1.0, done; WEB-3 task, unassigned.
    API (Public API, lead kim): API-1 task urgent, sam, label auth, todo.
    """
    tracker.add_project("WEB", "Website", lead="sam")
    tracker.add_project("API", "Public API", description="The REST API", lead="kim")
    release = tracker.add_milestone("WEB", "1.0", due="2026-04-01")
    login = tracker.add_issue(
        "WEB",
        "Login times out",
        type="bug",
        priority="high",
        assignee="sam",
        reporter="kim",
        labels=["auth", "ui"],
        estimate=3,
        milestone_id=release.id,
    )
    signup = tracker.add_issue(
        "WEB",
        "Sign up with a magic link",
        type="story",
        assignee="kim",
        estimate=5,
        milestone_id=release.id,
    )
    docs = tracker.add_issue("WEB", "Write the style guide")
    limits = tracker.add_issue(
        "API", "Rate limits", priority="urgent", assignee="sam", labels=["auth"]
    )
    tracker.transition(login.id, "in_progress")
    tracker.transition(login.id, "review")
    tracker.comment(login.id, "Only on Safari", author="lee")
    tracker.transition(signup.id, "in_progress")
    tracker.transition(signup.id, "done")
    return {
        "release": release.id,
        "login": login.id,
        "signup": signup.id,
        "docs": docs.id,
        "limits": limits.id,
    }


@contextmanager
def no_warnings() -> Iterator[None]:
    """The 3.0 names never warn: any warning inside fails the test."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def deprecated(new_name: str, call: Callable):
    """Run `call`, which uses one 2.x name: exactly one DeprecationWarning, naming
    `new_name`. Returns what `call` returned."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = call()
    found = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert len(found) == 1, [str(w.message) for w in caught]
    assert new_name in str(found[0].message)
    return result


def keys_in(value) -> set[str]:
    """Every dict key anywhere inside a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for item in value.values() for k in keys_in(item)}
    if isinstance(value, list):
        return {k for item in value for k in keys_in(item)}
    return set()


def seed_new(tracker: Tracker) -> dict[str, str]:
    """seed(), written with the 3.0 names only."""
    with no_warnings():
        tracker.add_workspace("WEB", "Website", lead="sam")
        tracker.add_workspace("API", "Public API", description="The REST API", lead="kim")
        release = tracker.add_milestone("WEB", "1.0", due="2026-04-01")
        login = tracker.add_issue(
            "WEB", "Login times out", type="bug", priority="high", assignee="sam",
            reporter="kim", labels=["auth", "ui"], estimate=3, milestone_id=release.id,
        )
        signup = tracker.add_issue(
            "WEB", "Sign up with a magic link", type="story", assignee="kim", estimate=5,
            milestone_id=release.id,
        )
        docs = tracker.add_issue("WEB", "Write the style guide")
        limits = tracker.add_issue(
            "API", "Rate limits", priority="urgent", assignee="sam", labels=["auth"]
        )
        tracker.transition(login.id, "in_progress")
        tracker.transition(login.id, "review")
        tracker.comment(login.id, "Only on Safari", author="lee")
        tracker.transition(signup.id, "in_progress")
        tracker.transition(signup.id, "done")
    return {
        "release": release.id,
        "login": login.id,
        "signup": signup.id,
        "docs": docs.id,
        "limits": limits.id,
    }
