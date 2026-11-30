from datetime import date

import pytest
from conftest import seed
from shelfwise.errors import InvalidValue, PolicyError, StateError


def test_a_copy_on_the_shelf_at_the_pickup_branch_is_trapped_at_once(lib) -> None:
    ids = seed(lib)
    hold = lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    assert hold.status == "ready"
    assert hold.ready_until == date(2026, 3, 9)
    assert lib.copy(ids["d1"]).status == "on_hold_shelf"
    with pytest.raises(StateError, match="hold shelf for another member"):
        lib.checkout(ids["d1"], ids["ada"])
    lib.checkout(ids["d1"], ids["grace"])
    assert lib.hold(hold.id).status == "collected"


def test_a_copy_elsewhere_travels_to_the_pickup_branch(lib) -> None:
    ids = seed(lib)
    hold = lib.place_hold(ids["atlas"], ids["ada"], "MAIN")
    assert hold.status == "in_transit"
    assert lib.copy(ids["a1"]).status == "in_transit"
    with pytest.raises(StateError, match="on its way to Main Library"):
        lib.receive(ids["a1"], "EAST")
    route = lib.receive(ids["a1"], "MAIN")
    assert route.kind == "hold_shelf"
    assert lib.hold(hold.id).status == "ready"


def test_the_queue_is_first_come_first_served(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["d1"], ids["alan"])
    first = lib.place_hold(ids["dune"], ids["ada"], "MAIN")
    clock.advance()
    second = lib.place_hold(ids["dune"], ids["grace"], "EAST")
    assert [h.id for h in lib.queue(ids["dune"])] == [first.id, second.id]
    assert lib.holds.ahead_of(second) == 1
    result = lib.checkin(ids["d1"], "MAIN")
    assert result.route.kind == "hold_shelf"
    assert result.route.hold.id == first.id
    assert [h.id for h in lib.queue(ids["dune"])] == [second.id]


def test_cancelling_a_ready_hold_passes_the_copy_on(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["d1"], ids["alan"])
    first = lib.place_hold(ids["dune"], ids["ada"], "MAIN")
    second = lib.place_hold(ids["dune"], ids["grace"], "EAST")
    lib.checkin(ids["d1"], "MAIN")
    lib.cancel_hold(first.id)
    assert lib.hold(second.id).status == "in_transit"
    with pytest.raises(StateError, match="no longer active"):
        lib.cancel_hold(first.id)


def test_hold_rules(lib) -> None:
    ids = seed(lib)
    lib.place_hold(ids["middlemarch"], ids["ada"], "MAIN")
    with pytest.raises(StateError, match="already has a hold on Middlemarch"):
        lib.place_hold(ids["middlemarch"], ids["ada"], "EAST")
    lib.set_policy("max_holds", 2)
    lib.place_hold(ids["dune"], ids["ada"], "MAIN")
    with pytest.raises(PolicyError, match="already has 2 holds"):
        lib.place_hold(ids["atlas"], ids["ada"], "MAIN")
    lib.mark_lost(ids["a1"])
    with pytest.raises(InvalidValue, match="no copies that can be lent"):
        lib.place_hold(ids["atlas"], ids["grace"], "MAIN")


def test_transfers_list(lib) -> None:
    ids = seed(lib)
    lib.place_hold(ids["atlas"], ids["ada"], "MAIN")
    [transfer] = lib.transfers.in_transit()
    assert (transfer.from_branch, transfer.to_branch) == (ids["east"], ids["main"])
    assert transfer.reason == "hold"
