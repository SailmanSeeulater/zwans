from conftest import seed
from mailroom import forms
from mailroom.io.csv_import import import_text
from mailroom.jobs import deliver, prune, run_jobs


def autoresponder_world(room):
    ids = seed(room)
    room.add_autoresponder(ids["news"], ids["welcome"], delay_minutes=30)
    room.add_autoresponder(ids["club"], ids["welcome"], delay_minutes=0)
    return ids


def test_scheduled_campaigns_go_out_when_due_in_order(room, clock) -> None:
    ids = seed(room)
    later = room.add_campaign(ids["news"], subject="Later", body="")
    room.schedule(later.id, "2026-03-10T12:00")
    room.schedule(ids["draft"], "2026-03-10T11:00")
    assert run_jobs(room).campaigns_sent == []
    clock.set("2026-03-10T12:00:00Z")
    report = run_jobs(room)
    assert report.campaigns_sent == [ids["draft"], later.id]
    assert room.campaign(later.id).status == "sent"
    assert run_jobs(room).campaigns_sent == []


def test_autoresponders_wait_for_their_delay(room, clock) -> None:
    ids = autoresponder_world(room)
    dee = room.subscribe(ids["news"], "dee@example.com", name="Dee")
    assert run_jobs(room).autoresponders_sent == []
    clock.advance(minutes=30)
    report = run_jobs(room)
    assert len(report.autoresponders_sent) == 1
    message = room.outbox()[-1]
    assert (message.kind, message.to, message.subject) == (
        "autoresponder",
        "dee@example.com",
        "Welcome, Dee",
    )
    assert message.subscriber_id == dee.id
    assert run_jobs(room).autoresponders_sent == []


def test_confirming_starts_the_autoresponders(room) -> None:
    ids = autoresponder_world(room)
    assert run_jobs(room).autoresponders_sent == []  # ada is still pending on club
    room.confirm(ids["ada_club"])
    assert len(run_jobs(room).autoresponders_sent) == 1


def test_form_signups_get_autoresponders_imports_do_not(room, clock) -> None:
    ids = autoresponder_world(room)
    forms.submit(room, ids["news"], {"email": "dee@example.com"})
    import_text(room, ids["news"], "email\neve@example.com\n")
    clock.advance(hours=1)
    sent = run_jobs(room).autoresponders_sent
    assert [room.outbox()[-1].to] == ["dee@example.com"]
    assert len(sent) == 1


def test_an_autoresponder_for_someone_who_left_is_skipped(room, clock) -> None:
    ids = autoresponder_world(room)
    dee = room.subscribe(ids["news"], "dee@example.com")
    room.unsubscribe(dee.id)
    clock.advance(hours=1)
    assert run_jobs(room).autoresponders_sent == []
    assert room.autoresponders.waiting() == []


def test_due_autoresponders_go_in_due_order(room, clock) -> None:
    ids = autoresponder_world(room)
    room.subscribe(ids["news"], "dee@example.com")
    clock.advance(minutes=10)
    room.subscribe(ids["club"], "eve@example.com", confirmed=True)  # due at once
    clock.advance(minutes=30)
    run_jobs(room)
    autoresponders = [m.to for m in room.outbox() if m.kind == "autoresponder"]
    assert autoresponders == ["eve@example.com", "dee@example.com"]  # by due time, not id


def test_delivery_marks_messages_delivered_and_prune_removes_old_ones(room, clock) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    failures = []

    def transport(message) -> None:
        if message.to == "bob@example.com" and not failures:
            failures.append(message.id)
            raise ConnectionError("try later")

    report = deliver(room, transport)
    assert len(report.delivered) == 3  # the confirmation for club, ada and cy
    assert [f[0] for f in report.failed] == failures
    assert len(deliver(room, transport).delivered) == 1
    clock.advance(days=10)
    assert prune(room, 30) == 0
    assert prune(room, 5) == 4
    assert room.outbox() == []


def test_bounces(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    changed = room.bounce("BOB@example.com")
    assert [s.id for s in changed] == [ids["bob"]]
    assert room.subscriber(ids["bob"]).status == "bounced"
    for _ in range(3):
        room.bounce("cy@example.com", hard=False)
    assert room.subscriber(ids["cy"]).status == "bounced"
    statuses = {m.to: m.status for m in room.outbox() if m.kind == "campaign"}
    assert statuses == {
        "ada@example.com": "queued",
        "bob@example.com": "bounced",
        "cy@example.com": "bounced",
    }
