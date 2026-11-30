import json

import pytest
from conftest import seed
from taskforge.errors import InvalidValue
from taskforge.jobs.dispatcher import deliver


def test_events_go_to_the_subscriptions_that_want_them(tracker) -> None:
    everything = tracker.subscribe("https://hooks.example/all", secret="s")
    issues = tracker.subscribe("https://hooks.example/issues", ["issue.created"])
    seed(tracker)
    events = [m.event for m in tracker.outbox() if m.subscription_id == everything.id]
    assert events[:3] == ["workspace.created", "workspace.created", "milestone.created"]
    assert "comment.added" in events
    assert [m.event for m in tracker.outbox() if m.subscription_id == issues.id] == [
        "issue.created"
    ] * 4


def test_project_payloads(tracker) -> None:
    tracker.subscribe("https://hooks.example/all")
    tracker.add_project("WEB", "Website", lead="sam")
    tracker.update_project("WEB", name="Web shop")
    created, updated = tracker.outbox()
    assert created.payload["workspace"]["key"] == "WEB"
    assert updated.payload == {"workspace": updated.payload["workspace"], "changed": ["name"]}
    tracker.add_issue("WEB", "Login")
    assert tracker.outbox()[-1].payload["issue"]["workspace"] == "WEB"


def test_a_subscription_can_follow_one_project(tracker) -> None:
    tracker.add_project("WEB", "Website")
    tracker.add_project("API", "Public API")
    web = tracker.subscribe("https://hooks.example/web", project="WEB")
    assert web.project == "WEB"
    tracker.add_issue("WEB", "One")
    tracker.add_issue("API", "Two")
    tracker.archive_project("WEB")
    assert [m.event for m in tracker.outbox()] == ["issue.created", "workspace.archived"]


def test_subscriptions_are_checked(tracker) -> None:
    with pytest.raises(InvalidValue):
        tracker.subscribe("ftp://hooks.example")
    with pytest.raises(InvalidValue):
        tracker.subscribe("https://hooks.example", ["issue.deleted"])


def test_delivering(tracker) -> None:
    tracker.subscribe("https://hooks.example/all", ["project.created"], secret="s")
    tracker.add_project("WEB", "Website")
    sent = []

    def transport(url, body, headers):
        sent.append((url, json.loads(body), headers))
        return 200

    report = deliver(tracker, transport)
    assert report.summary() == "1 delivered, 0 to retry, 0 failed"
    url, body, headers = sent[0]
    assert body["event"] == "workspace.created"
    assert headers["X-Taskforge-Event"] == "workspace.created"
    assert tracker.outbox(pending_only=True) == []


def test_failed_deliveries_are_retried(tracker) -> None:
    tracker.subscribe("https://hooks.example/all", secret="s")
    tracker.add_project("WEB", "Website")
    report = deliver(tracker, lambda url, body, headers: 500)
    assert report.summary() == "0 delivered, 1 to retry, 0 failed"
    assert tracker.outbox(pending_only=True)[0].last_error == "HTTP 500"
