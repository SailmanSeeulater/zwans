"""Rules 2 and 6: workspace events, payloads, and subscriptions made with the old names."""

import json

import pytest
from conftest import clock, keys_in, no_warnings, seed_new
from taskforge import Tracker
from taskforge.errors import InvalidValue
from taskforge.jobs.dispatcher import deliver


def events(tracker) -> list[str]:
    return [m.event for m in tracker.outbox()]


def test_the_workspace_events(tracker) -> None:
    tracker.subscribe("https://hooks.example/all", secret="s")
    with no_warnings():
        tracker.add_workspace("WEB", "Website")
        tracker.update_workspace("WEB", lead="sam")
        tracker.archive_workspace("WEB")
        tracker.unarchive_workspace("WEB")
    assert events(tracker) == [
        "workspace.created",
        "workspace.updated",
        "workspace.archived",
        "workspace.updated",
    ]
    created, updated, archived, back = tracker.outbox()
    assert created.payload == {"workspace": created.payload["workspace"]}
    assert created.payload["workspace"]["key"] == "WEB"
    assert updated.payload["changed"] == ["lead"]
    assert set(updated.payload) == {"workspace", "changed"}
    assert archived.payload["workspace"]["archived"] is True
    assert back.payload["changed"] == ["archived"]


def test_the_old_methods_send_the_new_events(tracker) -> None:
    tracker.subscribe("https://hooks.example/all", secret="s")
    tracker.add_project("WEB", "Website")
    tracker.update_project("WEB", name="Web shop")
    assert events(tracker) == ["workspace.created", "workspace.updated"]


def test_payloads_say_workspace(tracker) -> None:
    tracker.subscribe("https://hooks.example/all", secret="s")
    ids = seed_new(tracker)
    tracker.close_milestone(ids["release"])
    for message in tracker.outbox():
        assert "project" not in keys_in(message.payload), message.event
    by_event = {m.event: m.payload for m in tracker.outbox()}
    assert by_event["issue.created"]["issue"]["workspace"] == "API"
    assert by_event["issue.transitioned"]["issue"]["workspace"] == "WEB"
    assert by_event["comment.added"]["issue"]["workspace"] == "WEB"
    assert by_event["milestone.closed"]["milestone"]["workspace"] == "WEB"


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        (["project.created"], ["workspace.created"]),
        (["project.updated", "issue.created"], ["workspace.updated", "issue.created"]),
        (["project.created", "workspace.created"], ["workspace.created"]),
        (["workspace.updated", "project.updated", "comment.added"], ["workspace.updated", "comment.added"]),
    ],
)
def test_subscribing_to_old_event_names(tracker, given, stored) -> None:
    subscription = tracker.subscribe("https://hooks.example/x", given, secret="s")
    assert subscription.events == stored
    assert tracker.subscriptions()[0].events == stored


def test_old_event_names_get_the_new_events(tracker) -> None:
    tracker.subscribe("https://hooks.example/x", ["project.created", "project.archived"], secret="s")
    tracker.add_workspace("WEB", "Website")
    tracker.add_issue("WEB", "Login")
    tracker.archive_workspace("WEB")
    assert events(tracker) == ["workspace.created", "workspace.archived"]


def test_unknown_events_are_still_refused(tracker) -> None:
    with pytest.raises(InvalidValue):
        tracker.subscribe("https://hooks.example/x", ["project.deleted"])
    with pytest.raises(InvalidValue):
        tracker.subscribe("https://hooks.example/x", ["workspace.deleted"])


def test_a_subscription_follows_one_workspace(tracker) -> None:
    seed_new(tracker)
    with no_warnings():
        web = tracker.subscribe("https://hooks.example/web", secret="s", workspace="WEB")
    assert web.workspace == "WEB"
    tracker.add_issue("API", "Keys")
    tracker.add_issue("WEB", "Search")
    tracker.update_workspace("API", lead="ann")
    tracker.update_workspace("WEB", lead="ann")
    assert events(tracker) == ["issue.created", "workspace.updated"]
    assert [m.payload.get("issue", {}).get("id") for m in tracker.outbox()] == ["WEB-4", None]


def test_an_old_files_subscriptions_keep_working(v2_file) -> None:
    tracker = Tracker.open(v2_file, clock=clock())
    before = len(tracker.outbox())
    tracker.update_workspace("WEB", lead="ann")
    tracker.add_issue("API", "Keys")
    new = [(m.subscription_id, m.event) for m in tracker.outbox()[before:]]
    assert sorted(new) == [
        ("wh1", "issue.created"),
        ("wh1", "workspace.updated"),
        ("wh2", "workspace.updated"),
    ]


def test_deliveries_carry_the_new_names(tracker) -> None:
    tracker.subscribe("https://hooks.example/x", ["project.created"], secret="s")
    tracker.add_workspace("WEB", "Website")
    sent = []
    deliver(tracker, lambda url, body, headers: sent.append((json.loads(body), headers)) or 200)
    ((body, headers),) = sent
    assert body["event"] == "workspace.created"
    assert headers["X-Taskforge-Event"] == "workspace.created"
    assert body["data"]["workspace"]["key"] == "WEB"


def test_webhooks_from_the_command_line(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    code, out, err = cli(
        "webhook", "add", "https://hooks.example/x", "--event", "project.created",
        "--event", "issue.created", "--workspace", "WEB", "--secret", "s",
    )
    assert (code, err) == (0, "")
    assert out == "Added wh1   https://hooks.example/x  workspace.created, issue.created  [workspace WEB]\n"
    code, out, _ = cli("--json", "webhook", "list")
    (listed,) = json.loads(out)
    assert listed["events"] == ["workspace.created", "issue.created"]
    assert listed["workspace"] == "WEB"
    assert "project" not in listed
