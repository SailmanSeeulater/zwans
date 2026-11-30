import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from fieldbook import Fieldbook
from fieldbook.cli.main import main
from fieldbook.clock import TickingClock

DATA = Path(__file__).parent / "data"
START = "2026-03-01T09:00:00Z"


def clock() -> TickingClock:
    return TickingClock(START, step=60)


@pytest.fixture
def fb() -> Fieldbook:
    return Fieldbook.memory(clock=clock())


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "fieldbook.json"


@pytest.fixture
def v1_file(tmp_path: Path) -> Path:
    """A copy of a data file written by fieldbook 1.x."""
    target = tmp_path / "v1.json"
    shutil.copy(DATA / "v1.json", target)
    return target


@pytest.fixture
def v2_file(tmp_path: Path) -> Path:
    """A copy of a data file written by fieldbook 2.x."""
    target = tmp_path / "v2.json"
    shutil.copy(DATA / "v2.json", target)
    return target


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("site", "add", ...) -> (exit code, stdout, stderr), on a data file of its own."""
    target = tmp_path / "cli.json"
    monkeypatch.setenv("FIELDBOOK_NOW", START)
    monkeypatch.delenv("FIELDBOOK_DB", raising=False)
    monkeypatch.delenv("FIELDBOOK_REPLICA", raising=False)

    def run(*argv: str, db: Path | None = None) -> tuple[int, str, str]:
        capsys.readouterr()
        try:
            code = main(["--db", str(db or target), *argv])
        except SystemExit as exc:
            code = exc.code
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def data(*argv: str, db: Path | None = None):
        """Run with --json and return the parsed output; fails the test on an error."""
        code, out, err = run("--json", *argv, db=db)
        assert code == 0, err
        return json.loads(out)

    run.path = target
    run.data = data
    return run


def seed(fb: Fieldbook) -> dict[str, str]:
    """Two sites with assets, a template, inspectors, inspections, findings and a photo.

    The harbour's boiler inspection (done, score 67) found a high and a low finding; the
    school's door inspection is planned, with one critical finding.
    """
    kim = fb.add_inspector("Kim Novak", "kim@fieldwork.example")
    ola = fb.add_inspector("Ola Berg", "ola@fieldwork.example")
    boiler = fb.add_template(
        "Boiler room",
        [
            "valve: Safety valve works",
            "leaks: No leaks",
            "signage: Signs in place",
            {"key": "pressure", "text": "Pressure (bar)", "kind": "number"},
        ],
    )
    doors = fb.add_template("Fire doors", ["closes: Door closes by itself", "seal: Seal intact"])
    harbour = fb.add_site("Harbour depot", address="1 Quay Road", region="north", tags=["port"])
    school = fb.add_site("Hill school", address="2 Hill Street", region="south",
                         tags=["school"])
    burner = fb.add_asset(harbour.id, "Boiler 1", kind="boiler", serial="BX-100", tags=["gas"])
    door = fb.add_asset(school.id, "Hall fire door", kind="door", serial="FD-7")
    first = fb.schedule(harbour.id, boiler.id, asset_id=burner.id, inspector_id=kim.id,
                        scheduled="2026-03-02")
    fb.answer_all(first.id, {"valve": "yes", "leaks": "no", "signage": "yes", "pressure": 2.4})
    leak = fb.add_finding(first.id, "Leak at the return pipe", severity="high",
                          due="2026-03-20", tags=["plumbing"])
    sign = fb.add_finding(first.id, "Faded exit sign", severity="low")
    fb.complete_inspection(first.id, on="2026-03-02")
    second = fb.schedule(school.id, doors.id, asset_id=door.id, inspector_id=ola.id,
                         scheduled="2026-03-04")
    stuck = fb.add_finding(second.id, "Door doesn't close", severity="critical")
    photo = fb.attach_photo(leak.id, "leak.jpg", caption="Return pipe", size_bytes=2048)
    return {
        "kim": kim.id,
        "ola": ola.id,
        "boiler": boiler.id,
        "doors": doors.id,
        "harbour": harbour.id,
        "school": school.id,
        "burner": burner.id,
        "door": door.id,
        "first": first.id,
        "second": second.id,
        "leak": leak.id,
        "sign": sign.id,
        "stuck": stuck.id,
        "photo": photo.id,
    }


def replicas(folder: Path, names=("tab1", "tab2")):
    """Replica `names[0]` seeded (see seed) and saved, and a clone of it as `names[1]`.

    Returns (a, b, ids). Both are at the same counter, with the same records.
    """
    a = Fieldbook.open(folder / f"{names[0]}.json", clock=clock(), replica=names[0])
    ids = seed(a)
    a.save()
    b = a.clone(folder / f"{names[1]}.json", names[1])
    return a, b, ids


def synced_state(fb: Fieldbook) -> dict:
    """Every record, through the public API, without the figures fieldbook works out."""
    from dataclasses import asdict

    def plain(records, drop=()):
        return {r.id: {k: v for k, v in asdict(r).items() if k not in drop} for r in records}

    findings = fb.findings()
    return {
        "sites": plain(fb.sites(), ("open_findings", "last_inspected")),
        "assets": plain(fb.assets()),
        "templates": plain(fb.templates()),
        "inspections": plain(fb.inspections(), ("score",)),
        "findings": plain(findings),
        "photos": plain([p for f in findings for p in fb.photos(f.id)]),
        "inspectors": plain(fb.inspectors()),
    }
