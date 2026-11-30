import pytest
from conftest import seed
from mailroom.errors import Duplicate, Invalid


def test_subscribing_to_a_plain_list_makes_an_active_subscriber(room) -> None:
    ids = seed(room)
    ada = room.subscriber(ids["ada"])
    assert ada.status == "active"
    assert ada.tags == ["vip"]
    assert ada.fields == {"city": "Berlin"}
    assert ada.confirmed_at == ada.created_at


def test_an_address_can_only_be_on_a_list_once(room) -> None:
    ids = seed(room)
    with pytest.raises(Duplicate):
        room.subscribe(ids["news"], "ADA@example.com")
    room.unsubscribe(ids["bob"])
    with pytest.raises(Duplicate):
        room.subscribe(ids["news"], "bob@example.com")
    with pytest.raises(Invalid):
        room.subscribe(ids["news"], "nobody")


def test_double_opt_in_keeps_people_pending_until_they_confirm(room) -> None:
    ids = seed(room)
    pending = room.subscriber(ids["ada_club"])
    assert pending.status == "pending"
    confirmations = [m for m in room.outbox() if m.kind == "confirmation"]
    assert [m.to for m in confirmations] == ["ada@example.com"]
    assert "/c/" in confirmations[0].body
    room.confirm(pending.id)
    assert room.subscriber(pending.id).status == "active"
    room.confirm(pending.id)  # again: nothing happens
    assert len([m for m in room.outbox() if m.kind == "confirmation"]) == 1


def test_confirming_through_the_link(room) -> None:
    ids = seed(room)
    body = [m for m in room.outbox() if m.kind == "confirmation"][0].body
    token = body.split("/c/")[1].split()[0]
    assert room.confirm_link(token).id == ids["ada_club"]
    assert room.subscriber(ids["ada_club"]).status == "active"


def test_unsubscribing_and_coming_back(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    bob = room.subscriber(ids["bob"])
    assert bob.status == "unsubscribed"
    assert bob.unsubscribed_at is not None
    room.resubscribe(ids["bob"])
    assert room.subscriber(ids["bob"]).status == "active"
    with pytest.raises(Invalid):
        room.resubscribe(ids["bob"])


def test_subscribe_many_is_all_or_nothing(room) -> None:
    ids = seed(room)
    added = room.subscribe_many(
        ids["news"], [{"email": "dee@example.com"}, {"email": "eve@example.com", "name": "Eve"}]
    )
    assert [s.email for s in added] == ["dee@example.com", "eve@example.com"]
    with pytest.raises(Duplicate):
        room.subscribe_many(
            ids["news"], [{"email": "fay@example.com"}, {"email": "ada@example.com"}]
        )
    emails = [s.email for s in room.subscribers_of(ids["news"])]
    assert "fay@example.com" not in emails
    assert room.undo() == "add subscribers"
    assert len(room.subscribers_of(ids["news"])) == 3


def test_deleting_forgets_a_subscriber(room) -> None:
    ids = seed(room)
    room.delete_subscriber(ids["cy"])
    assert [s.id for s in room.subscribers_of(ids["news"])] == [ids["ada"], ids["bob"]]
    assert room.find_subscribers(ids["account"], "cy@example.com") == []


def test_tags_and_fields(room) -> None:
    ids = seed(room)
    room.tag(ids["bob"], "Beans", "vip")
    assert room.subscriber(ids["bob"]).tags == ["beans", "vip"]
    room.untag(ids["bob"], "vip")
    assert room.subscriber(ids["bob"]).tags == ["beans"]
    room.update_subscriber(ids["ada"], fields={"city": "", "size": "L"})
    assert room.subscriber(ids["ada"]).fields == {"size": "L"}


def test_the_address_index_finds_people_across_lists(room) -> None:
    ids = seed(room)
    found = room.find_subscribers(ids["account"], "Ada@Example.com")
    assert [s.id for s in found] == [ids["ada"], ids["ada_club"]]


def test_copying_subscribers_to_another_list(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["cy"])
    copied = room.copy_subscribers(ids["news"], ids["club"])
    # ada is already on club (pending), cy has unsubscribed: only bob is copied
    assert [s.email for s in copied] == ["bob@example.com"]
    assert copied[0].status == "active"
    assert copied[0].source == "copy"
    vip_copy = room.copy_subscribers(ids["news"], ids["club"], segment_id=ids["vips"])
    assert vip_copy == []


def test_copies_stay_within_an_account(room) -> None:
    ids = seed(room)
    other = room.add_account("Bistro")
    menu = room.add_list(other.id, "Menu")
    with pytest.raises(Invalid):
        room.copy_subscribers(ids["news"], menu.id)
