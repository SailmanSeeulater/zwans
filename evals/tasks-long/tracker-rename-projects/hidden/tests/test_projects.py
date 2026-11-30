import pytest
from conftest import seed
from taskforge.errors import Conflict, InvalidValue, NotFound


def test_adding_and_reading_a_project(tracker) -> None:
    project = tracker.add_project("web", "Website", description="The shop", lead="sam")
    assert project.key == "WEB"
    assert tracker.project("WEB") == project
    assert tracker.project("web") == project
    assert project.to_dict()["name"] == "Website"
    assert "next_number" not in project.to_dict()


def test_project_keys_are_checked(tracker) -> None:
    with pytest.raises(InvalidValue, match="not a valid workspace key"):
        tracker.add_project("W", "Too short")
    with pytest.raises(InvalidValue):
        tracker.add_project("1WEB", "Starts with a digit")
    tracker.add_project("WEB", "Website")
    with pytest.raises(Conflict, match="Workspace WEB already exists."):
        tracker.add_project("web", "Again")


def test_unknown_project(tracker) -> None:
    with pytest.raises(NotFound, match="No workspace 'XYZ'."):
        tracker.project("XYZ")


def test_listing_projects(tracker) -> None:
    seed(tracker)
    tracker.add_project("OPS", "Operations")
    tracker.archive_project("OPS")
    assert [p.key for p in tracker.projects()] == ["API", "WEB"]
    assert [p.key for p in tracker.projects(include_archived=True)] == ["API", "OPS", "WEB"]


def test_updating_a_project(tracker) -> None:
    tracker.add_project("WEB", "Website")
    project = tracker.update_project("WEB", name="Web shop", lead="kim")
    assert (project.name, project.lead) == ("Web shop", "kim")
    with pytest.raises(InvalidValue):
        tracker.update_project("WEB", name="  ")
    with pytest.raises(InvalidValue):
        tracker.update_project("WEB", archived=True)


def test_an_archived_project_takes_no_new_issues(tracker) -> None:
    tracker.add_project("OPS", "Operations")
    tracker.archive_project("OPS")
    with pytest.raises(InvalidValue, match="Workspace OPS is archived."):
        tracker.add_issue("OPS", "Rotate certificates")
    with pytest.raises(InvalidValue):
        tracker.add_milestone("OPS", "Q2")
    tracker.unarchive_project("OPS")
    assert tracker.add_issue("OPS", "Rotate certificates").id == "OPS-1"


def test_issue_numbers_count_per_project_and_are_never_reused(tracker) -> None:
    tracker.add_project("WEB", "Website")
    tracker.add_project("API", "Public API")
    assert tracker.add_issue("WEB", "One").id == "WEB-1"
    assert tracker.add_issue("API", "One").id == "API-1"
    assert tracker.add_issue("WEB", "Two").id == "WEB-2"
    tracker.add_issue("WEB", "Three")
    tracker.undo()
    assert tracker.add_issue("WEB", "Three again").id == "WEB-3"
