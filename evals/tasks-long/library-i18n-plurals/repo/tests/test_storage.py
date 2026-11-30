import json
from datetime import date

import pytest
from conftest import seed
from shelfwise import FixedClock, Library
from shelfwise.errors import BackupError, NothingToUndo, StoreError
from shelfwise.storage.backup import create_backup, list_backups, read_backup, restore_backup


def test_save_and_reopen(path, clock) -> None:
    lib = Library.open(path, clock=clock)
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.save()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert (document["format"], document["version"]) == ("shelfwise", 2)
    again = Library.open(path, clock=clock)
    assert again.loans_of(ids["ada"])[0].due_on == date(2026, 3, 23)
    assert [t.id for t in again.search("eliot")] == [ids["middlemarch"]]
    assert again.undo() == "checkout"


def test_a_v1_file_opens(old_file, clock) -> None:
    lib = Library.open(old_file("library-v1.json"), clock=clock)
    assert lib.name == "Northside Library"
    assert lib.policy.loan_days == 14
    assert lib.title("t1").subjects == ["poetry", "victorian"]
    assert lib.copy("NS-0001").home_branch == "b1"
    [loan] = lib.loans_of("m1")
    assert loan.due_on == date(2025, 11, 20)
    assert lib.member("m2").status == "active"
    lib.save()
    assert json.loads(lib.path.read_text(encoding="utf-8"))["version"] == 2


def test_a_v2_file_opens(old_file, clock) -> None:
    lib = Library.open(old_file("library-v2.json"), clock=clock)
    assert [n.kind for n in lib.notices_of("m1")] == ["welcome", "hold_ready"]
    assert lib.history.entries()[0]["op"] == "place_hold"


def test_files_that_are_not_data_files(tmp_path, clock) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(StoreError, match="is not valid JSON"):
        Library.open(bad, clock=clock)
    other = tmp_path / "other.json"
    other.write_text('{"format": "something"}', encoding="utf-8")
    with pytest.raises(StoreError, match="not a shelfwise data file"):
        Library.open(other, clock=clock)
    newer = tmp_path / "newer.json"
    newer.write_text('{"format": "shelfwise", "version": 99}', encoding="utf-8")
    with pytest.raises(StoreError, match="newer shelfwise"):
        Library.open(newer, clock=clock)


def test_undo(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.renew(ids["m1"])
    assert [e["op"] for e in lib.history.entries()[:2]] == ["renew", "checkout"]
    assert lib.undo() == "renew"
    assert lib.loans_of(ids["ada"])[0].renewals == 0
    assert lib.undo() == "checkout"
    assert lib.copy(ids["m1"]).status == "available"


def test_nothing_to_undo(lib) -> None:
    with pytest.raises(NothingToUndo):
        lib.undo()


def test_a_failed_change_leaves_nothing_behind(lib) -> None:
    ids = seed(lib)
    lib.set_policy("max_loans", 1)
    lib.checkout(ids["m1"], ids["ada"])
    before = lib.history.entries()
    with pytest.raises(Exception):
        lib.checkout(ids["d1"], ids["ada"])
    assert lib.history.entries() == before
    assert lib.copy(ids["d1"]).status == "available"


def test_backups(path, clock) -> None:
    lib = Library.open(path, clock=clock)
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.save()
    first = create_backup(path, clock.today())
    second = create_backup(path, clock.today())
    assert [p.name for p in list_backups(path)] == [first.name, second.name]
    assert first.name == "library-2026-03-02-1.json"
    info = read_backup(first)
    assert (info.members, info.titles, info.copies, info.open_loans) == (3, 3, 4, 1)
    lib.checkin(ids["m1"], "MAIN")
    lib.save()
    restored = restore_backup(path, first)
    assert restored.open_loans == 1
    again = Library.open(path, clock=FixedClock("2026-03-03"))
    assert len(again.loans_of(ids["ada"])) == 1
    assert again.history.entries() == []


def test_restoring_old_and_broken_backups(path, old_file, tmp_path) -> None:
    info = restore_backup(path, old_file("library-v1.json"))
    assert (info.members, info.open_loans) == (2, 1)
    broken = tmp_path / "broken.json"
    broken.write_text("[]", encoding="utf-8")
    with pytest.raises(BackupError, match="can't be restored"):
        restore_backup(path, broken)
    with pytest.raises(BackupError, match="No backup at"):
        restore_backup(path, tmp_path / "missing.json")
