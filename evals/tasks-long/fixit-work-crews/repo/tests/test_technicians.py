import pytest
from conftest import seed
from fixit.errors import ValidationError


def test_hours_from_text(fx) -> None:
    tech = fx.add_technician("Kim", skills=["hvac"], hours="mon-wed 08:00-12:00, sat 10:00-14:00")
    assert tech.hours == {
        "mon": "08:00-12:00",
        "tue": "08:00-12:00",
        "wed": "08:00-12:00",
        "sat": "10:00-14:00",
    }


def test_no_hours_means_any_time(fx) -> None:
    assert fx.add_technician("Night Owl").hours is None


@pytest.mark.parametrize("hours", ["mon 16:00-08:00", "funday 08:00-12:00", "mon 8-x"])
def test_bad_hours_are_refused(fx, hours) -> None:
    with pytest.raises(ValidationError):
        fx.add_technician("Kim", hours=hours)


def test_skills_are_checked_and_deduplicated(fx) -> None:
    tech = fx.add_technician("Kim", skills=["HVAC", "hvac", "plumbing"])
    assert tech.skills == ["hvac", "plumbing"]
    with pytest.raises(ValidationError):
        fx.add_technician("Kim", skills=["juggling"])


def test_update_only_records_real_changes(fx) -> None:
    ids = seed(fx)
    before = len(fx.history())
    fx.update_technician(ids["tom"], name="Tom Baker")
    assert len(fx.history()) == before
    tech = fx.update_technician(ids["tom"], name="Thomas Baker", skills=["plumbing", "hvac"])
    assert tech.name == "Thomas Baker"
    assert tech.skills == ["plumbing", "hvac"]


def test_listing_leaves_out_inactive_technicians(fx) -> None:
    ids = seed(fx)
    fx.deactivate_technician(ids["zoe"])
    assert [t.id for t in fx.list_technicians()] == [ids["tom"], ids["ann"], ids["raj"]]
    assert len(fx.list_technicians(include_inactive=True)) == 4


def test_deactivating_takes_them_off_their_orders(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-03T09:00")
    fx.deactivate_technician(ids["tom"])
    order = fx.order(ids["tap"])
    assert (order.assignee, order.status) == (None, "new")
    assert fx.visit(visit.id).status == "cancelled"
    assert fx.technician(ids["tom"]).active is False


def test_deactivating_leaves_closed_orders_alone(fx) -> None:
    ids = seed(fx)
    fx.complete_order(ids["tap"])
    fx.deactivate_technician(ids["tom"])
    assert fx.order(ids["tap"]).assignee == ids["tom"]


def test_technician_orders_lists_open_orders(fx) -> None:
    ids = seed(fx)
    second = fx.create_order(ids["upstairs"], "Dripping shower", category="plumbing")
    fx.assign(second.id, ids["tom"])
    assert [o.id for o in fx.technician_orders(ids["tom"])] == [ids["tap"], second.id]
    fx.complete_order(ids["tap"])
    assert [o.id for o in fx.technician_orders(ids["tom"])] == [second.id]
