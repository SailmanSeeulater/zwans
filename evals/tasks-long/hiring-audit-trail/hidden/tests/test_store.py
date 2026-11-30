import json

import pytest
from conftest import clock, seed
from hirelane import Hirelane
from hirelane.errors import StoreError
from hirelane.store import backup


def test_saving_and_reopening(path) -> None:
    hl = Hirelane.open(path, clock=clock())
    ids = seed(hl)
    hl.save()
    again = Hirelane.open(path, clock=clock())
    assert again.candidate(ids["ada"]).salary_expectation == 55000
    assert [c.id for c in again.search("pydata")] == [ids["ada"]]
    assert again.board(ids["engineer"])["screen"] == [ids["grace_engineer"]]
    assert again.undo() == "add note"


def test_the_file_format(path) -> None:
    hl = Hirelane.open(path, clock=clock())
    seed(hl)
    hl.save()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["format"] == "hirelane"
    assert document["version"] == 3
    assert set(document["tables"]) >= {"jobs", "candidates", "applications", "interviews"}
    assert document["tables"]["candidates"]["c1"]["phone"] == "+44 20 7946 0000"


def test_a_version_1_file_opens(v1_file) -> None:
    hl = Hirelane.open(v1_file, clock=clock())
    margaret = hl.candidate("c1")
    assert margaret.emails == ["margaret@example.com"]
    assert margaret.salary_expectation == 62000
    assert hl.candidate("c2").salary_expectation == 58000
    assert hl.candidate("c3").emails == []
    assert hl.candidate("c3").salary_expectation is None
    assert hl.application("a1").stage == "screen"
    assert [c.stage for c in hl.application("a1").stage_changes()] == ["applied", "screen"]
    assert hl.job("j2").status == "closed"
    assert [c.id for c in hl.search("incident")] == ["c1"]
    hl.add_note("c2", "Second interview went well")
    hl.save()
    assert json.loads(v1_file.read_text(encoding="utf-8"))["version"] == 3


def test_newer_files_are_refused(path) -> None:
    path.write_text(json.dumps({"format": "hirelane", "version": 99, "tables": {}}))
    with pytest.raises(StoreError):
        Hirelane.open(path)


def test_backup_and_restore(path, tmp_path) -> None:
    hl = Hirelane.open(path, clock=clock())
    ids = seed(hl)
    hl.save()
    saved = backup.create_backup(hl.store, tmp_path / "backups", hl.clock)
    hl.forget_candidate(ids["ada"])
    hl.add_candidate("Someone New")
    counts = backup.restore(saved, hl.store)
    hl.rebuild_indexes()
    assert counts["candidates"] == 3
    assert hl.candidate(ids["ada"]).name == "Ada Lovelace"
    assert [c.id for c in hl.search("lovelace")] == [ids["ada"]]
    assert hl.history() == []
    assert backup.list_backups(tmp_path / "backups") == [saved]
    assert "3 candidates" in backup.describe(saved)


def test_a_damaged_backup_changes_nothing(path, tmp_path) -> None:
    hl = Hirelane.open(path, clock=clock())
    seed(hl)
    saved = backup.create_backup(hl.store, tmp_path / "backups", hl.clock)
    wrapper = json.loads(saved.read_text(encoding="utf-8"))
    del wrapper["document"]["tables"]["candidates"]["c2"]["name"]
    saved.write_text(json.dumps(wrapper), encoding="utf-8")
    with pytest.raises(StoreError):
        backup.restore(saved, hl.store)
    assert len(hl.list_candidates()) == 3
