import pytest
from mailroom.errors import Invalid, NotFound
from mailroom.plans import PLANS


def test_a_new_account_is_on_the_free_plan(room) -> None:
    acme = room.add_account("Acme Coffee", owner_email="owner@acme.example")
    assert acme.id == "a1"
    assert acme.plan == "free"
    assert room.account("a1").owner_email == "owner@acme.example"


def test_accounts_need_a_name_and_a_known_plan(room) -> None:
    with pytest.raises(Invalid):
        room.add_account("  ")
    with pytest.raises(Invalid):
        room.add_account("Acme", plan="platinum")
    with pytest.raises(Invalid):
        room.add_account("Acme", owner_email="not an address")
    with pytest.raises(NotFound):
        room.account("a9")


def test_limits_are_the_plans(room) -> None:
    acme = room.add_account("Acme Coffee")
    assert room.limits(acme.id) == PLANS["free"]
    room.change_plan(acme.id, "pro")
    assert room.limits(acme.id) == {"subscribers": None, "messages": 200_000, "api_per_minute": 600}


def test_changing_plan_is_undoable(room) -> None:
    acme = room.add_account("Acme Coffee")
    room.change_plan(acme.id, "starter")
    assert room.undo() == "change plan"
    assert room.account(acme.id).plan == "free"


def test_api_keys_belong_to_an_account_and_can_be_revoked(room) -> None:
    acme = room.add_account("Acme Coffee")
    bistro = room.add_account("Bistro")
    first = room.add_key(acme.id, "website")
    second = room.add_key(bistro.id)
    assert first.token.startswith("mr_")
    assert first.token != second.token
    assert room.accounts.key_for_token(first.token).account_id == acme.id
    room.revoke_key(first.id)
    assert room.accounts.key_for_token(first.token) is None
    assert room.accounts.key_for_token(second.token).account_id == bistro.id


def test_lists_belong_to_one_account_and_have_unique_names(room) -> None:
    acme = room.add_account("Acme Coffee")
    bistro = room.add_account("Bistro")
    room.add_list(acme.id, "News")
    room.add_list(bistro.id, "News")
    with pytest.raises(Invalid):
        room.add_list(acme.id, "news")
    assert [lst.id for lst in room.lists_of(acme.id)] == ["l1"]
    assert [lst.id for lst in room.lists_of(bistro.id)] == ["l2"]
