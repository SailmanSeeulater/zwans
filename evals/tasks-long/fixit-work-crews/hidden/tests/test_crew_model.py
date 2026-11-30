"""Crews: the model, the calls that change them, their errors and their effect on status."""

import pytest
from conftest import crew_world, seed
from fixit.errors import NotFound, ValidationError


def test_an_order_has_a_crew_and_a_lead(fx) -> None:
    ids = crew_world(fx)
    boiler = fx.order(ids["boiler"])
    assert boiler.assignees == [ids["tom"], ids["raj"]]
    assert boiler.assignee == ids["tom"]
    assert boiler.status == "assigned"


def test_single_assignments_are_crews_of_one(fx) -> None:
    ids = seed(fx)
    assert fx.order(ids["tap"]).assignees == [ids["tom"]]
    assert fx.order(ids["door"]).assignees == []
    assert fx.order(ids["door"]).assignee is None


def test_create_with_assignee_and_assignees_is_an_error(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.create_order(ids["flat"], "Both", assignee=ids["tom"], assignees=[ids["raj"]])
    assert len(fx.list_orders()) == 3


def test_create_with_a_repeated_member_is_an_error(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.create_order(
            ids["flat"], "Twice", category="plumbing", assignees=[ids["tom"], ids["tom"]]
        )
    assert len(fx.list_orders()) == 3


def test_create_checks_every_member(fx) -> None:
    ids = seed(fx)
    with pytest.raises(ValidationError):
        fx.create_order(ids["flat"], "Pipes", category="plumbing", assignees=[ids["tom"], ids["ann"]])
    with pytest.raises(NotFound):
        fx.create_order(ids["flat"], "Pipes", category="plumbing", assignees=[ids["tom"], "t99"])
    assert len(fx.list_orders()) == 3


def test_create_with_an_empty_crew(fx) -> None:
    ids = seed(fx)
    order = fx.create_order(ids["flat"], "Later", assignees=[])
    assert (order.assignees, order.status) == ([], "new")


def test_assign_replaces_the_whole_crew(fx) -> None:
    ids = crew_world(fx)
    order = fx.assign(ids["boiler"], ids["kim"])
    assert order.assignees == [ids["kim"]]
    assert fx.order(ids["boiler"]).assignees == [ids["kim"]]


def test_set_crew(fx) -> None:
    ids = crew_world(fx)
    order = fx.set_crew(ids["door"], [ids["raj"]])
    assert (order.assignees, order.status) == ([ids["raj"]], "assigned")
    order = fx.set_crew(ids["boiler"], [ids["kim"], ids["tom"], ids["raj"]])
    assert order.assignees == [ids["kim"], ids["tom"], ids["raj"]]
    assert order.assignee == ids["kim"]


def test_set_crew_to_nobody_is_unassign(fx) -> None:
    ids = crew_world(fx)
    order = fx.set_crew(ids["boiler"], [])
    assert (order.assignees, order.status) == ([], "new")


def test_add_to_crew_appends(fx) -> None:
    ids = crew_world(fx)
    order = fx.add_to_crew(ids["boiler"], ids["kim"])
    assert order.assignees == [ids["tom"], ids["raj"], ids["kim"]]
    order = fx.add_to_crew(ids["door"], ids["raj"])
    assert (order.assignees, order.status) == ([ids["raj"]], "assigned")


def test_remove_from_crew(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    order = fx.remove_from_crew(ids["boiler"], ids["raj"])
    assert order.assignees == [ids["tom"], ids["kim"]]


def test_removing_the_lead_promotes_the_next(fx) -> None:
    ids = crew_world(fx)
    order = fx.remove_from_crew(ids["boiler"], ids["tom"])
    assert (order.assignees, order.assignee) == ([ids["raj"]], ids["raj"])


def test_removing_the_last_member_unassigns(fx) -> None:
    ids = seed(fx)
    visit = fx.schedule_visit(ids["tap"], "2026-03-03T09:00")
    order = fx.remove_from_crew(ids["tap"], ids["tom"])
    assert (order.assignees, order.status) == ([], "new")
    assert fx.visit(visit.id).status == "cancelled"


def test_set_lead_keeps_the_others_in_order(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    order = fx.set_lead(ids["boiler"], ids["kim"])
    assert order.assignees == [ids["kim"], ids["tom"], ids["raj"]]
    order = fx.set_lead(ids["boiler"], ids["raj"])
    assert order.assignees == [ids["raj"], ids["kim"], ids["tom"]]


@pytest.mark.parametrize(
    "call",
    [
        lambda fx, ids: fx.add_to_crew(ids["boiler"], ids["raj"]),  # already a member
        lambda fx, ids: fx.remove_from_crew(ids["boiler"], ids["kim"]),  # not a member
        lambda fx, ids: fx.set_lead(ids["boiler"], ids["kim"]),  # not a member
        lambda fx, ids: fx.set_crew(ids["boiler"], [ids["kim"], ids["kim"]]),  # twice
        lambda fx, ids: fx.add_to_crew(ids["boiler"], ids["ann"]),  # no plumbing
        lambda fx, ids: fx.set_crew(ids["boiler"], [ids["tom"], ids["zoe"]]),  # no plumbing
    ],
)
def test_refused_crew_changes_change_nothing(fx, call) -> None:
    ids = crew_world(fx)
    before = (fx.store.document(), len(fx.history()))
    with pytest.raises(ValidationError):
        call(fx, ids)
    assert (fx.store.document(), len(fx.history())) == before


def test_unknown_technicians_are_not_found(fx) -> None:
    ids = crew_world(fx)
    with pytest.raises(NotFound):
        fx.add_to_crew(ids["boiler"], "t99")
    with pytest.raises(NotFound):
        fx.set_crew(ids["boiler"], [ids["tom"], "t99"])
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


def test_inactive_technicians_cant_join(fx) -> None:
    ids = crew_world(fx)
    fx.deactivate_technician(ids["kim"])
    with pytest.raises(ValidationError):
        fx.add_to_crew(ids["boiler"], ids["kim"])
    with pytest.raises(ValidationError):
        fx.set_crew(ids["door"], [ids["raj"], ids["kim"]])


def test_closed_orders_keep_their_crew(fx) -> None:
    ids = crew_world(fx)
    fx.complete_order(ids["boiler"])
    for call in (
        lambda: fx.add_to_crew(ids["boiler"], ids["kim"]),
        lambda: fx.remove_from_crew(ids["boiler"], ids["raj"]),
        lambda: fx.set_lead(ids["boiler"], ids["raj"]),
        lambda: fx.set_crew(ids["boiler"], [ids["kim"]]),
    ):
        with pytest.raises(ValidationError):
            call()
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


@pytest.mark.parametrize(
    "call",
    [
        lambda fx, ids: fx.set_crew(ids["boiler"], [ids["tom"], ids["raj"]]),
        lambda fx, ids: fx.set_lead(ids["boiler"], ids["tom"]),
        lambda fx, ids: fx.assign(ids["tap"], ids["tom"]),
        lambda fx, ids: fx.unassign(ids["door"]),
        lambda fx, ids: fx.set_crew(ids["door"], []),
    ],
)
def test_a_call_that_changes_nothing_records_nothing(fx, call) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/all", "*")
    history = len(fx.history())
    logs = {oid: len(fx.order_log(oid)) for oid in (ids["boiler"], ids["tap"], ids["door"])}
    call(fx, ids)
    assert len(fx.history()) == history
    assert fx.outbox() == []
    assert {oid: len(fx.order_log(oid)) for oid in logs} == logs


def test_each_crew_change_is_one_undo_step(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    fx.set_lead(ids["boiler"], ids["kim"])
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    assert fx.order(ids["boiler"]).assignees == [ids["kim"], ids["raj"]]
    fx.undo()
    assert fx.order(ids["boiler"]).assignees == [ids["kim"], ids["tom"], ids["raj"]]
    fx.undo()
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"], ids["kim"]]
    fx.undo()
    assert fx.order(ids["boiler"]).assignees == [ids["tom"], ids["raj"]]


def test_status_only_moves_between_empty_and_not(fx) -> None:
    ids = crew_world(fx)
    fx.start_order(ids["boiler"])
    assert fx.add_to_crew(ids["boiler"], ids["kim"]).status == "in_progress"
    assert fx.remove_from_crew(ids["boiler"], ids["tom"]).status == "in_progress"
    fx.hold_order(ids["tap"])
    assert fx.unassign(ids["tap"]).status == "on_hold"


def test_category_change_checks_every_member(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["door"], [ids["raj"]])
    with pytest.raises(ValidationError):
        fx.update_order(ids["boiler"], category="carpentry")  # Tom doesn't do carpentry
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    assert fx.update_order(ids["boiler"], category="carpentry").category == "carpentry"


def test_complete_and_start_need_a_crew(fx) -> None:
    ids = crew_world(fx)
    fx.set_crew(ids["boiler"], [])
    with pytest.raises(ValidationError):
        fx.start_order(ids["boiler"])
    with pytest.raises(ValidationError):
        fx.complete_order(ids["boiler"])
