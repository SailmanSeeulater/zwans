"""Visits book the whole crew, check every member, and follow the crew when it changes.

Hours (all UTC): Tom Mon-Fri 08-16, Raj any time, Kim Mon-Fri 10-18. 2026-03-03 is a
Tuesday, 2026-03-07 a Saturday.
"""

import pytest
from conftest import crew_world
from fixit.errors import Conflict, OutsideHours, ValidationError


def test_a_visit_books_the_whole_crew(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    assert visit.technician_ids == [ids["tom"], ids["raj"]]
    assert visit.technician_id == ids["tom"]
    assert fx.visit(visit.id).technician_ids == [ids["tom"], ids["raj"]]
    assert fx.order(ids["boiler"]).status == "scheduled"


@pytest.mark.parametrize(
    "start,off",
    [
        ("2026-03-03T08:30", ["kim"]),  # before Kim starts
        ("2026-03-03T16:30", ["tom"]),  # after Tom stops
        ("2026-03-07T11:00", ["tom", "kim"]),  # Saturday: both off, in crew order
    ],
)
def test_outside_hours_lists_every_member_who_is(fx, start, off) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    with pytest.raises(OutsideHours) as caught:
        fx.schedule_visit(ids["boiler"], start, 60)
    assert caught.value.technician_ids == [ids[name] for name in off]
    for name in off:
        assert ids[name] in str(caught.value)
    assert fx.visits(order_id=ids["boiler"]) == []


def test_outside_hours_lists_members_in_crew_order(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["boiler"], [ids["kim"], ids["raj"], ids["tom"]])
    with pytest.raises(OutsideHours) as caught:
        fx.schedule_visit(ids["boiler"], "2026-03-07T11:00", 60)
    assert caught.value.technician_ids == [ids["kim"], ids["tom"]]


def test_hours_are_checked_before_clashes(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["door"], [ids["raj"]])
    fx.schedule_visit(ids["door"], "2026-03-03T17:00", 60)
    with pytest.raises(OutsideHours) as caught:  # Tom is off at 17:00, Raj is busy
        fx.schedule_visit(ids["boiler"], "2026-03-03T17:00", 60)
    assert caught.value.technician_ids == [ids["tom"]]


def test_conflict_lists_every_clashing_member_in_crew_order(fx) -> None:
    ids = crew_world(fx)
    fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 60)  # Tom
    fx.set_crew(ids["door"], [ids["raj"]])
    fx.schedule_visit(ids["door"], "2026-03-03T09:30", 60)  # Raj
    fx.set_crew(ids["boiler"], [ids["raj"], ids["kim"], ids["tom"]])
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(ids["boiler"], "2026-03-03T10:15", 30)
    assert not isinstance(caught.value, OutsideHours)
    assert caught.value.technician_ids == [ids["raj"]]
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 45)  # Kim starts at 10
    assert caught.value.technician_ids == [ids["raj"]]
    fx.set_crew(ids["boiler"], [ids["raj"], ids["tom"]])
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(ids["boiler"], "2026-03-03T09:45", 30)
    assert caught.value.technician_ids == [ids["raj"], ids["tom"]]
    assert ids["raj"] in str(caught.value) and ids["tom"] in str(caught.value)


def test_a_crew_visit_keeps_every_member_busy(fx) -> None:
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(ids["tap"], "2026-03-03T10:30", 60)
    assert caught.value.technician_ids == [ids["tom"]]
    fx.set_crew(ids["door"], [ids["raj"]])
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(ids["door"], "2026-03-03T10:30", 60)
    assert caught.value.technician_ids == [ids["raj"]]


def test_booked_visits_follow_the_crew(fx) -> None:
    ids = crew_world(fx)
    done = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.complete_visit(done.id)
    booked = fx.schedule_visit(ids["boiler"], "2026-03-04T11:00", 60)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    assert fx.visit(booked.id).technician_ids == [ids["tom"], ids["raj"], ids["kim"]]
    fx.set_lead(ids["boiler"], ids["raj"])
    assert fx.visit(booked.id).technician_ids == [ids["raj"], ids["tom"], ids["kim"]]
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    assert fx.visit(booked.id).technician_ids == [ids["raj"], ids["kim"]]
    assert fx.visit(booked.id).technician_id == ids["raj"]
    assert fx.visit(done.id).technician_ids == [ids["tom"], ids["raj"]]


