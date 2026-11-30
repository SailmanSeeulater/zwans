"""The version 3 data file, upgrades of version 1 and 2 files (undo history included),
backups."""

import json

from conftest import clock, crew_world
from fixit import Fixit
from fixit.store.backup import create_backup, restore_backup


def test_the_file_stores_lists(path) -> None:
    fx = Fixit.open(path, clock=clock())
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.save()
    document = json.loads(path.read_text("utf-8"))
    assert document["version"] == 3
    boiler = document["tables"]["orders"][ids["boiler"]]
    assert boiler["assignees"] == [ids["tom"], ids["raj"]]
    assert "assignee" not in boiler
    assert document["tables"]["orders"][ids["door"]]["assignees"] == []
    visit = document["tables"]["visits"]["v1"]
    assert visit["technician_ids"] == [ids["tom"], ids["raj"]]
    assert "technician_id" not in visit


def test_crews_survive_reopening(path) -> None:
    fx = Fixit.open(path, clock=clock())
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.save()
    again = Fixit.open(path, clock=clock())
    assert again.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"], ids["kim"]]
    assert again.visit(visit.id).technician_ids == [ids["tom"], ids["raj"], ids["kim"]]
    again.undo()
    again.undo()
    assert again.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


def test_a_v2_file_becomes_crews_of_one(v2_file) -> None:
    fx = Fixit.open(v2_file, clock=clock())
    assert fx.order("wo1").assignees == ["t2"]
    assert fx.order("wo2").assignees == ["t3"]
    assert fx.order("wo3").assignees == []
    assert fx.visit("v1").technician_ids == ["t2"]
    assert fx.visit("v2").technician_ids == ["t3"]
    assert [o.id for o in fx.find_orders("assignee:t2")] == ["wo1"]


def test_undoing_a_change_saved_by_v2(v2_file) -> None:
    fx = Fixit.open(v2_file, clock=clock())
    assert fx.undo() == "assign"
    assert fx.order("wo1").assignees == ["t1"]
    assert fx.order("wo1").assignee == "t1"
    assert fx.visit("v1").technician_ids == ["t1"]
    fx.undo()  # use part
    fx.undo()  # complete visit
    assert fx.visit("v2").status == "booked"
    assert fx.visit("v2").technician_ids == ["t3"]
    assert [o.id for o in fx.find_orders("assignee:t1")] == ["wo1"]


def test_a_v2_file_is_saved_as_v3_undo_history_too(v2_file) -> None:
    fx = Fixit.open(v2_file, clock=clock())
    fx.save()
    document = json.loads(v2_file.read_text("utf-8"))
    assert document["version"] == 3
    for entry in document["undo"]:
        for change in entry["changes"]:
            before = change["before"]
            if before is None:
                continue
            assert "assignee" not in before and "technician_id" not in before
    again = Fixit.open(v2_file, clock=clock())
    again.undo()
    assert again.order("wo1").assignees == ["t1"]


def test_a_v1_file_becomes_crews_of_one(v1_file) -> None:
    fx = Fixit.open(v1_file, clock=clock())
    assert fx.order("wo1").assignees == ["t1"]
    assert fx.order("wo2").assignees == []
    assert fx.visit("v1").technician_ids == ["t1"]


def test_an_old_backup_restores_with_crews(path, v2_file) -> None:
    restore_backup(v2_file, path)
    assert json.loads(path.read_text("utf-8"))["version"] == 3
    fx = Fixit.open(path, clock=clock())
    assert fx.order("wo1").assignees == ["t2"]
    assert fx.visit("v1").technician_ids == ["t2"]


def test_a_backup_keeps_crews(path) -> None:
    fx = Fixit.open(path, clock=clock())
    ids = crew_world(fx)
    fx.save()
    backup = create_backup(fx.store.document(), path, fx.clock)
    fx.set_crew(ids["boiler"], [ids["kim"]])
    fx.save()
    restore_backup(backup, path)
    again = Fixit.open(path, clock=clock())
    assert again.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]
