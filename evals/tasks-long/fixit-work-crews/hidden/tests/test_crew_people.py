"""Deactivating a crew member, and parts used by any member."""

import pytest
from conftest import crew_world
from fixit.errors import ValidationError


def test_deactivating_a_member_keeps_the_rest_of_the_crew(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.deactivate_technician(ids["raj"])
    order = fx.order(ids["boiler"])
    assert (order.assignees, order.status) == ([ids["tom"]], "scheduled")
    assert fx.visit(visit.id).technician_ids == [ids["tom"]]
    assert fx.visit(visit.id).status == "booked"


def test_deactivating_the_lead_promotes_the_next(fx) -> None:
    ids = crew_world(fx)
    fx.deactivate_technician(ids["tom"])
    assert fx.order(ids["boiler"]).assignees == [ids["raj"]]
    tap = fx.order(ids["tap"])  # Tom was its only member
    assert (tap.assignees, tap.status) == ([], "new")


def test_deactivating_the_only_member_cancels_visits(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 60)
    fx.deactivate_technician(ids["tom"])
    assert fx.visit(visit.id).status == "cancelled"


def test_deactivating_leaves_closed_crews_alone(fx) -> None:
    ids = crew_world(fx)
    fx.complete_order(ids["boiler"])
    fx.deactivate_technician(ids["raj"])
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


def test_deactivation_events(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/all", "*")
    fx.deactivate_technician(ids["tom"])
    messages = fx.outbox()
    assert [m.event for m in messages] == [
        "order.assigned",
        "order.assigned",
        "technician.deactivated",
    ]
    tap, boiler = messages[0].payload, messages[1].payload
    assert tap["order"]["id"] == ids["tap"]
    assert (tap["order"]["assignees"], tap["previous_assignees"]) == ([], [ids["tom"]])
    assert boiler["order"]["id"] == ids["boiler"]
    assert boiler["order"]["assignees"] == [ids["raj"]]
    assert boiler["previous_assignees"] == [ids["tom"], ids["raj"]]
    assert boiler["previous"] == ids["tom"]


def test_deactivation_is_one_undo_step(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.deactivate_technician(ids["tom"])
    fx.undo()
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]
    assert fx.order(ids["tap"]).assignees == [ids["tom"]]
    assert fx.visit(visit.id).technician_ids == [ids["tom"], ids["raj"]]
    assert fx.technician(ids["tom"]).active is True


def test_parts_default_to_the_lead(fx) -> None:
    ids = crew_world(fx)
    use = fx.use_part(ids["boiler"], "valve", 1)
    assert use.technician_id == ids["tom"]


def test_any_member_may_use_parts(fx) -> None:
    ids = crew_world(fx)
    use = fx.use_part(ids["boiler"], "valve", 2, technician_id=ids["raj"])
    assert use.technician_id == ids["raj"]
    with pytest.raises(ValidationError):
        fx.use_part(ids["boiler"], "valve", 1, technician_id=ids["kim"])


def test_parts_on_an_order_with_no_crew(fx) -> None:
    ids = crew_world(fx)
    with pytest.raises(ValidationError):
        fx.use_part(ids["door"], "hinge", 1)
    with pytest.raises(ValidationError):
        fx.use_part(ids["door"], "hinge", 1, technician_id=ids["raj"])
