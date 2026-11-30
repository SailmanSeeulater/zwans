from datetime import date

import pytest
from conftest import seed
from shelfwise.errors import InvalidValue, NotFound, PolicyError, StateError


def test_checkout_and_return_on_time(lib, clock) -> None:
    ids = seed(lib)
    loan = lib.checkout(ids["m1"], ids["ada"])
    assert loan.due_on == date(2026, 3, 23)
    assert lib.copy(ids["m1"]).status == "on_loan"
    clock.advance(10)
    result = lib.checkin(ids["m1"], "MAIN")
    assert result.days_late == 0
    assert result.blocked_until is None
    assert result.route.kind == "shelf"
    assert lib.copy(ids["m1"]).status == "available"
    assert lib.loans_of(ids["ada"]) == []
    assert len(lib.loans_of(ids["ada"], include_returned=True)) == 1


def test_members_by_card_or_id(lib) -> None:
    ids = seed(lib)
    assert lib.member("100002").id == ids["grace"]
    assert lib.checkout(ids["d1"], "100002").member_id == ids["grace"]
    with pytest.raises(NotFound, match="No member '999999'"):
        lib.member("999999")


def test_member_details_are_checked(lib) -> None:
    seed(lib)
    with pytest.raises(InvalidValue, match="not a card number"):
        lib.add_member("Short", "123")
    with pytest.raises(InvalidValue, match="already belongs"):
        lib.add_member("Twin", "100001")
    with pytest.raises(InvalidValue, match="not an email address"):
        lib.add_member("Nomail", "100009", "nobody")
    updated = lib.update_member("m3", email="alan@example.org", branch="EAST")
    assert (updated.email, updated.branch_id) == ("alan@example.org", "b2")


def test_returning_elsewhere_sends_the_copy_home(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    result = lib.checkin(ids["m1"], "EAST")
    assert result.route.kind == "transfer"
    assert result.route.transfer.to_branch == ids["main"]
    assert lib.copy(ids["m1"]).status == "in_transit"
    route = lib.receive(ids["m1"], "MAIN")
    assert route.kind == "shelf"
    assert lib.copy(ids["m1"]).branch == ids["main"]


def test_late_returns_block_the_card(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    clock.set("2026-03-27")
    result = lib.checkin(ids["m1"], "MAIN")
    assert result.days_late == 4
    assert result.blocked_until == date(2026, 3, 31)
    with pytest.raises(PolicyError, match="blocked until 2026-03-31"):
        lib.checkout(ids["d1"], ids["ada"])
    clock.set("2026-03-31")
    lib.checkout(ids["d1"], ids["ada"])


def test_blocks_are_capped_and_never_shortened(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    clock.set("2026-06-01")
    first = lib.checkin(ids["m1"], "MAIN")
    assert first.blocked_until == date(2026, 7, 1)
    clock.set("2026-06-02")
    lib.unblock(ids["ada"])
    assert lib.member(ids["ada"]).blocked_until is None
    with pytest.raises(StateError, match="isn't blocked"):
        lib.unblock(ids["ada"])


def test_loan_limit(lib) -> None:
    ids = seed(lib)
    lib.set_policy("max_loans", 2)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    with pytest.raises(PolicyError, match="already has 2 loans"):
        lib.checkout(ids["a1"], ids["ada"])


def test_copies_that_cannot_be_lent(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    with pytest.raises(StateError, match="already on loan"):
        lib.checkout(ids["m1"], ids["grace"])
    lib.mark_lost(ids["d1"])
    with pytest.raises(StateError, match="marked lost"):
        lib.checkout(ids["d1"], ids["grace"])


def test_renewals(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    clock.advance(5)
    first = lib.renew(ids["m1"])
    assert first.due_on == date(2026, 4, 13)
    assert lib.loans.renewals_left(first) == 1
    second = lib.renew(ids["m1"])
    assert second.due_on == date(2026, 5, 4)
    with pytest.raises(PolicyError, match="no renewals left"):
        lib.renew(ids["m1"])
    with pytest.raises(StateError, match="not on loan"):
        lib.renew(ids["d1"])


def test_no_renewal_while_others_wait(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["d1"], ids["ada"])
    lib.place_hold(ids["dune"], ids["grace"], "EAST")
    lib.place_hold(ids["dune"], ids["alan"], "MAIN")
    with pytest.raises(PolicyError, match="2 members are waiting"):
        lib.renew(ids["d1"])


def test_a_member_who_leaves(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    with pytest.raises(StateError, match="still has 2 loans"):
        lib.member_leaves(ids["ada"])
    lib.place_hold(ids["atlas"], ids["grace"], "MAIN")
    left = lib.member_leaves(ids["grace"])
    assert left.status == "left"
    assert lib.holds_of(ids["grace"]) == []
    with pytest.raises(StateError, match="has left the library"):
        lib.checkout(ids["a1"], ids["grace"])


def test_policy_values(lib) -> None:
    assert lib.set_policy("loan_days", "14").loan_days == 14
    with pytest.raises(InvalidValue, match="No policy setting 'fines'"):
        lib.set_policy("fines", 1)
    with pytest.raises(InvalidValue, match="can't be less than 1"):
        lib.set_policy("loan_days", 0)
