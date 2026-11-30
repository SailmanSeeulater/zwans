"""Reading the trail: hl.audit() filters, `hirelane audit`, the CSV export, the candidate
export and the packet."""

import csv
import io
import json

from conftest import seed
from hirelane.clock import FixedClock
from hirelane.hirelane import Hirelane
from hirelane.io.audit_export import audit_csv
from hirelane.io.json_export import candidate_document
from hirelane.io.packet import candidate_packet


def timed() -> tuple[Hirelane, FixedClock]:
    clock = FixedClock("2026-03-01T09:00:00Z")
    hl = Hirelane.memory(clock=clock, actor="sam")
    job = hl.add_job("Analyst")
    ada = hl.add_candidate("Ada")
    clock.advance(days=1)
    with hl.acting_as("kim"):
        hl.apply(ada.id, job.id)
        hl.add_note(ada.id, "Keen")
    clock.advance(days=1)
    hl.move("a1", "screen")
    return hl, clock


def test_filters(hl) -> None:
    hl, _ = timed()
    assert [e.record_id for e in hl.audit(record="a1")] == ["a1", "a1"]
    assert [e.record_id for e in hl.audit(candidate="c1")] == ["c1", "a1", "n1", "a1"]
    assert [e.record_id for e in hl.audit(actor="kim")] == ["a1", "n1"]
    assert [e.record_id for e in hl.audit(action="application.move")] == ["a1"]
    assert [e.record_id for e in hl.audit(since="2026-03-02T09:00:00Z")] == ["a1", "n1", "a1"]
    assert [e.record_id for e in hl.audit(since="2026-03-02T09:00:01Z")] == ["a1"]
    assert [e.seq for e in hl.audit(candidate="c1", actor="sam")] == [2, 5]
    assert hl.audit(record="j1", actor="kim") == []


def test_cli_lines(cli) -> None:
    cli("--as", "sam", "job", "add", "Analyst")
    cli("--as", "sam", "candidate", "add", "Ada Lovelace", "--email", "ada@example.com")
    cli("--as", "kim", "candidate", "update", "c1", "--name", "Ada King")
    lines = cli("audit")[1].splitlines()
    assert len(lines) == 3
    parts = lines[2].split()
    assert parts[0] == "3"
    assert parts[1].startswith("2026-03-01T")
    assert parts[2:6] == ["kim", "candidate.update", "candidate:c1", "updated"]
    assert parts[6] == "name"
    assert lines[0].split()[2:6] == ["sam", "job.create", "job:j1", "created"]
    assert set(lines[0].split()[6].split(",")) >= {"title", "status", "openings"}
    assert "Ada King" not in cli("audit")[1]


def test_cli_filters(cli) -> None:
    cli("--as", "sam", "job", "add", "Analyst")
    cli("--as", "sam", "candidate", "add", "Ada")
    cli("--as", "kim", "apply", "c1", "j1")
    assert [line.split()[0] for line in cli("audit", "--actor", "kim")[1].splitlines()] == ["3"]
    assert [line.split()[0] for line in cli("audit", "--candidate", "c1")[1].splitlines()] == [
        "2",
        "3",
    ]
    assert [line.split()[0] for line in cli("audit", "--record", "j1")[1].splitlines()] == ["1"]
    assert cli("audit", "--action", "job.create")[1].splitlines()[0].split()[0] == "1"
    assert cli("audit", "--since", "2030-01-01T00:00:00Z")[1].strip() == ""
    assert len(cli("audit", "--since", "2026-03-01T00:00:00Z")[1].splitlines()) == 3


