import pytest
from conftest import seed
from fixit.errors import Conflict, OutsideHours, ValidationError


def test_booking_a_visit_schedules_the_order(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 90)
    assert (visit.id, visit.technician_id, visit.minutes) == ("v1", ids["tom"], 90)
    assert visit.status == "booked"
    assert fx.order(ids["tap"]).status == "scheduled"


def test_visits_need_someone_assigned(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.schedule_visit(ids["door"], "2026-03-02T09:00")


@pytest.mark.parametrize(
    "start,minutes",
    [
        ("2026-03-02T07:30", 60),  # before Tom starts
        ("2026-03-02T15:30", 60),  # runs past 16:00
        ("2026-03-07T10:00", 30),  # a Saturday
    ],
)
def test_outside_working_hours(fx, start, minutes) -> None:
    ids = seed(fx)
    with pytest.raises(OutsideHours) as caught:
        fx.schedule_visit(ids["tap"], start, minutes)
    assert caught.value.technician_ids == [ids["tom"]]
    assert fx.visits() == []


def test_double_booking_is_refused(fx) -> None:
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    second = fx.create_order(ids["upstairs"], "Blocked drain", category="plumbing")
    fx.assign(second.id, ids["tom"])
    with pytest.raises(Conflict) as caught:
        fx.schedule_visit(second.id, "2026-03-02T09:30", 60)
    assert caught.value.technician_ids == [ids["tom"]]
    assert not isinstance(caught.value, OutsideHours)
    back_to_back = fx.schedule_visit(second.id, "2026-03-02T10:00", 60)
    assert back_to_back.start == "2026-03-02T10:00"


def test_rescheduling_checks_again(fx) -> None:
    ids = seed(fx)
    first = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    second = fx.schedule_visit(ids["tap"], "2026-03-02T11:00", 60)
    with pytest.raises(Conflict):
        fx.reschedule_visit(second.id, "2026-03-02T09:30")
    moved = fx.reschedule_visit(first.id, "2026-03-02T09:30")  # overlapping itself is fine
    assert moved.start == "2026-03-02T09:30"


def test_completing_and_cancelling(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    done = fx.complete_visit(visit.id, worked=45)
    assert (done.status, done.worked) == ("done", 45)
    assert fx.order(ids["tap"]).status == "in_progress"
    other = fx.schedule_visit(ids["lights"], "2026-03-02T09:00", 60)
    fx.cancel_visit(other.id)
    assert fx.order(ids["lights"]).status == "assigned"
    with pytest.raises(ValidationError):
        fx.cancel_visit(other.id)


def test_reassigning_moves_booked_visits(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    fx.assign(ids["tap"], ids["raj"])
    assert fx.visit(visit.id).technician_id == ids["raj"]


def test_reassigning_is_refused_when_the_new_technician_is_busy(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    shower = fx.create_order(ids["ground"], "Shower", category="plumbing", assignee=ids["raj"])
    fx.schedule_visit(shower.id, "2026-03-02T09:30", 60)
    with pytest.raises(Conflict) as caught:
        fx.assign(ids["tap"], ids["raj"])
    assert caught.value.technician_ids == [ids["raj"]]
    assert fx.order(ids["tap"]).assignee == ids["tom"]
    assert fx.visit(visit.id).technician_id == ids["tom"]


def test_unassigning_cancels_booked_visits(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 60)
    fx.unassign(ids["tap"])
    assert fx.visit(visit.id).status == "cancelled"
    assert fx.order(ids["tap"]).status == "new"


def test_listing_visits_by_technician(fx) -> None:
    ids = seed(fx)
    late = fx.schedule_visit(ids["tap"], "2026-03-03T13:00", 30)
    early = fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 30)
    fx.schedule_visit(ids["lights"], "2026-03-03T09:00", 30)
    assert [v.id for v in fx.visits(technician_id=ids["tom"])] == [early.id, late.id]


def test_done_order_cancels_remaining_visits(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-04T09:00", 60)
    fx.complete_order(ids["tap"])
    assert fx.visit(visit.id).status == "cancelled"
