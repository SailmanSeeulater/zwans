import csv
import io

import pytest
from conftest import seed
from taskforge.errors import ImportProblem
from taskforge.io.changelog import changelog
from taskforge.io.csv_export import csv_text
from taskforge.io.csv_import import import_csv
from taskforge.io.json_export import export_project


def rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def test_csv_export(tracker) -> None:
    seed(tracker)
    text = csv_text(tracker)
    assert text.splitlines()[0] == (
        "id,workspace,title,type,status,priority,assignee,reporter,labels,estimate,"
        "milestone,created_at,resolved_at"
    )
    first = rows(text)[1]
    assert (first["id"], first["workspace"], first["labels"], first["milestone"]) == (
        "WEB-1",
        "WEB",
        "auth;ui",
        "1.0",
    )
    assert [r["id"] for r in rows(csv_text(tracker, project="API"))] == ["API-1"]


def test_importing_new_issues(tracker) -> None:
    seed(tracker)
    text = (
        "Summary,Project,Type,Owner,Tags,Story Points,Status\n"
        "Search box,web,story,kim,ui;search,8,in_progress\n"
        "API keys,API,task,,,,\n"
    )
    result = import_csv(tracker, text)
    assert result.summary() == "2 created, 0 updated, 0 skipped"
    search = tracker.issue("WEB-4")
    assert (search.title, search.assignee, search.labels, search.estimate, search.status) == (
        "Search box",
        "kim",
        ["search", "ui"],
        8,
        "in_progress",
    )
    assert tracker.issue("API-2").title == "API keys"


def test_the_other_column_names_for_the_project(tracker) -> None:
    seed(tracker)
    import_csv(tracker, "title,proj\nOne,WEB\n")
    import_csv(tracker, "title,Project Key\nTwo,API\n")
    assert tracker.issue("WEB-4").title == "One"
    assert tracker.issue("API-2").title == "Two"


def test_importing_updates(tracker) -> None:
    seed(tracker)
    text = "id,title,priority,labels\nWEB-3,Write the style guide,high,docs\nAPI-1,,,auth\n"
    result = import_csv(tracker, text)
    assert result.summary() == "0 created, 1 updated, 1 skipped"
    assert tracker.issue("WEB-3").priority == "high"
    assert tracker.issue("WEB-3").labels == ["docs"]


def test_rows_without_a_project_use_the_default(tracker) -> None:
    seed(tracker)
    import_csv(tracker, "title\nUntitled\n", default_project="API")
    assert tracker.issue("API-2").title == "Untitled"
    with pytest.raises(ImportProblem, match="line 2: no workspace for this row"):
        import_csv(tracker, "title\nUntitled\n")


def test_a_bad_row_stops_the_whole_import(tracker) -> None:
    seed(tracker)
    with pytest.raises(ImportProblem, match="line 3: No workspace 'NOPE'."):
        import_csv(tracker, "title,project\nFine,WEB\nBad,NOPE\n")
    assert [i.id for i in tracker.list_issues(project="WEB")] == ["WEB-1", "WEB-2", "WEB-3"]
    with pytest.raises(ImportProblem, match="WEB-1 is in workspace WEB, not API."):
        import_csv(tracker, "id,project,title\nWEB-1,API,Moved\n")


def test_json_export(tracker) -> None:
    ids = seed(tracker)
    document = export_project(tracker, "web")
    assert document["workspace"]["key"] == "WEB"
    assert [i["id"] for i in document["issues"]] == ["WEB-1", "WEB-2", "WEB-3"]
    assert document["issues"][0]["workspace"] == "WEB"
    assert document["issues"][0]["comments"][0]["body"] == "Only on Safari"
    assert document["milestones"][0]["id"] == ids["release"]
    assert tracker.export_project("WEB")["workspace"] == document["workspace"]


def test_changelog(tracker) -> None:
    ids = seed(tracker)
    text = changelog(tracker, ids["release"])
    assert text.splitlines()[:4] == ["# Website 1.0", "", "Workspace: Website (WEB)", "Due: 2026-04-01"]
    assert "## Stories\n- WEB-2 Sign up with a magic link (kim)" in text
    assert text.endswith("Not done: 1 issue.\n")
