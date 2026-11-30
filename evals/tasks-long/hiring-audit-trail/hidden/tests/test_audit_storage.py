"""The trail in the data file, old files, and backups."""

import json

from conftest import clock, dump, seed
from hirelane import Hirelane
from hirelane.store import backup


def test_the_trail_is_saved_as_version_3(path) -> None:
    hl = Hirelane.open(path, clock=clock(), actor="sam")
    seed(hl)
    hl.save()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert set(document) >= {"format", "version", "tables", "undo", "audit"}
    assert document["audit"] == [entry.to_dict() for entry in hl.audit()]


def test_the_trail_survives_reopening_and_numbering_carries_on(path) -> None:
    hl = Hirelane.open(path, clock=clock(), actor="sam")
    ids = seed(hl)
    hl.save()
    trail = hl.audit()
    again = Hirelane.open(path, clock=clock(), actor="kim")
    assert dump(again) == dump(hl)
    again.move(ids["alan_engineer"], "screen")
    (entry,) = again.audit()[len(trail) :]
    assert entry.seq == trail[-1].seq + 1
    assert entry.op == trail[-1].op + 1
    assert entry.actor == "kim"


def test_a_version_1_file_opens_with_an_empty_trail(v1_file) -> None:
    hl = Hirelane.open(v1_file, clock=clock(), actor="sam")
    assert hl.audit() == []
    hl.add_note("c2", "Second interview went well")
    hl.save()
    document = json.loads(v1_file.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert [e["seq"] for e in document["audit"]] == [1]
    assert document["audit"][0]["candidate"] == "c2"


def test_a_version_2_file_opens_with_an_empty_trail(v2_file) -> None:
    hl = Hirelane.open(v2_file, clock=clock(), actor="sam")
    assert hl.audit() == []
    hl.undo()
    (entry,) = hl.audit()
    assert (entry.action, entry.record_id, entry.seq, entry.op) == ("undo", "a1", 1, 1)
    assert entry.diff["stage"] == ["screen", "applied"]
    hl.update_candidate("c1", phone="+1 555 0199")
    hl.save()
    document = json.loads(v2_file.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert len(document["audit"]) == 2
    assert "555" not in json.dumps(document["audit"])


def test_a_backup_holds_the_trail_and_restore_brings_it_back(path, tmp_path) -> None:
    hl = Hirelane.open(path, clock=clock(), actor="sam")
    ids = seed(hl)
    saved = backup.create_backup(hl.store, tmp_path / "backups", hl.clock)
    trail = json.loads(json.dumps([entry.to_dict() for entry in hl.audit()]))
    wrapper = json.loads(saved.read_text(encoding="utf-8"))
    assert wrapper["document"]["audit"] == trail
    hl.forget_candidate(ids["grace"])
    hl.add_candidate("Someone New")
    backup.restore(saved, hl.store)
    hl.rebuild_indexes()
    assert [entry.to_dict() for entry in hl.audit()] == trail
    hl.add_job("Designer")
    entry = hl.audit()[-1]
    assert (entry.seq, entry.op) == (trail[-1]["seq"] + 1, trail[-1]["op"] + 1)


def test_restoring_writes_no_entry_and_saves_the_trail(cli) -> None:
    cli("--as", "sam", "candidate", "add", "Ada")
    saved = cli("backup")[1].strip().removeprefix("Saved ")
    cli("--as", "sam", "candidate", "add", "Grace")
    cli("restore", saved)
    data = json.loads(cli("--json", "audit")[1])
    assert [(e["seq"], e["record_id"]) for e in data] == [(1, "c1")]
    document = json.loads(cli.path.read_text(encoding="utf-8"))
    assert len(document["audit"]) == 1


def test_a_backup_without_a_trail_restores_an_empty_one(v2_file, tmp_path) -> None:
    wrapper = {
        "backup": {"created_at": "2025-10-01T00:00:00Z", "source": "v2.json", "counts": {}},
        "document": json.loads(v2_file.read_text(encoding="utf-8")),
    }
    old = tmp_path / "hirelane-20251001T000000Z.json"
    old.write_text(json.dumps(wrapper), encoding="utf-8")
    hl = Hirelane.memory(clock=clock())
    seed(hl)
    backup.restore(old, hl.store)
    assert hl.audit() == []
    assert hl.candidate("c1").name == "Radia Perlman"
