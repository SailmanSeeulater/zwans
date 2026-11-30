import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from shelfwise import FixedClock, Library
from shelfwise.cli.main import main

DATA = Path(__file__).parent / "data"
TODAY = "2026-03-02"


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(TODAY)


@pytest.fixture
def lib(clock: FixedClock) -> Library:
    return Library.memory(clock=clock)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "library.json"


@pytest.fixture
def old_file(tmp_path: Path) -> Callable[[str], Path]:
    """old_file("library-v1.json") -> a copy of that data file, written by an old release."""

    def copy(name: str) -> Path:
        target = tmp_path / name
        shutil.copy(DATA / name, target)
        return target

    return copy


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("member", "add", ...) -> (exit code, stdout, stderr), on a data file of its own.

    cli.today("2026-04-01") moves the clock the next commands see.
    """
    target = tmp_path / "cli.json"
    monkeypatch.setenv("SHELFWISE_TODAY", TODAY)
    monkeypatch.delenv("SHELFWISE_DB", raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        try:
            code = main(["--db", str(target), *argv])
        except SystemExit as exc:
            code = exc.code
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def today(day: str) -> None:
        monkeypatch.setenv("SHELFWISE_TODAY", day)

    run.path = target
    run.today = today
    return run


def seed(lib: Library) -> dict[str, str]:
    """Two branches, three titles with copies, three members. Returns ids by nickname."""
    main_branch = lib.add_branch("MAIN", "Main Library")
    east = lib.add_branch("EAST", "East Branch")
    middlemarch = lib.add_title(
        "Middlemarch", author="George Eliot", isbn="9780141439549", year=1871, subjects=["Novels"]
    )
    dune = lib.add_title("Dune", author="Frank Herbert", year=1965, subjects=["science fiction"])
    atlas = lib.add_title("Atlas of Remote Islands", author="Judith Schalansky")
    m1 = lib.add_copy(middlemarch.id, "MAIN")
    m2 = lib.add_copy(middlemarch.id, "EAST")
    d1 = lib.add_copy(dune.id, "MAIN")
    a1 = lib.add_copy(atlas.id, "EAST")
    ada = lib.add_member("Ada Lovelace", "100001", "ada@example.org", "MAIN")
    grace = lib.add_member("Grace Hopper", "100002", "grace@example.org", "EAST")
    alan = lib.add_member("Alan Turing", "100003")
    return {
        "main": main_branch.id,
        "east": east.id,
        "middlemarch": middlemarch.id,
        "dune": dune.id,
        "atlas": atlas.id,
        "m1": m1.barcode,
        "m2": m2.barcode,
        "d1": d1.barcode,
        "a1": a1.barcode,
        "ada": ada.id,
        "grace": grace.id,
        "alan": alan.id,
    }


def cli_seed(cli) -> None:
    """The same library as seed(), made through the command line."""
    cli("branch", "add", "MAIN", "Main Library")
    cli("branch", "add", "EAST", "East Branch")
    cli("title", "add", "Middlemarch", "--author", "George Eliot", "--isbn", "9780141439549")
    cli("title", "add", "Dune", "--author", "Frank Herbert")
    cli("copy", "add", "t1", "--branch", "MAIN")
    cli("copy", "add", "t1", "--branch", "EAST")
    cli("copy", "add", "t2", "--branch", "MAIN")
    cli("member", "add", "Ada Lovelace", "--card", "100001", "--email", "ada@example.org")
    cli("member", "add", "Grace Hopper", "--card", "100002")
