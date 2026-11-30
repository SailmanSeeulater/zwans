"""Notices go to every member of the crew, in crew order, before dispatch and the manager."""

from datetime import date

from conftest import crew_world
from fixit.clock import add_hours
from fixit.jobs.escalation import run_escalations
from fixit.jobs.reminders import run_reminders


def sent(notices, order_id: str | None = None) -> list[tuple[str, str]]:
    return [(n.to, n.kind) for n in notices if order_id is None or n.order_id == order_id]


def after(fx, order_id: str, hours: float) -> str:
    return add_hours(fx.order(order_id).due_at, hours)


def test_due_soon_goes_to_every_member(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["boiler"], [ids["raj"], ids["kim"], ids["tom"]])
    # normal priority: 72 hours, warned with less than 18 left
    notices = run_escalations(fx, after(fx, ids["boiler"], -17))
    assert sent(notices, ids["boiler"]) == [
        (ids["raj"], "due_soon"),
        (ids["kim"], "due_soon"),
        (ids["tom"], "due_soon"),
    ]
    assert sent(run_escalations(fx, after(fx, ids["boiler"], -16)), ids["boiler"]) == []


def test_due_soon_for_an_empty_crew_goes_to_dispatch(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["boiler"], [])
    notices = run_escalations(fx, after(fx, ids["boiler"], -17))
    assert sent(notices, ids["boiler"]) == [("dispatch", "due_soon")]


def test_overdue_goes_to_the_crew_then_dispatch(fx) -> None:
    ids = crew_world(fx)
    notices = run_escalations(fx, after(fx, ids["boiler"], 1))
    assert sent(notices, ids["boiler"]) == [
        (ids["tom"], "overdue"),
        (ids["raj"], "overdue"),
        ("dispatch", "overdue"),
    ]


def test_escalated_goes_to_the_crew_dispatch_and_manager(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    notices = run_escalations(fx, after(fx, ids["boiler"], 73))
    assert sent(notices, ids["boiler"]) == [
        (ids["tom"], "escalated"),
        (ids["raj"], "escalated"),
        (ids["kim"], "escalated"),
        ("dispatch", "escalated"),
        (f"manager:{ids['oak']}", "escalated"),
    ]


def test_notices_follow_crew_changes(fx) -> None:
    ids = crew_world(fx)
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    fx.add_to_crew(ids["boiler"], ids["kim"])
    notices = run_escalations(fx, after(fx, ids["boiler"], 1))
    assert [to for to, _ in sent(notices, ids["boiler"])] == [ids["raj"], ids["kim"], "dispatch"]


def test_the_escalation_webhook_is_about_every_member(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/raj", ["order.escalated"], technician_id=ids["raj"])
    run_escalations(fx, after(fx, ids["boiler"], 1))
    messages = fx.outbox()
    assert [m.payload["order"]["id"] for m in messages] == [ids["boiler"]]
    assert messages[0].payload["order"]["assignees"] == [ids["tom"], ids["raj"]]


def test_reminders_go_to_every_technician_a_visit_books(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    fx.set_lead(ids["boiler"], ids["kim"])
    fx.schedule_visit(ids["boiler"], "2026-03-03T13:00", 60)  # Kim, Tom, Raj
    fx.schedule_visit(ids["lights"], "2026-03-03T08:00", 60)  # Ann
    fx.schedule_visit(ids["tap"], "2026-03-03T10:00", 60)  # Tom
    notices = run_reminders(fx, date(2026, 3, 3))
    assert [(n.to, n.order_id) for n in notices] == [
        (ids["ann"], ids["lights"]),
        (ids["tom"], ids["tap"]),
        (ids["kim"], ids["boiler"]),
        (ids["tom"], ids["boiler"]),
        (ids["raj"], ids["boiler"]),
    ]
    assert {n.kind for n in notices} == {"visit_reminder"}
