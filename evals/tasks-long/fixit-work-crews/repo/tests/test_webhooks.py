import pytest
from conftest import seed
from fixit.errors import NotFound, ValidationError


def events(fx) -> list[str]:
    return [message.event for message in fx.outbox()]


def test_every_change_is_queued(fx) -> None:
    fx.subscribe("https://hooks.example/all", "*")
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00")
    fx.complete_visit(visit.id)
    assert events(fx) == [
        "technician.created",
        "technician.created",
        "technician.created",
        "technician.created",
        "order.created",
        "order.created",
        "order.created",
        "visit.scheduled",
        "visit.completed",
    ]


def test_payload_shapes(fx) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/all", "*")
    fx.assign(ids["door"], ids["raj"])
    visit = fx.schedule_visit(ids["door"], "2026-03-02T09:00")
    assigned, scheduled = fx.outbox()
    assert assigned.event == "order.assigned"
    assert assigned.payload["previous"] is None
    order = assigned.payload["order"]
    assert order["id"] == ids["door"]
    assert order["assignee"] == ids["raj"]
    assert order["status"] == "assigned"
    assert scheduled.payload["visit"]["id"] == visit.id
    assert scheduled.payload["visit"]["technician_id"] == ids["raj"]


def test_reassigning_reports_the_previous_technician(fx) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/all", ["order.assigned"])
    fx.assign(ids["tap"], ids["raj"])
    fx.unassign(ids["tap"])
    first, second = fx.outbox()
    assert (first.payload["previous"], first.payload["order"]["assignee"]) == (
        ids["tom"],
        ids["raj"],
    )
    assert (second.payload["previous"], second.payload["order"]["assignee"]) == (ids["raj"], None)


def test_technician_filter(fx) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/raj", "*", technician_id=ids["raj"])
    fx.assign(ids["tap"], ids["raj"])  # about Raj (new) and Tom (previous)
    fx.update_order(ids["lights"], title="Lights flicker")  # about Ann only
    fx.unassign(ids["tap"])  # about Raj (previous)
    assert events(fx) == ["order.assigned", "order.assigned"]


def test_deactivation_events(fx) -> None:
    ids = seed(fx)
    second = fx.create_order(ids["upstairs"], "Dripping shower", category="plumbing")
    fx.assign(second.id, ids["tom"])
    fx.subscribe("https://hooks.example/all", "*")
    fx.deactivate_technician(ids["tom"])
    assert events(fx) == ["order.assigned", "order.assigned", "technician.deactivated"]
    assert [m.payload.get("order", {}).get("id") for m in fx.outbox()[:2]] == [
        ids["tap"],
        second.id,
    ]


def test_bad_subscriptions(fx) -> None:
    with pytest.raises(ValidationError):
        fx.subscribe("ftp://example", "*")
    with pytest.raises(ValidationError):
        fx.subscribe("https://hooks.example", ["order.exploded"])
    with pytest.raises(NotFound):
        fx.subscribe("https://hooks.example", "*", technician_id="t9")


def test_undo_sends_nothing_and_keeps_the_outbox(fx) -> None:
    ids = seed(fx)
    fx.subscribe("https://hooks.example/all", "*")
    fx.assign(ids["door"], ids["raj"])
    fx.undo()
    assert events(fx) == ["order.assigned"]
