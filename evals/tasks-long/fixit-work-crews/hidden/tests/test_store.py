import json

import pytest
from conftest import clock, seed
from fixit import Fixit
from fixit.errors import NothingToUndo, StoreError
from fixit.jobs.integrity import check
from fixit.store.backup import create_backup, list_backups, restore_backup


def test_save_and_reopen(path) -> None:
    fx = Fixit.open(path, clock=clock())
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-02T09:00")
    fx.save()
    again = Fixit.open(path, clock=clock())
    assert again.order(ids["tap"]) == fx.order(ids["tap"])
    assert again.visits() == fx.visits()
    assert [o.id for o in again.search("baker")] == [ids["tap"]]
    assert [o.id for o in again.find_orders("assignee:t1")] == [ids["tap"]]


def test_the_file_format(path) -> None:
    fx = Fixit.open(path, clock=clock())
    seed(fx)
    fx.save()
    document = json.loads(path.read_text("utf-8"))
    assert document["format"] == "fixit"
    assert document["version"] == 3
    assert document["tables"]["orders"]["wo1"]["assignees"] == ["t1"]
    assert "assignee" not in document["tables"]["orders"]["wo1"]


def test_a_v1_file_opens(v1_file) -> None:
    fx = Fixit.open(v1_file, clock=clock())
    assert [t.name for t in fx.list_technicians()] == ["Tom Baker", "Ann Lee"]
    assert fx.technician("t2").skills == ["electrical", "hvac"]
    assert fx.order("wo1").assignee == "t1"
    assert fx.order("wo2").assignee is None
    assert fx.visit("v1").technician_id == "t1"
    assert [o.id for o in fx.search("tap")] == ["wo1"]
    fx.save()
    assert json.loads(v1_file.read_text("utf-8"))["version"] == 3


def test_a_v2_file_opens_and_undoes(v2_file) -> None:
    fx = Fixit.open(v2_file, clock=clock())
    assert fx.order("wo1").assignee == "t2"
    assert fx.history()[0]["label"] == "assign"
    fx.undo()
    assert fx.order("wo1").assignee == "t1"
    assert fx.visit("v1").technician_id == "t1"


def test_newer_files_are_refused(path) -> None:
    path.write_text(json.dumps({"format": "fixit", "version": 99, "tables": {}}), "utf-8")
    with pytest.raises(StoreError):
        Fixit.open(path)


def test_undo_walks_back(fx) -> None:
    ids = seed(fx)
    fx.assign(ids["door"], ids["raj"])
    fx.schedule_visit(ids["door"], "2026-03-02T09:00")
    assert fx.undo() == "schedule visit"
    assert fx.visits() == []
    assert fx.order(ids["door"]).status == "assigned"
    assert fx.undo() == "assign"
    assert fx.order(ids["door"]).assignee is None


def test_nothing_to_undo(fx) -> None:
    with pytest.raises(NothingToUndo):
        fx.undo()


def test_a_failed_change_leaves_nothing_behind(fx) -> None:
    ids = seed(fx)
    before = fx.store.document()
    with pytest.raises(Exception):
        with fx.operation("half"):
            fx.orders.assign(ids["door"], ids["raj"])
            raise RuntimeError("boom")
    assert fx.store.document() == before
    assert [o.id for o in fx.find_orders("assignee:t3")] == []


def test_backup_and_restore(path) -> None:
    fx = Fixit.open(path, clock=clock())
    ids = seed(fx)
    fx.save()
    backup = create_backup(fx.store.document(), path, fx.clock)
    assert list_backups(path) == [backup]
    fx.assign(ids["door"], ids["raj"])
    fx.save()
    restore_backup(backup, path)
    again = Fixit.open(path, clock=clock())
    assert again.order(ids["door"]).assignee is None
    assert again.history() == []


def test_restoring_an_old_backup(path, v2_file) -> None:
    restore_backup(v2_file, path)
    fx = Fixit.open(path, clock=clock())
    assert fx.order("wo1").assignee == "t2"


def test_check_finds_problems(path) -> None:
    fx = Fixit.open(path, clock=clock())
    seed(fx)
    assert check(fx) == []
    fx.save()
    document = json.loads(path.read_text("utf-8"))
    document["tables"]["orders"]["wo2"]["assignees"] = ["t9"]
    path.write_text(json.dumps(document), "utf-8")
    problems = check(Fixit.open(path, clock=clock()))
    assert len(problems) == 1
    assert "wo2" in problems[0] and "t9" in problems[0]


def test_restore_refuses_a_broken_backup(path, tmp_path) -> None:
    fx = Fixit.open(path, clock=clock())
    seed(fx)
    fx.save()
    document = json.loads(path.read_text("utf-8"))
    document["tables"]["orders"]["wo1"]["unit_id"] = "u99"
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps(document), "utf-8")
    with pytest.raises(StoreError):
        restore_backup(broken, path)
