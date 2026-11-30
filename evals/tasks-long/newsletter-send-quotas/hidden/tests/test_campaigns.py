import pytest
from conftest import seed
from mailroom.errors import Invalid


def test_sending_queues_one_message_per_active_subscriber(room, clock) -> None:
    ids = seed(room)
    room.unsubscribe(ids["cy"])
    campaign = room.send(ids["draft"])
    assert campaign.status == "sent"
    assert campaign.recipients == [ids["ada"], ids["bob"]]
    messages = [m for m in room.outbox() if m.kind == "campaign"]
    assert [(m.to, m.subject) for m in messages] == [
        ("ada@example.com", "March beans for Ada"),
        ("bob@example.com", "March beans for Bob"),
    ]
    assert {m.queued_at for m in messages} == {clock()}


def test_a_sent_campaign_cannot_be_sent_again_or_changed(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    with pytest.raises(Invalid):
        room.send(ids["draft"])
    with pytest.raises(Invalid):
        room.update_campaign(ids["draft"], subject="New")


def test_a_segment_narrows_the_audience(room) -> None:
    ids = seed(room)
    campaign = room.add_campaign(
        ids["news"], subject="VIP beans", body="...", segment_id=ids["vips"]
    )
    assert [s.id for s in room.audience(campaign.id)] == [ids["ada"]]
    room.send(campaign.id)
    assert room.campaign(campaign.id).recipients == [ids["ada"]]


def test_segment_rules(room) -> None:
    ids = seed(room)
    berlin = room.add_segment(ids["news"], "berlin", ["field:city=berlin"])
    not_vip = room.add_segment(ids["news"], "rest", ["tag!=vip", "email~bob"], match="all")
    either = room.add_segment(ids["news"], "either", ["tag=vip", "email~@example.com"], match="any")
    assert [s.id for s in room.segment_members(berlin.id)] == [ids["ada"]]
    assert [s.id for s in room.segment_members(not_vip.id)] == [ids["bob"]]
    assert len(room.segment_members(either.id)) == 3
    with pytest.raises(Invalid):
        room.add_segment(ids["news"], "bad", ["colour=red"])


def test_templates_fill_a_campaign(room) -> None:
    ids = seed(room)
    campaign = room.add_campaign(ids["news"], template_id=ids["welcome"])
    assert campaign.subject == 'Welcome, {{ name|default:"friend" }}'
    room.send(campaign.id)
    subjects = [m.subject for m in room.outbox() if m.campaign_id == campaign.id]
    assert subjects == ["Welcome, Ada", "Welcome, Bob", "Welcome, friend"]


def test_a_test_send_goes_to_the_given_addresses_only(room) -> None:
    ids = seed(room)
    messages = room.send_test(
        ids["draft"], ["me@acme.example", "ME@acme.example", "you@acme.example"]
    )
    assert [m.to for m in messages] == ["me@acme.example", "you@acme.example"]
    assert all(m.kind == "test" and m.subject.startswith("[Test] ") for m in messages)
    assert room.campaign(ids["draft"]).status == "draft"
    with pytest.raises(Invalid):
        room.send_test(ids["draft"], [])


def test_resend_reaches_only_newcomers(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    assert room.resend(ids["draft"]) == []
    dee = room.subscribe(ids["news"], "dee@example.com")
    messages = room.resend(ids["draft"])
    assert [m.to for m in messages] == ["dee@example.com"]
    assert room.campaign(ids["draft"]).recipients[-1] == dee.id
    notices = room.notices_of(ids["account"], "campaign.resent")
    assert [n.data["recipients"] for n in notices] == [0, 1]


def test_sending_posts_a_notice(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    notices = room.notices_of(ids["account"])
    assert [(n.kind, n.data) for n in notices] == [
        ("campaign.sent", {"campaign": ids["draft"], "recipients": 3})
    ]


def test_scheduling(room) -> None:
    ids = seed(room)
    campaign = room.schedule(ids["draft"], "2026-03-12T08:00")
    assert (campaign.status, campaign.scheduled_at) == ("scheduled", "2026-03-12T08:00:00Z")
    room.unschedule(campaign.id)
    assert room.campaign(campaign.id).status == "draft"
    with pytest.raises(Invalid):
        room.schedule(campaign.id, "next tuesday")
    room.cancel(campaign.id)
    with pytest.raises(Invalid):
        room.send(campaign.id)


def test_undoing_a_send_keeps_the_messages(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    assert room.undo() == "send campaign"
    assert room.campaign(ids["draft"]).status == "draft"
    assert len([m for m in room.outbox() if m.kind == "campaign"]) == 3
