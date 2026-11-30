"""Rule 1: the Python API's new names, and the 2.x names still working with a warning."""

import json
import warnings
from datetime import date

import pytest
from conftest import deprecated, no_warnings, seed_new
from taskforge.io.csv_export import csv_text
from taskforge.io.csv_import import import_csv
from taskforge.jobs.stale import stale_issues
from taskforge.reports import aging_report, summary_report, velocity_report


FILES: list = []


def twins(tmp_path):
    """Two trackers on files of their own, with the same history."""
    from conftest import clock
    from taskforge import Tracker

    FILES.clear()
    for name in ("first.json", "second.json"):
        tracker = Tracker.open(tmp_path / name, clock=clock())
        seed_new(tracker)
        FILES.append(tracker)
    return list(FILES)


def saved(tracker, tmp_path) -> dict:
    tracker.save()
    name = "first.json" if tracker is FILES[0] else "second.json"
    return json.loads((tmp_path / name).read_text())


def test_the_new_methods(tracker) -> None:
    with no_warnings():
        made = tracker.add_workspace("web", "Website", description="The shop", lead="sam")
        assert made.key == "WEB"
        assert tracker.workspace("WEB") == made
        tracker.add_workspace("OPS", "Operations")
        assert tracker.update_workspace("WEB", name="Web shop").name == "Web shop"
        assert tracker.archive_workspace("OPS").archived is True
        assert [w.key for w in tracker.workspaces()] == ["WEB"]
        assert [w.key for w in tracker.workspaces(include_archived=True)] == ["OPS", "WEB"]
        assert tracker.unarchive_workspace("OPS").archived is False
        assert tracker.export_workspace("WEB")["workspace"]["name"] == "Web shop"


def test_workspace_is_the_class_and_project_the_same_class() -> None:
    with no_warnings():
        import taskforge
        import taskforge.models
        from taskforge import Project, Workspace
        from taskforge.models import Project as ModelProject
        from taskforge.models import Workspace as ModelWorkspace

    assert Project is Workspace is ModelProject is ModelWorkspace
    assert taskforge.Workspace is taskforge.models.Workspace


def test_the_records_are_workspaces(tracker) -> None:
    with no_warnings():
        from taskforge import Workspace

        made = tracker.add_workspace("WEB", "Website")
        assert isinstance(made, Workspace)
        assert isinstance(tracker.workspace("WEB"), Workspace)


@pytest.mark.parametrize(
    ("old", "new", "args"),
    [
        ("project", "workspace", ("WEB",)),
        ("projects", "workspaces", ()),
        ("export_project", "export_workspace", ("WEB",)),
    ],
)
def test_old_reading_methods_warn_and_give_the_same(tracker, old, new, args) -> None:
    seed_new(tracker)
    with no_warnings():
        expected = getattr(tracker, new)(*args)
    got = deprecated(new, lambda: getattr(tracker, old)(*args))
    if old == "export_project":
        got.pop("exported_at")
        expected.pop("exported_at")
    assert got == expected


@pytest.mark.parametrize(
    ("old", "new", "call"),
    [
        ("add_project", "add_workspace", lambda t, name: getattr(t, name)("OPS", "Operations", lead="lee")),
        ("update_project", "update_workspace", lambda t, name: getattr(t, name)("WEB", name="Shop")),
        ("archive_project", "archive_workspace", lambda t, name: getattr(t, name)("API")),
    ],
)
def test_old_changing_methods_warn_and_do_the_same(tmp_path, old, new, call) -> None:
    first, second = twins(tmp_path)
    with no_warnings():
        expected = call(first, new)
    got = deprecated(new, lambda: call(second, old))
    assert got == expected
    assert saved(first, tmp_path) == saved(second, tmp_path)


def test_unarchive_project_still_works(tracker) -> None:
    seed_new(tracker)
    tracker.archive_workspace("API")
    assert deprecated("unarchive_workspace", lambda: tracker.unarchive_project("API")).archived is False


@pytest.mark.parametrize("record", ["issue", "milestone", "subscription"])
def test_old_attributes_warn_and_read_the_workspace(tracker, record) -> None:
    ids = seed_new(tracker)
    with no_warnings():
        sub = tracker.subscribe("https://hooks.example/web", workspace="WEB")
        thing = {
            "issue": tracker.issue(ids["login"]),
            "milestone": tracker.milestone(ids["release"]),
            "subscription": sub,
        }[record]
        assert thing.workspace == "WEB"
        assert thing.to_dict()["workspace"] == "WEB"
        assert "project" not in thing.to_dict()
    assert deprecated("workspace", lambda: thing.project) == "WEB"


