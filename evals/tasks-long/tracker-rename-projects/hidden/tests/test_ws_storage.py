"""Rules 3 and 4: the version 3 data file, old files and their undo history, backups."""

import json
import shutil

import pytest
from conftest import DATA, clock, keys_in, no_warnings, seed_new
from taskforge import Tracker
from taskforge.errors import NotFound

V2_LABELS = [
    "update workspace",
    "add issue",
    "save filter",
    "save filter",
    "archive workspace",
    "transition",
    "transition",
    "comment",
    "transition",
    "add issue",
    "add issue",
    "add issue",
    "add issue",
    "add milestone",
    "subscribe",
    "add workspace",
    "add workspace",
    "add workspace",
    "subscribe",
]


def assert_no_old_names(document: dict) -> None:
    tables = {k: v for k, v in document["tables"].items() if k not in ("outbox", "mail")}
    assert "projects" not in document["tables"]
    assert not {"project", "projects"} & keys_in(tables)
    assert not {"project", "projects"} & keys_in(document["undo"])
    assert all(change["table"] != "projects" for e in document["undo"] for change in e["changes"])
    for row in document["tables"].get("subscriptions", {}).values():
        assert not any(name.startswith("project.") for name in row["events"])
    for row in document["tables"].get("filters", {}).values():
        assert "project:" not in row["query"].lower()


def test_a_new_file_is_version_3(path) -> None:
    tracker = Tracker.open(path, clock=clock())
    seed_new(tracker)
    tracker.subscribe("https://hooks.example/web", ["project.created"], workspace="WEB")
    tracker.update_workspace("API", lead="ann")
    tracker.save()
    document = json.loads(path.read_text())
    assert document["version"] == 3
    assert set(document["tables"]["workspaces"]) == {"WEB", "API"}
    assert document["tables"]["issues"]["WEB-1"]["workspace"] == "WEB"
    assert document["tables"]["milestones"]["m1"]["workspace"] == "WEB"
    assert document["tables"]["subscriptions"]["wh1"]["workspace"] == "WEB"
    assert_no_old_names(document)


