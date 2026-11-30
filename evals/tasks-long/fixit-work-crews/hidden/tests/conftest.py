import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from fixit import Fixit
from fixit.cli.main import main
from fixit.clock import TickingClock

DATA = Path(__file__).parent / "data"
START = "2026-03-02T08:00:00Z"  # a Monday


def clock() -> TickingClock:
    return TickingClock(START, step=60)


@pytest.fixture
def fx() -> Fixit:
    return Fixit.memory(clock=clock())


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "fixit.json"


def copy_data(tmp_path: Path, name: str) -> Path:
    target = tmp_path / name
    shutil.copy(DATA / name, target)
    return target


@pytest.fixture
def v1_file(tmp_path: Path) -> Path:
    """A copy of a data file written by fixit 1.x."""
    return copy_data(tmp_path, "fixit-v1.json")


@pytest.fixture
def v2_file(tmp_path: Path) -> Path:
    """A copy of a data file written by fixit 2.4, with an undo history."""
    return copy_data(tmp_path, "fixit-v2.json")


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("order", "add", ...) -> (exit code, stdout, stderr), on a data file of its own."""
    target = tmp_path / "cli.json"
    monkeypatch.setenv("FIXIT_NOW", START)
    monkeypatch.delenv("FIXIT_DB", raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        code = main(["--db", str(target), *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    run.path = target
    return run


def seed(fx: Fixit) -> dict[str, str]:
    """Two buildings, four technicians and three orders; returns their ids by nickname.

    Tom (t1): plumbing, Mon-Fri 08:00-16:00.  Ann (t2): electrical and hvac, Mon-Fri
    07:00-15:00.  Raj (t3): plumbing and carpentry, any time.  Zoe (t4): appliance,
    Mon-Sat 09:00-17:00.
    tap (wo1): plumbing, high, Elm Court 2A, reported by Rosa, assigned to Tom.
    lights (wo2): electrical, normal, Elm Court 3B, assigned to Ann.
    door (wo3): carpentry, low, Oak House 1, no one assigned.
    """
    elm = fx.add_building("Elm Court", "1 Elm Street", "mia@elm.example")
    oak = fx.add_building("Oak House", "7 Oak Road", "oscar@oak.example")
    flat = fx.add_unit(elm.id, "2A", floor=2)
    upstairs = fx.add_unit(elm.id, "3B", floor=3)
    ground = fx.add_unit(oak.id, "1", floor=0)
    rosa = fx.add_resident(flat.id, "Rosa Diaz", "rosa@mail.example")
    tom = fx.add_technician(
        "Tom Baker", "tom@fixit.example", skills=["plumbing"], hours="mon-fri 08:00-16:00"
    )
    ann = fx.add_technician(
        "Ann Lee", "ann@fixit.example", skills=["electrical", "hvac"], hours="mon-fri 07:00-15:00"
    )
    raj = fx.add_technician("Raj Patel", "raj@fixit.example", skills=["plumbing", "carpentry"])
    zoe = fx.add_technician(
        "Zoë Keller", "zoe@fixit.example", skills=["appliance"], hours="mon-sat 09:00-17:00"
    )
    tap = fx.create_order(
        flat.id,
        "Leaking tap",
        category="plumbing",
        priority="high",
        description="Kitchen tap drips all night",
        resident_id=rosa.id,
        assignee=tom.id,
    )
    lights = fx.create_order(
        upstairs.id, "Flickering lights", category="electrical", assignee=ann.id
    )
    door = fx.create_order(ground.id, "Broken door", category="carpentry", priority="low")
    return {
        "elm": elm.id,
        "oak": oak.id,
        "flat": flat.id,
        "upstairs": upstairs.id,
        "ground": ground.id,
        "rosa": rosa.id,
        "tom": tom.id,
        "ann": ann.id,
        "raj": raj.id,
        "zoe": zoe.id,
        "tap": tap.id,
        "lights": lights.id,
        "door": door.id,
    }


def crew_world(fx: Fixit) -> dict[str, str]:
    """seed(), plus Kim (t5: plumbing and electrical, Mon-Fri 10:00-18:00) and a boiler swap
    (wo4: plumbing, normal, Oak House 1) whose crew is Tom (lead) and Raj."""
    ids = seed(fx)
    kim = fx.add_technician(
        "Kim Novak",
        "kim@fixit.example",
        skills=["plumbing", "electrical"],
        hours="mon-fri 10:00-18:00",
    )
    boiler = fx.create_order(
        ids["ground"], "Boiler swap", category="plumbing", assignees=[ids["tom"], ids["raj"]]
    )
    ids.update(kim=kim.id, boiler=boiler.id)
    return ids
