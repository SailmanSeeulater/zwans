import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from hirelane import Hirelane
from hirelane.cli.main import main
from hirelane.clock import TickingClock

DATA = Path(__file__).parent / "data"
START = "2026-03-01T09:00:00Z"


def clock() -> TickingClock:
    return TickingClock(START, step=60)


@pytest.fixture
def hl() -> Hirelane:
    return Hirelane.memory(clock=clock())


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "hirelane.json"


@pytest.fixture
def v1_file(tmp_path: Path) -> Path:
    """A copy of a data file written by hirelane 1.x."""
    target = tmp_path / "v1.json"
    shutil.copy(DATA / "v1.json", target)
    return target


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("candidate", "add", ...) -> (exit code, stdout, stderr), on a data file of its own."""
    target = tmp_path / "cli.json"
    monkeypatch.setenv("HIRELANE_NOW", START)
    monkeypatch.delenv("HIRELANE_DB", raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        code = main(["--db", str(target), *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    run.path = target
    return run


def seed(hl: Hirelane) -> dict[str, str]:
    """Two jobs, three candidates, applications at several stages; ids by nickname."""
    analyst = hl.add_job("Data Analyst", department="Insights", location="London", openings=1)
    engineer = hl.add_job("Backend Engineer", department="Platform", openings=2)
    ada = hl.add_candidate(
        "Ada Lovelace",
        emails=["ada@example.com"],
        phone="+44 20 7946 0000",
        birth_date="1990-12-10",
        address="12 St James's Square, London",
        salary_expectation=55000,
        source="meetup",
        tags=["python"],
    )
    grace = hl.add_candidate(
        "Grace Hopper", emails=["grace@example.com"], source="linkedin", tags=["cobol"]
    )
    alan = hl.add_candidate("Alan Turing", emails=["alan@example.com"], source="referral")
    ada_analyst = hl.apply(ada.id, analyst.id)
    grace_engineer = hl.apply(grace.id, engineer.id)
    alan_engineer = hl.apply(alan.id, engineer.id)
    hl.move(grace_engineer.id, "screen")
    interview = hl.schedule_interview(ada_analyst.id, "2026-03-05T14:00:00Z", "kim")
    hl.add_note(ada.id, "Met at the PyData meetup")
    return {
        "analyst": analyst.id,
        "engineer": engineer.id,
        "ada": ada.id,
        "grace": grace.id,
        "alan": alan.id,
        "ada_analyst": ada_analyst.id,
        "grace_engineer": grace_engineer.id,
        "alan_engineer": alan_engineer.id,
        "interview": interview.id,
    }


@pytest.fixture
def v2_file(tmp_path: Path) -> Path:
    """A copy of a data file written by hirelane 2.x, with one undo step."""
    target = tmp_path / "v2.json"
    shutil.copy(DATA / "v2.json", target)
    return target


def last_op(hl: Hirelane) -> list:
    """The entries of the most recent audited operation."""
    trail = hl.audit()
    if not trail:
        return []
    return [entry for entry in trail if entry.op == trail[-1].op]


def dump(hl: Hirelane) -> list[dict]:
    """The whole trail as plain data (a copy), for comparing before and after."""
    return json.loads(json.dumps([entry.to_dict() for entry in hl.audit()]))


def summary(entries) -> list[tuple[str, str, str]]:
    return [(entry.record_type, entry.record_id, entry.change) for entry in entries]