def test_a_joining_member_must_fit_the_hours(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T09:00", 60)
    history = len(fx.history())
    with pytest.raises(OutsideHours) as caught:
        fx.add_to_crew(ids["boiler"], ids["kim"])
    assert caught.value.technician_ids == [ids["kim"]]
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]
    assert fx.visit(visit.id).technician_ids == [ids["tom"], ids["raj"]]
    assert len(fx.history()) == history


def test_a_joining_member_must_be_free(fx) -> None:
    ids = crew_world(fx)
    other = fx.create_order(ids["flat"], "Radiator", category="plumbing", assignee=ids["kim"])
    fx.schedule_visit(other.id, "2026-03-03T10:00", 60)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:30", 60)
    with pytest.raises(Conflict) as caught:
        fx.set_crew(ids["boiler"], [ids["tom"], ids["kim"]])
    assert caught.value.technician_ids == [ids["kim"]]
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


def test_only_joining_members_are_checked_and_listed(fx) -> None:
    ids = crew_world(fx)
    lee = fx.add_technician("Lee Moss", skills=["plumbing"], hours="mon-fri 12:00-20:00")
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.update_technician(ids["tom"], hours="mon-fri 12:00-16:00")  # Tom no longer fits
    with pytest.raises(OutsideHours) as caught:
        fx.set_crew(ids["boiler"], [ids["tom"], ids["kim"], lee.id])
    assert caught.value.technician_ids == [lee.id]
    order = fx.add_to_crew(ids["boiler"], ids["kim"])  # Tom isn't checked again
    assert order.assignees == [ids["tom"], ids["raj"], ids["kim"]]
    assert fx.visit(visit.id).technician_ids == [ids["tom"], ids["raj"], ids["kim"]]


def test_replacing_the_crew_moves_every_booked_visit(fx) -> None:
    ids = crew_world(fx)
    first = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    second = fx.schedule_visit(ids["boiler"], "2026-03-03T13:00", 60)
    fx.set_crew(ids["boiler"], [ids["kim"]])
    assert fx.visit(first.id).technician_ids == [ids["kim"]]
    assert fx.visit(second.id).technician_ids == [ids["kim"]]
    assert fx.visits(technician_id=ids["tom"], status="booked") == []


def test_rescheduling_checks_every_technician_it_books(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.set_crew(ids["door"], [ids["raj"]])
    fx.schedule_visit(ids["door"], "2026-03-03T14:00", 60)
    with pytest.raises(Conflict) as caught:
        fx.reschedule_visit(visit.id, "2026-03-03T14:30")
    assert caught.value.technician_ids == [ids["raj"]]
    with pytest.raises(OutsideHours) as caught:
        fx.reschedule_visit(visit.id, "2026-03-03T19:00")
    assert caught.value.technician_ids == [ids["tom"]]
    assert fx.reschedule_visit(visit.id, "2026-03-03T11:30").start == "2026-03-03T11:30"


def test_visits_by_technician_include_shared_ones(fx) -> None:
    ids = crew_world(fx)
    shared = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    alone = fx.schedule_visit(ids["tap"], "2026-03-03T08:00", 60)
    assert [v.id for v in fx.visits(technician_id=ids["tom"])] == [alone.id, shared.id]
    assert [v.id for v in fx.visits(technician_id=ids["raj"])] == [shared.id]
    assert fx.visits(technician_id=ids["kim"]) == []


def test_emptying_the_crew_cancels_booked_visits(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.subscribe("https://hooks.example/all", "*")
    fx.set_crew(ids["boiler"], [])
    assert fx.visit(visit.id).status == "cancelled"
    assert fx.order(ids["boiler"]).status == "new"
    assert [m.event for m in fx.outbox()] == ["order.assigned"]
    with pytest.raises(ValidationError):
        fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)


def test_undo_puts_visits_back_with_the_crew(fx) -> None:
    ids = crew_world(fx)
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.set_crew(ids["boiler"], [ids["kim"]])
    fx.undo()
    assert fx.visit(visit.id).technician_ids == [ids["tom"], ids["raj"]]
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]