KEYWORD_CALLS = [
    ("add_issue", lambda t, kw: t.add_issue(title="Search box", **{kw: "WEB"})),
    ("list_issues", lambda t, kw: t.list_issues(**{kw: "WEB"})),
    ("add_milestone", lambda t, kw: t.add_milestone(name="2.0", **{kw: "WEB"})),
    ("milestones", lambda t, kw: t.milestones(**{kw: "WEB"})),
    ("subscribe", lambda t, kw: t.subscribe("https://hooks.example/x", secret="s", **{kw: "WEB"})),
    ("summary_report", lambda t, kw: summary_report(t, **{kw: "WEB"}).to_dict()),
    (
        "velocity_report",
        lambda t, kw: velocity_report(t, today=date(2026, 3, 4), **{kw: "WEB"}).to_dict(),
    ),
    ("aging_report", lambda t, kw: aging_report(t, today=date(2026, 3, 9), **{kw: "WEB"}).to_dict()),
    ("csv_text", lambda t, kw: csv_text(t, **{kw: "WEB"})),
    ("stale_issues", lambda t, kw: [(i.id, d) for i, d in stale_issues(t, days=0, **{kw: "WEB"})]),
]


@pytest.mark.parametrize(("name", "call"), KEYWORD_CALLS, ids=[name for name, _ in KEYWORD_CALLS])
def test_the_old_keyword_argument_warns_and_does_the_same(tmp_path, name, call) -> None:
    first, second = twins(tmp_path)
    with no_warnings():
        expected = call(first, "workspace")
    got = deprecated("workspace", lambda: call(second, "project"))
    assert got == expected
    assert saved(first, tmp_path) == saved(second, tmp_path)


def test_import_csv_takes_default_workspace(tracker) -> None:
    seed_new(tracker)
    with no_warnings():
        import_csv(tracker, "title\nOne\n", default_workspace="API")
    assert tracker.issue("API-2").title == "One"
    deprecated("default_workspace", lambda: import_csv(tracker, "title\nTwo\n", default_project="API"))
    assert tracker.issue("API-3").title == "Two"


def test_the_old_export_function(tracker) -> None:
    from taskforge.io import json_export

    seed_new(tracker)
    with no_warnings():
        expected = json_export.export_workspace(tracker, "WEB")
    got = deprecated("export_workspace", lambda: json_export.export_project(tracker, "WEB"))
    got.pop("exported_at")
    expected.pop("exported_at")
    assert got == expected


@pytest.mark.parametrize(
    "call",
    [
        lambda t: t.add_issue(workspace="WEB", project="WEB", title="x"),
        lambda t: summary_report(t, workspace="WEB", project="WEB"),
    ],
)
def test_both_keywords_at_once_is_a_type_error(tracker, call) -> None:
    seed_new(tracker)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(TypeError):
            call(tracker)


def test_a_whole_session_with_the_new_names_never_warns(tracker, tmp_path) -> None:
    from taskforge import Tracker
    from taskforge.jobs.digest import send_digests
    from taskforge.jobs.dispatcher import deliver
    from taskforge.reports import burndown_report, render_summary, workload_report

    ids = seed_new(tracker)
    with no_warnings():
        tracker.subscribe("https://hooks.example/all", secret="s")
        tracker.update_workspace("WEB", name="Web shop")
        tracker.find("workspace:WEB is:open shop")
        tracker.save_filter("mine", "workspace:WEB assignee:sam")
        tracker.run_filter("mine")
        csv_text(tracker)
        render_summary(summary_report(tracker))
        workload_report(tracker).to_dict()
        burndown_report(tracker, ids["release"], today=date(2026, 3, 3)).to_dict()
        send_digests(tracker)
        deliver(tracker, lambda url, body, headers: 200)
        tracker.undo()
        path = tmp_path / "t.json"
        on_file = Tracker.open(path)
        seed_new(on_file)
        on_file.save()
        assert Tracker.open(path).issue(ids["login"]).workspace == "WEB"
