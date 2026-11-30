import json

import pytest
from conftest import clock, seed
from taskforge import Tracker
from taskforge.config import load_settings
from taskforge.errors import NothingToUndo, StoreError
from taskforge.io.csv_import import import_csv
from taskforge.store import backup


def test_saving_and_reopening(path) -> None:
    tracker = Tracker.open(path, clock=clock())
    ids = seed(tracker)
    tracker.save()
    again = Tracker.open(path, clock=clock())
    assert again.issue(ids["login"]) == tracker.issue(ids["login"])
    assert [i.id for i in again.find("safari")] == [ids["login"]]
    document = json.loads(path.read_text())
    assert document["version"] == 3
    assert set(document["tables"]["workspaces"]) == {"WEB", "API"}


def test_undo_across_runs(path) -> None:
    tracker = Tracker.open(path, clock=clock())
    seed(tracker)
    tracker.update_project("WEB", name="Web shop")
    tracker.save()
    again = Tracker.open(path, clock=clock())
    assert again.history()[0]["label"] == "update workspace"
    assert again.undo() == "update workspace"
    assert again.project("WEB").name == "Website"


def test_nothing_to_undo(tracker) -> None:
    with pytest.raises(NothingToUndo):
        tracker.undo()


def test_a_failed_command_changes_nothing(tracker) -> None:
    seed(tracker)
    before = json.dumps(tracker.store.tables, sort_keys=True)
    with pytest.raises(Exception), tracker.operation("broken"):
        tracker.issues.create("WEB", "Half done")
        raise RuntimeError("boom")
    assert json.dumps(tracker.store.tables, sort_keys=True) == before


def test_version_1_files_open(v1_file) -> None:
    tracker = Tracker.open(v1_file, clock=clock())
    assert [p.key for p in tracker.projects()] == ["MOB", "WEB"]
    checkout = tracker.issue("WEB-3")
    assert (checkout.project, checkout.status, checkout.labels) == ("WEB", "in_progress", ["checkout", "perf"])
    assert tracker.issue("WEB-1").status == "done"
    assert [c.id for c in tracker.comments("WEB-3")] == ["cm1", "cm2"]
    assert tracker.add_issue("WEB", "New").id == "WEB-4"
    tracker.save()
    assert json.loads(v1_file.read_text())["version"] == 3


def test_version_2_files_open_with_their_history(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    assert tracker.project("WEB").name == "Web shop"
    assert [f.query for f in tracker.saved_filters()] == ["workspace:WEB is:open", "label:auth -workspace:API"]
    assert [i.id for i in tracker.run_filter("web-open")] == ["WEB-1"]
    assert tracker.undo() == "update workspace"
    assert tracker.project("WEB").name == "Website"


def test_newer_files_are_refused(path) -> None:
    path.write_text(json.dumps({"format": "taskforge", "version": 99, "tables": {}}))
    with pytest.raises(StoreError, match="newer"):
        Tracker.open(path)


def test_backup_and_restore(path, tmp_path) -> None:
    tracker = Tracker.open(path, clock=clock())
    seed(tracker)
    made = backup.create_backup(tracker.store, tmp_path / "backups", tracker.clock)
    assert "2 workspaces, 4 issues" in backup.describe(made)
    tracker.add_issue("WEB", "After the backup")
    counts = backup.restore(made, tracker.store)
    assert counts["workspaces"] == 2
    tracker.rebuild_indexes()
    assert [i.id for i in tracker.list_issues(project="WEB")] == ["WEB-1", "WEB-2", "WEB-3"]
    assert tracker.history() == []


def test_settings(tmp_path) -> None:
    (tmp_path / "taskforge.toml").write_text('default_project = "web"\nstale_days = 7\n')
    settings = load_settings(tmp_path / "taskforge.toml", environ={})
    assert settings.stale_days == 7
    for environ, expected in (({}, "WEB-1"), ({"TASKFORGE_PROJECT": "api"}, "API-1")):
        settings = load_settings(tmp_path / "taskforge.toml", environ=environ)
        tracker = Tracker.memory(clock=clock(), settings=settings)
        tracker.add_project("WEB", "Website")
        tracker.add_project("API", "Public API")
        import_csv(tracker, "title\nUntitled\n")
        assert tracker.issue(expected).title == "Untitled"