def test_a_version_2_file_opens_as_workspaces(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    with no_warnings():
        assert [w.key for w in tracker.workspaces(include_archived=True)] == ["API", "OPS", "WEB"]
        assert tracker.workspace("OPS").archived is True
        assert tracker.workspace("WEB").name == "Web shop"
        assert tracker.issue("WEB-1").workspace == "WEB"
        assert [i.id for i in tracker.list_issues(workspace="API")] == ["API-1", "API-2"]
        assert tracker.milestone("m1").workspace == "WEB"
        assert [(s.id, s.workspace) for s in tracker.subscriptions()] == [("wh1", None), ("wh2", "WEB")]
        assert tracker.add_issue("WEB", "Next").id == "WEB-3"


def test_old_subscriptions_and_filters_are_upgraded(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    assert tracker.subscriptions()[1].events == [
        "workspace.updated",
        "issue.created",
        "workspace.archived",
    ]
    assert tracker.subscriptions()[0].events == ["*"]
    assert [f.query for f in tracker.saved_filters()] == [
        "workspace:WEB is:open",
        "label:auth -workspace:API",
    ]
    assert [i.id for i in tracker.run_filter("auth-not-api")] == ["WEB-1"]


def test_queued_messages_and_mails_stay_as_they_were(v2_file) -> None:
    raw = json.loads(v2_file.read_text())["tables"]
    tracker = Tracker.open(v2_file, clock=clock())
    outbox = [(m.id, m.event, m.payload) for m in tracker.outbox()]
    assert outbox == [(r["id"], r["event"], r["payload"]) for r in raw["outbox"].values()]
    assert outbox[0][1] == "project.created"
    mails = [(m.id, m.subject, m.body) for m in tracker.mail(unsent_only=False)]
    assert mails == [(r["id"], r["subject"], r["body"]) for r in raw["mail"].values()]
    tracker.save()
    saved = json.loads(v2_file.read_text())["tables"]
    assert saved["outbox"] == raw["outbox"]
    assert saved["mail"] == raw["mail"]


def test_the_undo_history_of_an_old_file_is_reworded(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    assert [entry["label"] for entry in tracker.history()] == V2_LABELS


def test_undoing_an_old_file_step_by_step(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    assert tracker.undo() == "update workspace"
    assert tracker.workspace("WEB").name == "Website"
    assert tracker.undo() == "add issue"
    with pytest.raises(NotFound):
        tracker.issue("API-2")
    assert tracker.undo() == "save filter"
    assert tracker.undo() == "save filter"
    assert tracker.saved_filters() == []
    assert tracker.undo() == "archive workspace"
    assert tracker.workspace("OPS").archived is False
    assert [i.id for i in tracker.find("workspace:OPS")] == ["OPS-1"]
    labels = [tracker.undo() for _ in V2_LABELS[5:]]
    assert labels == V2_LABELS[5:]
    assert tracker.workspaces(include_archived=True) == []
    assert tracker.list_issues() == []
    assert tracker.subscriptions() == []
    assert tracker.history() == []


def test_undo_after_upgrading_and_reopening(v2_file) -> None:
    Tracker.open(v2_file, clock=clock()).save()
    tracker = Tracker.open(v2_file, clock=clock())
    for _ in range(5):
        tracker.undo()
    assert tracker.workspace("OPS").archived is False
    assert tracker.workspace("WEB").name == "Website"
    tracker.save()
    assert_no_old_names(json.loads(v2_file.read_text()))


def test_an_upgraded_file_is_saved_as_version_3(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    tracker.comment("WEB-1", "Still on Safari 18")
    tracker.save()
    document = json.loads(v2_file.read_text())
    assert document["version"] == 3
    assert set(document["tables"]["workspaces"]) == {"API", "OPS", "WEB"}
    assert document["tables"]["issues"]["OPS-1"]["workspace"] == "OPS"
    assert_no_old_names(document)


def test_a_version_1_file_still_opens(v1_file) -> None:
    tracker = Tracker.open(v1_file, clock=clock())
    assert [w.key for w in tracker.workspaces()] == ["MOB", "WEB"]
    assert tracker.issue("WEB-3").workspace == "WEB"
    tracker.save()
    document = json.loads(v1_file.read_text())
    assert document["version"] == 3
    assert_no_old_names(document)


def test_new_backups(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    cli("workspace", "add", "API", "Public API")
    cli("issue", "add", "Login", "--workspace", "WEB")
    code, out, _ = cli("backup")
    made = sorted((cli.path.parent / "backups").glob("*.json"))[0]
    wrapper = json.loads(made.read_text())
    assert wrapper["document"]["version"] == 3
    assert wrapper["backup"]["counts"]["workspaces"] == 2
    assert "projects" not in wrapper["backup"]["counts"]
    assert_no_old_names(wrapper["document"])
    assert "2 workspaces, 1 issues" in cli("backups")[1]


def test_restoring_a_new_backup_keeps_the_workspaces(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    cli("issue", "add", "Login", "--workspace", "WEB")
    cli("backup")
    made = sorted((cli.path.parent / "backups").glob("*.json"))[0]
    cli("workspace", "add", "API", "Public API")
    code, out, _ = cli("restore", str(made))
    assert code == 0
    assert "1 workspaces" in out
    assert "project" not in out
    code, out, _ = cli("--json", "workspace", "list", "--all")
    assert [w["key"] for w in json.loads(out)] == ["WEB"]
    assert cli("issue", "show", "WEB-1")[0] == 0


def test_restoring_an_old_backup(cli, tmp_path) -> None:
    old = tmp_path / "v2-backup.json"
    shutil.copy(DATA / "v2-backup.json", old)
    code, out, _ = cli("restore", str(old))
    assert code == 0
    assert "3 workspaces" in out
    assert "project" not in out
    code, out, _ = cli("--json", "workspace", "list", "--all")
    assert [w["key"] for w in json.loads(out)] == ["API", "OPS", "WEB"]
    code, out, _ = cli("filter", "list")
    assert "workspace:WEB is:open" in out
    code, out, _ = cli("--json", "issue", "show", "OPS-1")
    assert json.loads(out)["workspace"] == "OPS"
    assert cli("history")[1] == "Nothing to undo.\n"


def test_listing_old_backups(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    folder = cli.path.parent / "backups"
    folder.mkdir()
    shutil.copy(DATA / "v2-backup.json", folder / "taskforge-20260205T000000Z.json")
    code, out, _ = cli("backups")
    assert "3 workspaces" in out
    assert "project" not in out
