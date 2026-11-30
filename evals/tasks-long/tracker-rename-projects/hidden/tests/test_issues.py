import pytest
from conftest import seed
from taskforge.errors import BadTransition, InvalidValue, NotFound


def test_filing_an_issue(tracker) -> None:
    tracker.add_project("WEB", "Website")
    issue = tracker.add_issue(
        "WEB", "Login times out", type="bug", priority="high", assignee="sam",
        reporter="kim", labels=["Auth", "ui", "auth"], estimate="3",
    )
    assert issue.id == "WEB-1"
    assert issue.project == "WEB"
    assert issue.status == "todo"
    assert issue.labels == ["auth", "ui"]
    assert issue.estimate == 3
    assert issue.watchers == ["kim", "sam"]
    assert tracker.issue("web-1") == issue
    assert issue.to_dict()["workspace"] == "WEB"


def test_bad_values_are_refused(tracker) -> None:
    tracker.add_project("WEB", "Website")
    with pytest.raises(InvalidValue):
        tracker.add_issue("WEB", "")
    with pytest.raises(InvalidValue):
        tracker.add_issue("WEB", "x", type="epic")
    with pytest.raises(InvalidValue):
        tracker.add_issue("WEB", "x", priority="asap")
    with pytest.raises(InvalidValue):
        tracker.add_issue("WEB", "x", estimate=-1)
    with pytest.raises(NotFound, match="No workspace 'API'."):
        tracker.add_issue("API", "x")
    with pytest.raises(NotFound):
        tracker.issue("WEB-9")
    with pytest.raises(NotFound):
        tracker.issue("nonsense")


def test_the_workflow(tracker) -> None:
    ids = seed(tracker)
    issue = tracker.issue(ids["docs"])
    with pytest.raises(BadTransition):
        tracker.transition(issue.id, "done")
    tracker.transition(issue.id, "in_progress")
    done = tracker.transition(issue.id, "done")
    assert done.resolved_at is not None
    assert not done.open
    reopened = tracker.transition(issue.id, "todo")
    assert reopened.resolved_at is None
    assert reopened.open


def test_listing_issues(tracker) -> None:
    ids = seed(tracker)
    assert [i.id for i in tracker.list_issues(project="WEB")] == ["WEB-1", "WEB-2", "WEB-3"]
    assert [i.id for i in tracker.list_issues(assignee="sam")] == ["API-1", "WEB-1"]
    assert [i.id for i in tracker.list_issues(status="done")] == [ids["signup"]]
    assert [i.id for i in tracker.list_issues(project="web", open_only=True)] == [
        "WEB-1",
        "WEB-3",
    ]
    with pytest.raises(NotFound):
        tracker.list_issues(project="NOPE")


def test_assigning_labelling_and_watching(tracker) -> None:
    ids = seed(tracker)
    issue = tracker.assign(ids["docs"], "lee")
    assert issue.assignee == "lee"
    assert issue.watchers == ["lee"]
    assert tracker.label(ids["docs"], "docs", "Writing").labels == ["docs", "writing"]
    assert tracker.unlabel(ids["docs"], "writing").labels == ["docs"]
    assert tracker.watch(ids["docs"], "kim").watchers == ["kim", "lee"]
    assert tracker.unwatch(ids["docs"], "lee").watchers == ["kim"]
    assert tracker.assign(ids["docs"], None).assignee == ""


def test_editing_an_issue(tracker) -> None:
    ids = seed(tracker)
    issue = tracker.update_issue(ids["docs"], title="Write the brand guide", priority="low")
    assert (issue.title, issue.priority) == ("Write the brand guide", "low")
    with pytest.raises(InvalidValue):
        tracker.update_issue(ids["docs"], status="done")


def test_milestones_belong_to_one_project(tracker) -> None:
    ids = seed(tracker)
    with pytest.raises(InvalidValue, match="Milestone m1 belongs to workspace WEB, not API."):
        tracker.update_issue(ids["limits"], milestone_id=ids["release"])
    assert [i.id for i in tracker.milestone_issues(ids["release"])] == ["WEB-1", "WEB-2"]
    assert [m.name for m in tracker.milestones(project="WEB")] == ["1.0"]
    assert tracker.milestones(project="API") == []
    assert tracker.milestone(ids["release"]).project == "WEB"


def test_comments(tracker) -> None:
    ids = seed(tracker)
    comment = tracker.comment(ids["docs"], "Started on it", author="ann")
    assert comment.issue_id == ids["docs"]
    assert [c.body for c in tracker.comments(ids["login"])] == ["Only on Safari"]
    assert "ann" in tracker.issue(ids["docs"]).watchers
    with pytest.raises(InvalidValue):
        tracker.comment(ids["docs"], "   ")
