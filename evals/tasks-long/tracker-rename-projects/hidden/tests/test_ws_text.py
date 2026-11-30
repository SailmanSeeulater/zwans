"""Rule 8: everything printed or written for people says workspace."""

from datetime import date

import pytest
from conftest import seed_new
from taskforge.errors import TrackerError
from taskforge.io.changelog import changelog
from taskforge.io.csv_import import import_csv
from taskforge.jobs.digest import send_digests
from taskforge.jobs.stale import stale_issues
from taskforge.reports import (
    aging_report,
    burndown_report,
    render_aging,
    render_burndown,
    render_summary,
    render_velocity,
    render_workload,
    summary_report,
    velocity_report,
    workload_report,
)

ERRORS = [
    (lambda t: t.workspace("XYZ"), "No workspace 'XYZ'."),
    (lambda t: t.add_workspace("web", "Again"), "Workspace WEB already exists."),
    (
        lambda t: t.add_workspace("W", "Short"),
        "'W' is not a valid workspace key (2-10 letters or digits, starting with a letter).",
    ),
    (lambda t: t.add_workspace("OPS", "  "), "A workspace needs a name."),
    (lambda t: t.update_workspace("WEB", archived=True), "Can't change 'archived' of a workspace."),
    (lambda t: t.add_issue("NOPE", "x"), "No workspace 'NOPE'."),
    (
        lambda t: t.update_issue("API-1", milestone_id="m1"),
        "Milestone m1 belongs to workspace WEB, not API.",
    ),
    (lambda t: t.add_milestone("WEB", "1.0"), "Workspace WEB already has a milestone '1.0'."),
    (
        lambda t: import_csv(t, "title\nUntitled\n"),
        "line 2: no workspace for this row (add a workspace column or use --workspace).",
    ),
    (lambda t: import_csv(t, "id,workspace,title\nWEB-1,API,x\n"), "line 2: WEB-1 is in workspace WEB, not API."),
]


@pytest.mark.parametrize(("call", "message"), ERRORS, ids=[m for _, m in ERRORS])
def test_error_messages(tracker, call, message) -> None:
    seed_new(tracker)
    with pytest.raises(TrackerError) as caught:
        call(tracker)
    assert str(caught.value) == message


def test_an_archived_workspace(tracker) -> None:
    seed_new(tracker)
    tracker.archive_workspace("API")
    with pytest.raises(TrackerError) as caught:
        tracker.add_issue("API", "x")
    assert str(caught.value) == "Workspace API is archived."


def test_mails_say_workspace(tracker) -> None:
    ids = seed_new(tracker)
    tracker.assign(ids["docs"], "ann")
    tracker.close_milestone(ids["release"])
    send_digests(tracker)
    mails = tracker.mail()
    assert len(mails) > 8
    for mail in mails:
        assert "project" not in (mail.subject + mail.body).lower(), mail.subject
    first = mails[0]
    assert "A new bug was filed in workspace Website." in first.body
    assert "taskforge: you get this because you watch the issue or lead the workspace.\n" in first.body
    comment = next(m for m in mails if m.subject.startswith("[WEB] New comment"))
    assert "\nWorkspace: Website\n" in comment.body
    closed = next(m for m in mails if "Milestone 1.0 closed" in m.subject)
    assert "Milestone 1.0 of workspace Website is closed: 1 of 2 issues done." in closed.body


@pytest.mark.parametrize(
    ("assignee_issues", "intro"),
    [
        (["API"], "You have 1 open issue in 1 workspace:"),
        (["WEB", "API", "OPS"], "You have 3 open issues in 3 workspaces:"),
    ],
)
def test_digest_counts_workspaces(tracker, assignee_issues, intro) -> None:
    for key in ("WEB", "API", "OPS"):
        tracker.add_workspace(key, key.title())
    for key in assignee_issues:
        tracker.add_issue(key, "Something", assignee="ann")
    send_digests(tracker)
    (digest,) = [m for m in tracker.mail() if m.subject == "Your open issues"]
    assert digest.body.startswith(intro + "\n")


