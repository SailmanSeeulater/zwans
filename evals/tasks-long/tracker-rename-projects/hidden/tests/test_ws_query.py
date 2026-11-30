"""Rule 5: the workspace field in queries, `project` as its old name, saved filters."""

import pytest
from conftest import no_warnings, seed_new


def found(tracker, query: str) -> list[str]:
    return [issue.id for issue in tracker.find(query)]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("workspace:WEB", ["WEB-1", "WEB-2", "WEB-3"]),
        ("workspace:web,api is:open", ["API-1", "WEB-1", "WEB-3"]),
        ("-workspace:WEB", ["API-1"]),
        ("Workspace:WEB label:ui", ["WEB-1"]),
    ],
)
def test_the_workspace_field(tracker, query, expected) -> None:
    seed_new(tracker)
    with no_warnings():
        assert found(tracker, query) == expected


@pytest.mark.parametrize(
    "query",
    [
        "project:WEB",
        "project:web,api is:open",
        "Project:WEB label:ui login",
        "-Project:API priority:>=high",
    ],
)
def test_project_still_means_the_same(tracker, query) -> None:
    seed_new(tracker)
    new = query.replace("project:", "workspace:").replace("Project:", "workspace:")
    new = new.replace("PROJECT:", "workspace:")
    assert found(tracker, query) == found(tracker, new)
    assert found(tracker, query) != []


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("project:WEB", "workspace:WEB"),
        ("project:WEB is:open", "workspace:WEB is:open"),
        ("-Project:web is:open", "-workspace:web is:open"),
        ("PROJECT:api,web label:auth", "workspace:api,web label:auth"),
        ("is:open project:WEB -project:API", "is:open workspace:WEB -workspace:API"),
        ("projectx login", "projectx login"),
        ("title-project:x login", "title-project:x login"),
        ("label:project-x", "label:project-x"),
    ],
)
def test_saved_filters_are_stored_in_the_new_spelling(tracker, given, stored) -> None:
    seed_new(tracker)
    saved = tracker.save_filter("f", given)
    assert saved.query == stored
    assert tracker.saved_filter("f").query == stored


def test_saved_filters_run_the_same(tracker) -> None:
    seed_new(tracker)
    tracker.save_filter("old", "project:WEB is:open")
    tracker.save_filter("new", "workspace:WEB is:open")
    assert [i.id for i in tracker.run_filter("old")] == ["WEB-1", "WEB-3"]
    assert [i.id for i in tracker.run_filter("new")] == ["WEB-1", "WEB-3"]


def test_saved_filters_from_the_command_line(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    code, out, _ = cli("filter", "save", "mine", "--", "-Project:API", "is:open")
    assert out == "Saved filter f1 mine: -workspace:API is:open\n"
    code, out, _ = cli("filter", "list")
    assert "-workspace:API is:open" in out


def test_renaming_a_workspace_reindexes_its_issues(tracker) -> None:
    seed_new(tracker)
    with no_warnings():
        tracker.update_workspace("API", name="Partner gateway")
    assert found(tracker, "gateway") == ["API-1"]
    assert found(tracker, "public") == []
    tracker.update_project("WEB", name="Storefront")
    assert found(tracker, "storefront") == ["WEB-1", "WEB-2", "WEB-3"]
    tracker.undo()
    assert found(tracker, "storefront") == []
    assert found(tracker, "website login") == ["WEB-1"]


def test_find_on_an_upgraded_file(v2_file) -> None:
    from conftest import clock
    from taskforge import Tracker

    tracker = Tracker.open(v2_file, clock=clock())
    assert found(tracker, "workspace:WEB") == ["WEB-1", "WEB-2"]
    assert found(tracker, "project:OPS") == ["OPS-1"]
    tracker.update_workspace("OPS", name="Platform")
    assert found(tracker, "platform") == ["OPS-1"]
