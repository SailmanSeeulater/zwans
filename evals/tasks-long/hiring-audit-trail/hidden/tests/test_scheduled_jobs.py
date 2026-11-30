import pytest
from hirelane.clock import FixedClock
from hirelane.hirelane import Hirelane
from hirelane.jobs import deliver, run_auto_reject, run_reminders


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock("2026-03-01T09:00:00Z")


@pytest.fixture
def world(clock):
    hl = Hirelane.memory(clock=clock)
    job = hl.add_job("Analyst")
    ada = hl.add_candidate("Ada", emails=["ada@example.com"])
    grace = hl.add_candidate("Grace", emails=["grace@example.com"])
    first = hl.apply(ada.id, job.id)
    second = hl.apply(grace.id, job.id)
    return hl, first.id, second.id


def test_stale_applications_are_rejected(world, clock) -> None:
    hl, first, second = world
    clock.advance(days=20)
    hl.move(second, "screen")
    hl.move(second, "applied")
    clock.advance(days=11)
    assert run_auto_reject(hl) == [first]
    application = hl.application(first)
    assert (application.stage, application.reject_reason) == ("rejected", "stale")
    assert hl.application(second).stage == "applied"
    assert [m.template for m in hl.outbox()] == ["rejection"]
    assert run_auto_reject(hl) == []
    assert hl.undo() == "auto-reject"
    assert hl.application(first).stage == "applied"


def test_reminders_go_once(world, clock) -> None:
    hl, first, _ = world
    soon = hl.schedule_interview(first, "2026-03-02T08:00:00Z", "kim")
    later = hl.schedule_interview(first, "2026-03-04T08:00:00Z", "kim")
    assert run_reminders(hl) == [soon.id]
    assert hl.interview(soon.id).reminded_at == "2026-03-01T09:00:00Z"
    assert run_reminders(hl) == []
    templates = [m.template for m in hl.outbox()]
    assert templates.count("reminder") == 1
    clock.advance(days=2)
    assert run_reminders(hl) == [later.id]


def test_rescheduling_allows_another_reminder(world, clock) -> None:
    hl, first, _ = world
    interview = hl.schedule_interview(first, "2026-03-02T08:00:00Z", "kim")
    run_reminders(hl)
    hl.reschedule_interview(interview.id, "2026-03-02T09:00:00Z")
    assert hl.interview(interview.id).reminded_at is None
    assert run_reminders(hl) == [interview.id]


def test_delivery_retries_then_gives_up(world) -> None:
    hl, first, _ = world
    hl.reject(first)
    sent = []
    assert deliver(hl, sent.append) == {"sent": 1, "retry": 0, "failed": 0}
    assert sent[0].to == "ada@example.com"
    hl.reject(hl.applications(stage="applied")[0].id)

    def broken(message) -> None:
        raise OSError("mail server down")

    for _ in range(4):
        assert deliver(hl, broken)["retry"] == 1
    assert deliver(hl, broken)["failed"] == 1
    assert [m.status for m in hl.outbox()] == ["sent", "failed"]


def test_messages_follow_events(world) -> None:
    hl, first, _ = world
    hl.schedule_interview(first, "2026-03-03T10:00:00Z", "kim")
    offer = hl.create_offer(first, 50000, "2026-04-01")
    hl.send_offer(offer.id)
    assert [m.template for m in hl.outbox()] == ["invite", "offer"]
    assert hl.outbox()[1].subject == "Your offer from Example Ltd"
