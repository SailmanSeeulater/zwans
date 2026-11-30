import pytest
from conftest import seed
from taskforge.errors import Conflict, NotFound, QueryError


def found(tracker, query: str) -> list[str]:
    return [issue.id for issue in tracker.find(query)]


def test_conditions(tracker) -> None:
    seed(tracker)
    assert found(tracker, "project:WEB") == ["WEB-1", "WEB-2", "WEB-3"]
    assert found(tracker, "project:web,api is:open") == ["API-1", "WEB-1", "WEB-3"]
    assert found(tracker, "-project:WEB") == ["API-1"]
    assert found(tracker, "assignee:sam label:auth") == ["API-1", "WEB-1"]
    assert found(tracker, "assignee:none") == ["WEB-3"]
    assert found(tracker, "priority:>=high") == ["API-1", "WEB-1"]
    assert found(tracker, "estimate:<=3") == ["WEB-1"]
    assert found(tracker, "milestone:1.0 status:done") == ["WEB-2"]
    assert found(tracker, "type:bug,story") == ["WEB-1", "WEB-2"]
    assert found(tracker, "PROJECT:API") == ["API-1"]


def test_text(tracker) -> None:
    seed(tracker)
    assert found(tracker, "safari") == ["WEB-1"]
    assert found(tracker, "log") == ["WEB-1"]
    assert found(tracker, "website") == ["WEB-1", "WEB-2", "WEB-3"]
    assert found(tracker, "project:WEB -login") == ["WEB-2", "WEB-3"]
    assert found(tracker, "nothing-like-this") == []


def test_the_index_follows_changes(tracker) -> None:
    ids = seed(tracker)
    tracker.comment(ids["docs"], "Use the typography from Figma")
    assert found(tracker, "typography") == [ids["docs"]]
    tracker.update_project("API", name="Partner gateway")
    assert found(tracker, "gateway") == ["API-1"]
    assert found(tracker, "public") == []
    tracker.transition(ids["docs"], "closed")
    assert found(tracker, "status:closed") == [ids["docs"]]
    tracker.undo()
    assert found(tracker, "status:closed") == []


def test_bad_queries(tracker) -> None:
    seed(tracker)
    with pytest.raises(QueryError):
        tracker.find("colour:red")
    with pytest.raises(QueryError):
        tracker.find("label:>a")
    with pytest.raises(QueryError):
        tracker.find("status:")


def test_saved_filters(tracker) -> None:
    seed(tracker)
    saved = tracker.save_filter("web-open", "project:WEB is:open", owner="sam")
    assert saved.query == "workspace:WEB is:open"
    assert [i.id for i in tracker.run_filter("web-open")] == ["WEB-1", "WEB-3"]
    assert [f.name for f in tracker.saved_filters(owner="sam")] == ["web-open"]
    with pytest.raises(Conflict):
        tracker.save_filter("WEB-open", "is:open")
    with pytest.raises(QueryError):
        tracker.save_filter("bad", "colour:red")
    tracker.delete_filter("web-open")
    with pytest.raises(NotFound):
        tracker.saved_filter("web-open")


def test_label_counts(tracker) -> None:
    ids = seed(tracker)
    assert tracker.label_counts() == {"auth": 2, "ui": 1}
    tracker.label(ids["docs"], "ui")
    assert tracker.label_counts() == {"auth": 2, "ui": 2}
