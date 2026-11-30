from datetime import date

import pytest
from conftest import seed
from fixit.clock import add_hours
from fixit.jobs.dispatcher import deliver, sign
from fixit.jobs.escalation import run_escalations
from fixit.jobs.reminders import run_reminders


def sent(notices) -> list[tuple[str, str, str]]:
    return [(n.to, n.kind, n.order_id) for n in notices]


def after(fx, order_id: str, hours: float) -> str:
    """The time `hours` after the order's deadline (negative: before it)."""
    return add_hours(fx.order(order_id).due_at, hours)


def test_due_soon_goes_to_the_technician_once(fx) -> None:
    ids = seed(fx)
    # tap is high priority (24 hours): warned with less than 6 hours left
    assert run_escalations(fx, after(fx, ids["tap"], -7)) == []
    notices = run_escalations(fx, after(fx, ids["tap"], -5))
    assert sent(notices) == [(ids["tom"], "due_soon", ids["tap"])]
    assert run_escalations(fx, after(fx, ids["tap"], -4)) == []


def test_due_soon_without_anyone_goes_to_dispatch(fx) -> None:
    ids = seed(fx)
    fx.unassign(ids["tap"])
    notices = run_escalations(fx, after(fx, ids["tap"], -5))
    assert sent(notices) == [("dispatch", "due_soon", ids["tap"])]


def test_overdue_then_escalated(fx) -> None:
    ids = seed(fx)
    level1 = run_escalations(fx, after(fx, ids["tap"], 1))
    assert sent(level1) == [
        (ids["tom"], "overdue", ids["tap"]),
        ("dispatch", "overdue", ids["tap"]),
    ]
    assert run_escalations(fx, after(fx, ids["tap"], 2)) == []
    level2 = run_escalations(fx, after(fx, ids["tap"], 25))
    assert sent(level2) == [
        (ids["tom"], "escalated", ids["tap"]),
        ("dispatch", "escalated", ids["tap"]),
        (f"manager:{ids['elm']}", "escalated", ids["tap"]),
    ]
    assert fx.order(ids["tap"]).escalation_level == 2


def test_jumping_straight_to_level_two(fx) -> None:
    ids = seed(fx)
    now = after(fx, ids["tap"], 49)
    notices = [n for n in run_escalations(fx, now) if n.order_id == ids["tap"]]
    assert [n.kind for n in notices] == ["escalated", "escalated", "escalated"]


def test_orders_on_hold_and_closed_are_left_alone(fx) -> None:
    ids = seed(fx)
    fx.hold_order(ids["tap"])
    fx.complete_order(ids["lights"])
    fx.cancel_order(ids["door"])
    assert run_escalations(fx, "2026-04-01T00:00:00Z") == []


def test_escalation_sends_a_webhook(fx) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/esc", ["order.escalated"])
    run_escalations(fx, after(fx, ids["tap"], 1))
    messages = fx.outbox()
    assert [m.payload["order"]["id"] for m in messages] == [ids["tap"]]
    assert messages[0].payload["level"] == 1


def test_reminders_for_a_day(fx) -> None:
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-03T13:00", 60)
    fx.schedule_visit(ids["lights"], "2026-03-03T08:00", 60)
    fx.schedule_visit(ids["tap"], "2026-03-04T09:00", 60)
    notices = run_reminders(fx, date(2026, 3, 3))
    assert sent(notices) == [
        (ids["ann"], "visit_reminder", ids["lights"]),
        (ids["tom"], "visit_reminder", ids["tap"]),
    ]
    assert notices[1].text.startswith("13:00 wo1 Leaking tap")


def test_notices_survive_undo(fx) -> None:
    ids = seed(fx)
    run_escalations(fx, after(fx, ids["tap"], 1))
    fx.undo()
    assert len(fx.notices(to=ids["tom"])) == 1


def test_delivery_signs_and_retries(fx) -> None:
    ids = seed(fx)
    subscription = fx.subscribe("https://hooks.example/all", "*")
    fx.assign(ids["door"], ids["raj"])
    calls = []

    def send(url, body, headers):
        calls.append((url, body, headers))
        raise OSError("down")

    result = deliver(fx, send, now="2026-03-02T10:00:00Z")
    assert (result.sent, result.retrying) == (0, 1)
    url, body, headers = calls[0]
    assert headers["X-Fixit-Signature"] == sign(subscription.secret, body)
    assert deliver(fx, send, now="2026-03-02T10:00:30Z").retrying == 0  # not due yet
    result = deliver(fx, lambda *a: None, now="2026-03-02T10:01:00Z")
    assert result.sent == 1
    assert [m.status for m in fx.outbox()] == ["sent"]


@pytest.mark.parametrize("failures,status", [(4, "pending"), (5, "failed")])
def test_delivery_gives_up(fx, failures, status) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/all", "*")
    fx.assign(ids["door"], ids["raj"])

    def broken(*args):
        raise OSError("down")

    for day in range(failures):
        deliver(fx, broken, now=f"2027-01-{day + 1:02d}T00:00:00Z")
    assert fx.outbox()[0].status == status