def test_cli_json(cli) -> None:
    cli("--as", "sam", "candidate", "add", "Ada", "--email", "ada@example.com")
    data = json.loads(cli("--json", "audit", "--record", "c1")[1])
    assert len(data) == 1
    entry = data[0]
    assert entry["seq"] == 1 and entry["op"] == 1
    assert entry["actor"] == "sam"
    assert entry["action"] == "candidate.create"
    assert (entry["record_type"], entry["record_id"], entry["candidate"]) == (
        "candidate",
        "c1",
        "c1",
    )
    assert entry["change"] == "created"
    assert entry["diff"]["emails"] == [None, ["ada@example.com"]]


def test_cli_actor_comes_from_as_then_env_then_default(cli, monkeypatch) -> None:
    cli("job", "add", "One")
    monkeypatch.setenv("HIRELANE_ACTOR", "pat")
    cli("job", "add", "Two")
    cli("--as", "kim", "job", "add", "Three")
    actors = [entry["actor"] for entry in json.loads(cli("--json", "audit")[1])]
    assert actors == ["unknown", "pat", "kim"]


def test_cli_refuses_a_blank_actor(cli) -> None:
    code, _, err = cli("--as", "  ", "job", "add", "One")
    assert code != 0
    assert err
    assert json.loads(cli("--json", "audit")[1]) == []


def test_cli_history_shows_the_actor(cli) -> None:
    cli("--as", "sam", "candidate", "add", "Ada")
    cli("--as", "kim", "note", "add", "c1", "Hello")
    lines = cli("history")[1].splitlines()
    assert lines[0].split("  ")[1:] == ["kim", "add note", "(1 rows)"]
    assert lines[1].split("  ")[1:] == ["sam", "add candidate", "(1 rows)"]


def test_csv_export() -> None:
    hl, _ = timed()
    rows = list(csv.DictReader(io.StringIO(audit_csv(hl))))
    assert list(rows[0]) == [
        "seq",
        "op",
        "at",
        "actor",
        "action",
        "record_type",
        "record_id",
        "candidate",
        "change",
        "diff",
    ]
    assert [row["seq"] for row in rows] == ["1", "2", "3", "4", "5"]
    assert rows[0]["candidate"] == ""
    assert rows[0]["record_id"] == "j1"
    assert rows[2]["actor"] == "kim"
    assert json.loads(rows[4]["diff"])["stage"] == ["applied", "screen"]
    assert rows[4]["at"] == "2026-03-03T09:00:00Z"


def test_cli_export_audit(cli, tmp_path) -> None:
    cli("--as", "sam", "candidate", "add", "Ada")
    out = cli("export", "audit")[1]
    assert out.splitlines()[0] == "seq,op,at,actor,action,record_type,record_id,candidate,change,diff"
    target = tmp_path / "trail.csv"
    cli("export", "audit", "--out", str(target))
    assert target.read_text(encoding="utf-8") == out


def test_the_candidate_export_holds_their_trail(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes")
    document = candidate_document(hl, ids["ada"])
    expected = [e.to_dict() for e in hl.audit() if e.candidate == ids["ada"]]
    assert document["audit"] == expected
    assert [e["record_id"] for e in document["audit"]] == ["c1", "a1", "a1", "i1", "n1", "s1"]
    json.dumps(document)


def test_the_packet_ends_with_a_history(hl) -> None:
    ids = seed(hl)
    lines = candidate_packet(hl, ids["grace"]).splitlines()
    start = lines.index("History")
    assert lines[start - 1] == ""
    history = lines[start + 1 :]
    assert len(history) == 3
    assert all(line.startswith("  ") for line in history)
    assert [line.split()[4] for line in history] == [
        "candidate:c2",
        "application:a2",
        "application:a2",
    ]
    assert history[2].split()[3] == "application.move"


def test_a_candidate_without_entries_has_no_history(v1_file) -> None:
    hl = Hirelane.open(v1_file)
    assert "History" not in candidate_packet(hl, "c1").splitlines()


def test_search_does_not_look_in_the_trail(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["ada"], name="Augusta King")
    assert hl.search("lovelace") == []
    assert [c.id for c in hl.search("augusta")] == [ids["ada"]]