def test_report_texts(tracker) -> None:
    ids = seed_new(tracker)
    texts = [
        render_summary(summary_report(tracker)),
        render_velocity(velocity_report(tracker, today=date(2026, 3, 4))),
        render_velocity(velocity_report(tracker, workspace="WEB", today=date(2026, 3, 4))),
        render_burndown(burndown_report(tracker, ids["release"], today=date(2026, 3, 3))),
        render_workload(workload_report(tracker)),
        render_aging(aging_report(tracker, today=date(2026, 3, 9))),
        render_aging(aging_report(tracker, workspace="API", today=date(2026, 3, 9))),
    ]
    for text in texts:
        assert "project" not in text.lower(), text
    assert texts[0].splitlines()[0].split()[:2] == ["Workspace", "Name"]
    assert texts[1].startswith("Velocity for all workspaces (last 4 weeks)\n")
    assert texts[2].startswith("Velocity for workspace WEB (last 4 weeks)\n")
    assert texts[3].startswith("Burndown for 1.0 (workspace WEB), 8 points\n")
    assert texts[4].splitlines()[0].split() == ["Assignee", "Open", "Points", "Workspaces"]
    assert texts[5].startswith("Open issues by age (all workspaces)\n")
    assert texts[6].startswith("Open issues by age (workspace API)\n")


def test_an_empty_summary(tracker) -> None:
    assert render_summary(summary_report(tracker)) == "No workspaces.\n"


def test_stale_texts(cli) -> None:
    cli("workspace", "add", "WEB", "Website")
    cli("issue", "add", "Login", "--workspace", "WEB")
    assert cli("stale", "--days", "5")[1] == "No stale issues in all workspaces.\n"
    assert cli("stale", "--days", "5", "--workspace", "WEB")[1] == "No stale issues in workspace WEB.\n"
    code, out, _ = cli("stale", "--days", "0")
    assert out.splitlines()[0] == "Stale issues in all workspaces (no change for 0 days or more):"


def test_stale_issues_by_workspace(tracker) -> None:
    seed_new(tracker)
    found = stale_issues(tracker, days=0, workspace="API")
    assert [issue.id for issue, _ in found] == ["API-1"]


def test_release_notes(tracker) -> None:
    ids = seed_new(tracker)
    text = changelog(tracker, ids["release"])
    assert text.splitlines()[2] == "Workspace: Website (WEB)"
    assert "project" not in text.lower()


@pytest.mark.parametrize(
    ("action", "label"),
    [
        (lambda t: t.add_workspace("OPS", "Operations"), "add workspace"),
        (lambda t: t.update_workspace("WEB", lead="ann"), "update workspace"),
        (lambda t: t.archive_workspace("WEB"), "archive workspace"),
        (lambda t: t.add_project("OPS", "Operations"), "add workspace"),
    ],
)
def test_undo_labels(tracker, action, label) -> None:
    seed_new(tracker)
    action(tracker)
    assert tracker.history()[0]["label"] == label
    assert tracker.undo() == label


def test_unarchive_label(tracker) -> None:
    seed_new(tracker)
    tracker.archive_workspace("WEB")
    tracker.unarchive_workspace("WEB")
    assert tracker.undo() == "unarchive workspace"


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (("workspace", "add", "OPS", "Operations"), "Added workspace OPS Operations\n"),
        (("workspace", "edit", "WEB", "--lead", "ann"), "Updated workspace WEB\n"),
        (("workspace", "archive", "API"), "Archived workspace API\n"),
        (("milestone", "add", "2.0", "--workspace", "WEB"), "Added milestone m2 2.0 to workspace WEB\n"),
    ],
)
def test_command_output(cli, argv, expected) -> None:
    cli("workspace", "add", "WEB", "Website", "--lead", "sam")
    cli("workspace", "add", "API", "Public API")
    cli("milestone", "add", "1.0", "--workspace", "WEB")
    cli("issue", "add", "Login", "--workspace", "WEB")
    code, out, err = cli(*argv)
    assert (code, out, err) == (0, expected, "")


def test_cards(cli) -> None:
    cli("workspace", "add", "WEB", "Website", "--lead", "sam")
    cli("milestone", "add", "1.0", "--workspace", "WEB")
    cli("issue", "add", "Login", "--workspace", "WEB", "--milestone", "1.0")
    assert cli("workspace", "show", "WEB")[1].splitlines()[0] == "Workspace WEB: Website"
    assert cli("issue", "show", "WEB-1")[1].splitlines()[1] == "Workspace: Website (WEB)"
    assert cli("milestone", "show", "m1")[1].splitlines()[1] == "Workspace: Website (WEB)"
    cli("workspace", "archive", "WEB")
    assert cli("workspace", "list")[1] == "No workspaces.\n"
    code, out, err = cli("workspace", "show", "NOPE")
    assert (code, out, err) == (1, "", "error: No workspace 'NOPE'.\n")
