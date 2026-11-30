import pytest
from conftest import seed
from fixit.clock import add_hours
from fixit.errors import NotFound, ValidationError


def test_ids_and_statuses(fx) -> None:
    ids = seed(fx)
    assert (ids["tap"], ids["lights"], ids["door"]) == ("wo1", "wo2", "wo3")
    assert fx.order(ids["tap"]).status == "assigned"
    assert fx.order(ids["door"]).status == "new"
    assert fx.order(ids["door"]).assignee is None


def test_an_order_belongs_to_its_unit_and_building(fx) -> None:
    ids = seed(fx)
    order = fx.order(ids["door"])
    assert order.unit_id == ids["ground"]
    assert order.building_id == ids["oak"]


def test_deadline_is_creation_plus_sla_hours(fx) -> None:
    ids = seed(fx)
    tap = fx.order(ids["tap"])
    assert tap.due_at == add_hours(tap.created_at, 24)  # high
    door = fx.order(ids["door"])
    assert door.due_at == add_hours(door.created_at, 168)  # low


def test_changing_priority_moves_the_deadline_from_creation(fx) -> None:
    ids = seed(fx)
    order = fx.update_order(ids["door"], priority="emergency")
    assert order.due_at == add_hours(order.created_at, 4)


def test_bad_values_are_refused(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.create_order(ids["flat"], "Thing", category="gardening")
    with pytest.raises(ValidationError):
        fx.create_order(ids["flat"], "Thing", priority="urgent")
    with pytest.raises(ValidationError):
        fx.create_order(ids["flat"], "   ")
    with pytest.raises(NotFound):
        fx.create_order("u99", "Thing")
    assert len(fx.list_orders()) == 3


def test_assigning_checks_skills_and_activity(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.assign(ids["door"], ids["tom"])  # Tom doesn't do carpentry
    with pytest.raises(NotFound):
        fx.assign(ids["door"], "t99")
    fx.deactivate_technician(ids["raj"])
    with pytest.raises(ValidationError):
        fx.assign(ids["door"], ids["raj"])
    assert fx.order(ids["door"]).assignee is None


def test_general_orders_take_anyone(fx) -> None:
    ids = seed(fx)
    order = fx.create_order(ids["flat"], "Change a bulb", assignee=ids["zoe"])
    assert order.assignee == ids["zoe"]
    assert order.status == "assigned"


def test_assign_and_unassign(fx) -> None:
    ids = seed(fx)
    order = fx.assign(ids["door"], ids["raj"])
    assert (order.assignee, order.status) == (ids["raj"], "assigned")
    order = fx.unassign(ids["door"])
    assert (order.assignee, order.status) == (None, "new")


def test_assigning_the_same_technician_changes_nothing(fx) -> None:
    ids = seed(fx)
    before = len(fx.history())
    fx.assign(ids["tap"], ids["tom"])
    fx.unassign(ids["door"])
    assert len(fx.history()) == before


def test_category_change_checks_the_technician(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.update_order(ids["tap"], category="electrical")
    order = fx.update_order(ids["lights"], category="hvac")
    assert order.category == "hvac"


def test_status_moves(fx) -> None:
    ids = seed(fx)
    assert fx.start_order(ids["tap"]).status == "in_progress"
    assert fx.hold_order(ids["tap"]).status == "on_hold"
    assert fx.resume_order(ids["tap"]).status == "assigned"
    done = fx.complete_order(ids["tap"])
    assert done.status == "done"
    assert done.closed_at is not None
    with pytest.raises(ValidationError):
        fx.assign(ids["tap"], ids["raj"])
    assert fx.cancel_order(ids["door"]).status == "cancelled"


def test_starting_or_completing_needs_someone(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.start_order(ids["door"])
    with pytest.raises(ValidationError):
        fx.complete_order(ids["door"])


def test_send_to_vendor(fx) -> None:
    ids = seed(fx)
    glazier = fx.add_vendor("Door Doctors", ["carpentry"], "hi@doors.example")
    order = fx.send_to_vendor(ids["door"], glazier.id)
    assert (order.vendor_id, order.status) == (glazier.id, "on_hold")
    with pytest.raises(ValidationError):
        fx.send_to_vendor(ids["tap"], glazier.id)


def test_the_log_tells_the_story(fx) -> None:
    ids = seed(fx)
    fx.assign(ids["door"], ids["raj"])
    fx.add_order_note(ids["door"], "Hinge snapped", author="mia")
    kinds = [entry.kind for entry in fx.order_log(ids["door"])]
    assert kinds == ["created", "assigned", "note"]


def test_parts_default_to_the_assignee(fx) -> None:
    ids = seed(fx)
    use = fx.use_part(ids["tap"], "Washer", 2)
    assert (use.part, use.quantity, use.technician_id) == ("washer", 2, ids["tom"])
    with pytest.raises(ValidationError):
        fx.use_part(ids["tap"], "washer", 1, technician_id=ids["raj"])
    with pytest.raises(ValidationError):
        fx.use_part(ids["door"], "hinge")
    with pytest.raises(ValidationError):
        fx.use_part(ids["tap"], "washer", 0)
