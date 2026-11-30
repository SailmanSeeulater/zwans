"""The job runner under the message limit: held campaigns and waiting autoresponders."""

import json

from conftest import fill, limit, seed, warnings
from mailroom.jobs import run_jobs


def used(room, account_id="a1") -> int:
    return room.usage(account_id)["messages"]["used"]


def held_notices(room, account_id="a1") -> list[dict]:
    return [n.data for n in room.notices_of(account_id, "quota.exceeded")]


def scheduled_pair(room, ids):
    """The draft (3 recipients) due at 10:00 and a vips-only campaign (1) due at 11:00."""
    vip = room.add_campaign(ids["news"], subject="VIP", body="", segment_id=ids["vips"])
    room.schedule(ids["draft"], "2026-03-10T10:00")
    room.schedule(vip.id, "2026-03-10T11:00")
    return vip


def test_scheduled_sends_count(room, clock) -> None:
    ids = seed(room)
    scheduled_pair(room, ids)
    clock.set("2026-03-10T12:00:00Z")
    report = run_jobs(room)
    assert report.campaigns_held == []
    assert used(room) == 4


def test_a_campaign_that_does_not_fit_is_held_and_the_next_one_still_goes(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=2)
    vip = scheduled_pair(room, ids)
    clock.set("2026-03-10T12:00:00Z")
    report = run_jobs(room)
    assert report.campaigns_held == [ids["draft"]]
    assert report.campaigns_sent == [vip.id]
    draft = room.campaign(ids["draft"])
    assert (draft.status, draft.scheduled_at) == ("scheduled", "2026-03-10T10:00:00Z")
    assert held_notices(room) == [
        {"limit": "messages", "used": 0, "allowed": 2, "requested": 3, "campaign": ids["draft"]}
    ]
    assert used(room) == 1


def test_every_refused_try_posts_a_notice(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=2)
    room.schedule(ids["draft"], "2026-03-10T10:00")
    clock.set("2026-03-10T12:00:00Z")
    run_jobs(room)
    second = run_jobs(room)
    assert second.campaigns_held == [ids["draft"]]
    assert len(held_notices(room)) == 2


def test_a_held_campaign_goes_out_when_it_fits(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=3)
    room.send_test(ids["draft"], ["me@acme.example"])
    room.schedule(ids["draft"], "2026-03-10T10:00")
    clock.set("2026-03-31T12:00:00Z")
    assert run_jobs(room).campaigns_held == [ids["draft"]]
    clock.set("2026-04-01T08:00:00Z")
    report = run_jobs(room)
    assert (report.campaigns_sent, report.campaigns_held) == ([ids["draft"]], [])
    assert used(room) == 3


def autoresponders(room, ids, people: int):
    room.add_autoresponder(ids["news"], ids["welcome"], delay_minutes=5)
    return fill(room, ids["news"], people, prefix="new")


def test_autoresponders_go_while_they_fit_and_the_rest_wait(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=2)
    newcomers = autoresponders(room, ids, 3)
    clock.advance(minutes=10)
    report = run_jobs(room)
    assert len(report.autoresponders_sent) == 2
    assert report.autoresponders_waiting == 1
    sent_to = [m.subscriber_id for m in room.outbox() if m.kind == "autoresponder"]
    assert sent_to == newcomers[:2]
    waiting = room.autoresponders.waiting("a1")
    assert [e.subscriber_id for e in waiting] == [newcomers[2]]
    assert used(room) == 2


def test_waiting_autoresponders_go_out_next_month(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=1)
    newcomers = autoresponders(room, ids, 3)
    clock.advance(minutes=10)
    assert run_jobs(room).autoresponders_waiting == 2
    assert run_jobs(room).autoresponders_waiting == 2
    clock.set("2026-04-01T00:00:00Z")
    report = run_jobs(room)
    assert (len(report.autoresponders_sent), report.autoresponders_waiting) == (1, 1)
    clock.set("2026-05-01T00:00:00Z")
    run_jobs(room)
    sent_to = [m.subscriber_id for m in room.outbox() if m.kind == "autoresponder"]
    assert sent_to == newcomers


def test_campaigns_come_before_autoresponders(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=4)
    autoresponders(room, ids, 2)
    room.schedule(ids["draft"], "2026-03-10T09:05")
    clock.advance(minutes=10)
    report = run_jobs(room)
    # the draft now has 5 recipients: it doesn't fit and is held; both welcomes fit
    assert report.campaigns_held == [ids["draft"]]
    assert len(report.autoresponders_sent) == 2


def test_one_accounts_limit_does_not_hold_back_another(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=0)
    autoresponders(room, ids, 1)
    bistro = room.add_account("Bistro")
    menu = room.add_list(bistro.id, "Menu")
    hello = room.add_template(bistro.id, "hello", "Hello", "")
    room.add_autoresponder(menu.id, hello.id, delay_minutes=5)
    room.subscribe(menu.id, "hal@example.com")
    clock.advance(minutes=10)
    report = run_jobs(room)
    assert len(report.autoresponders_sent) == 1
    assert report.autoresponders_waiting == 1
    assert used(room, bistro.id) == 1


def test_entries_for_people_who_left_are_still_skipped(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=1)
    newcomers = autoresponders(room, ids, 2)
    room.unsubscribe(newcomers[0])
    clock.advance(minutes=10)
    report = run_jobs(room)
    assert len(report.autoresponders_sent) == 1
    assert report.autoresponders_waiting == 0
    assert [m.subscriber_id for m in room.outbox() if m.kind == "autoresponder"] == [newcomers[1]]


def test_the_autoresponder_pass_warns_once_with_the_count_after_it(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=10)
    room.send(ids["draft"])  # 3 of 10
    autoresponders(room, ids, 6)
    clock.advance(minutes=10)
    run_jobs(room)
    assert warnings(room, name="messages") == [
        {"limit": "messages", "used": 9, "allowed": 10, "period": "2026-03"}
    ]


def test_run_json_shows_held_and_waiting(cli, monkeypatch) -> None:
    cli("account", "add", "Acme Coffee")
    cli("list", "add", "News")
    cli("sub", "add", "l1", "ada@example.com")
    cli("sub", "add", "l1", "bob@example.com")
    cli("template", "add", "welcome", "--subject", "Welcome")
    cli("responder", "add", "l1", "t1", "--delay", "0")
    cli("sub", "add", "l1", "cy@example.com")
    cli("campaign", "add", "l1", "--subject", "Hi", "--body", "x")
    cli("campaign", "schedule", "c1", "2026-03-10T09:00")
    cli("account", "limit", "messages", "2")
    code, out, _ = cli("--json", "run")
    report = json.loads(out)
    assert report["campaigns_sent"] == []
    assert report["campaigns_held"] == ["c1"]
    assert len(report["autoresponders_sent"]) == 1
    assert report["autoresponders_waiting"] == 0
    kinds = [n["kind"] for n in json.loads(cli("--json", "notices")[1])]
    assert "quota.exceeded" in kinds
