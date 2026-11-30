from conftest import seed
from taskforge.jobs.digest import send_digests


def mails_to(tracker, person: str) -> list:
    return [mail for mail in tracker.mail() if mail.to == person]


def test_a_new_issue_mails_its_assignee_and_reporter(tracker) -> None:
    tracker.add_project("WEB", "Website")
    tracker.add_issue("WEB", "Login times out", type="bug", assignee="sam", reporter="kim")
    mails = tracker.mail()
    assert [m.to for m in mails] == ["kim", "sam"]
    assert mails[0].subject == "[WEB] WEB-1 created: Login times out"
    assert "A new bug was filed in workspace Website." in mails[0].body
    assert "https://tracker.example/issues/WEB-1" in mails[0].body


def test_comments_mail_the_watchers_but_the_author(tracker) -> None:
    ids = seed(tracker)
    before = len(tracker.mail())
    tracker.comment(ids["login"], "Fixed on staging", author="sam")
    new = tracker.mail()[before:]
    assert sorted(m.to for m in new) == ["kim", "lee"]
    assert new[0].subject == "[WEB] New comment on WEB-1"
    assert "Workspace: Website\n" in new[0].body


def test_moves_and_assignments(tracker) -> None:
    ids = seed(tracker)
    before = len(tracker.mail())
    tracker.assign(ids["docs"], "ann")
    tracker.transition(ids["docs"], "in_progress")
    new = tracker.mail()[before:]
    assert [(m.to, m.subject) for m in new] == [
        ("ann", "[WEB] WEB-3 assigned to ann"),
        ("ann", "[WEB] WEB-3: todo -> in_progress"),
    ]
    assert "in workspace Website is now assigned to ann" in new[0].body


def test_closing_a_milestone_mails_the_lead(tracker) -> None:
    ids = seed(tracker)
    before = len(tracker.mail())
    tracker.close_milestone(ids["release"])
    (mail,) = tracker.mail()[before:]
    assert mail.to == "sam"
    assert mail.subject == "[WEB] Milestone 1.0 closed"
    assert "Milestone 1.0 of workspace Website is closed: 1 of 2 issues done." in mail.body


def test_archived_projects_send_nothing(tracker) -> None:
    ids = seed(tracker)
    tracker.archive_project("WEB")
    before = len(tracker.mail())
    tracker.comment(ids["login"], "Anyone?", author="ann")
    assert len(tracker.mail()) == before


def test_digests(tracker) -> None:
    seed(tracker)
    assert send_digests(tracker) == 1
    (digest,) = [m for m in tracker.mail() if m.subject == "Your open issues"]
    assert digest.to == "sam"
    assert digest.body.startswith("You have 2 open issues in 2 workspaces:\n")
    assert "WEB-1" in digest.body and "API-1" in digest.body


def test_sending_writes_eml_files(tracker, tmp_path) -> None:
    seed(tracker)
    count = len(tracker.mail())
    assert tracker.mailer.send_to_folder(tmp_path / "out") == count
    assert len(list((tmp_path / "out").glob("*.eml"))) == count
    assert tracker.mail() == []
