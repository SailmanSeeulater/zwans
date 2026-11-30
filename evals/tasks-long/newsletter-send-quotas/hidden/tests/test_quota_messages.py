"""The monthly message limit: what counts, when it's refused, and months."""

import pytest
from conftest import client, counted, fill, limit, seed
from mailroom.errors import QuotaExceeded
from mailroom.jobs import deliver, prune


def used(room, account_id="a1") -> int:
    return room.usage(account_id)["messages"]["used"]


def test_a_campaign_counts_one_per_recipient(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    assert used(room) == 3


def test_confirmation_emails_never_count(room) -> None:
    ids = seed(room)
    assert used(room) == 0  # seed queued one confirmation
    room.subscribe(ids["club"], "dee@example.com")
    assert used(room) == 0


def test_confirmation_emails_are_never_refused(room) -> None:
    ids = seed(room)
    limit(room, messages=3)
    room.send(ids["draft"])
    dee = room.subscribe(ids["club"], "dee@example.com")
    assert dee.status == "pending"
    assert [m.to for m in room.outbox() if m.kind == "confirmation"][-1] == "dee@example.com"


def test_a_test_send_counts_one_per_address_sent_to(room) -> None:
    ids = seed(room)
    room.send_test(ids["draft"], ["me@acme.example", "ME@acme.example", "you@acme.example"])
    assert used(room) == 2


def test_a_resend_counts_only_the_new_recipients(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    fill(room, ids["news"], 2)
    room.resend(ids["draft"])
    assert used(room) == 5
    room.resend(ids["draft"])
    assert used(room) == 5


def test_a_send_that_fits_exactly_goes_out(room) -> None:
    ids = seed(room)
    limit(room, messages=3)
    assert room.send(ids["draft"]).status == "sent"
    assert used(room) == 3


def test_a_send_that_does_not_fit_queues_nothing(room) -> None:
    ids = seed(room)
    limit(room, messages=4)
    room.send_test(ids["draft"], ["me@acme.example", "you@acme.example"])
    with pytest.raises(QuotaExceeded) as refused:
        room.send(ids["draft"])
    error = refused.value
    assert (error.limit, error.used, error.allowed, error.requested) == ("messages", 2, 4, 3)
    assert room.campaign(ids["draft"]).status == "draft"
    assert room.campaign(ids["draft"]).recipients == []
    assert len(counted(room)) == 2
    assert used(room) == 2
    assert room.notices_of("a1", "campaign.sent") == []


def test_a_scheduled_campaign_that_does_not_fit_stays_scheduled(room) -> None:
    ids = seed(room)
    limit(room, messages=2)
    room.schedule(ids["draft"], "2026-03-20T08:00")
    with pytest.raises(QuotaExceeded):
        room.send(ids["draft"])
    campaign = room.campaign(ids["draft"])
    assert (campaign.status, campaign.scheduled_at) == ("scheduled", "2026-03-20T08:00:00Z")


def test_a_send_to_nobody_is_never_refused(room) -> None:
    ids = seed(room)
    limit(room, messages=0)
    empty = room.add_campaign(ids["club"], subject="Nobody active here", body="")
    assert room.send(empty.id).recipients == []


def test_a_test_send_that_does_not_fit_queues_nothing(room) -> None:
    ids = seed(room)
    limit(room, messages=1)
    with pytest.raises(QuotaExceeded) as refused:
        room.send_test(ids["draft"], ["me@acme.example", "you@acme.example"])
    assert (refused.value.used, refused.value.requested) == (0, 2)
    assert counted(room) == []
    room.send_test(ids["draft"], ["me@acme.example"])
    assert used(room) == 1


def test_a_resend_that_does_not_fit_queues_nothing(room) -> None:
    ids = seed(room)
    limit(room, messages=4)
    room.send(ids["draft"])
    fill(room, ids["news"], 2)
    with pytest.raises(QuotaExceeded) as refused:
        room.resend(ids["draft"])
    assert (refused.value.used, refused.value.requested) == (3, 2)
    assert len(room.campaign(ids["draft"]).recipients) == 3
    assert len(counted(room)) == 3


def test_each_month_starts_again_at_zero(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=3)
    room.send(ids["draft"])
    second = room.add_campaign(ids["news"], subject="Again", body="")
    with pytest.raises(QuotaExceeded):
        room.send(second.id)
    clock.set("2026-04-01T00:00:00Z")
    assert room.usage("a1")["period"] == "2026-04"
    assert used(room) == 0
    room.send(second.id)
    assert used(room) == 3
    assert {m.queued_at[:7] for m in counted(room)} == {"2026-03", "2026-04"}


def test_months_are_utc_calendar_months(room, clock) -> None:
    ids = seed(room)
    clock.set("2026-03-31T23:59:59Z")
    room.send_test(ids["draft"], ["me@acme.example"])
    assert used(room) == 1
    clock.advance(seconds=1)
    assert used(room) == 0
    room.send_test(ids["draft"], ["me@acme.example"])
    clock.set("2026-03-15T12:00:00Z")
    assert used(room) == 1


def test_bounces_delivery_and_pruning_change_nothing(room, clock) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    room.bounce("bob@example.com")
    assert used(room) == 3
    deliver(room)
    assert used(room) == 3
    clock.advance(days=3)
    assert prune(room, 1) == 4
    assert used(room) == 3


def test_undoing_a_send_gives_nothing_back(room) -> None:
    ids = seed(room)
    limit(room, messages=5)
    room.send(ids["draft"])
    assert room.undo() == "send campaign"
    assert room.campaign(ids["draft"]).status == "draft"
    assert used(room) == 3
    with pytest.raises(QuotaExceeded):
        room.send(ids["draft"])


def test_accounts_count_separately(room) -> None:
    ids = seed(room)
    bistro = room.add_account("Bistro")
    menu = room.add_list(bistro.id, "Menu")
    fill(room, menu.id, 2)
    special = room.add_campaign(menu.id, subject="Soup", body="")
    room.send(special.id)
    room.send(ids["draft"])
    assert used(room, "a1") == 3
    assert used(room, bistro.id) == 2


def test_the_cli_refuses_a_send(cli) -> None:
    cli("account", "add", "Acme Coffee")
    cli("list", "add", "News")
    cli("sub", "add", "l1", "ada@example.com")
    cli("sub", "add", "l1", "bob@example.com")
    cli("account", "limit", "messages", "1")
    cli("campaign", "add", "l1", "--subject", "Hi", "--body", "x")
    code, out, err = cli("campaign", "send", "c1")
    assert code == 1
    assert "messages quota exceeded: 0 of 1 used, 2 more requested" in err
    assert "draft" in cli("campaign", "show", "c1")[1]
    assert cli("campaign", "test", "c1", "me@acme.example")[0] == 0
    assert cli("campaign", "test", "c1", "me@acme.example")[0] == 1


def test_the_api_answers_403_for_sends(room) -> None:
    ids = seed(room)
    limit(room, messages=2)
    call = client(room)
    response = call("POST", f"/campaigns/{ids['draft']}/send")
    assert response["status"] == 403
    body = response["body"]
    assert (body["error"], body["limit"], body["used"], body["allowed"], body["requested"]) == (
        "quota_exceeded",
        "messages",
        0,
        2,
        3,
    )
    tests = call(
        "POST",
        f"/campaigns/{ids['draft']}/test",
        {"to": ["a@x.example", "b@x.example", "c@x.example"]},
    )
    assert tests["status"] == 403
    assert call("GET", f"/campaigns/{ids['draft']}")["body"]["status"] == "draft"
