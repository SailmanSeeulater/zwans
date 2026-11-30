"""The subscriber limit, on every path that can add someone."""

import pytest
from conftest import client, fill, limit, seed
from mailroom import forms
from mailroom.api import Api
from mailroom.errors import QuotaExceeded
from mailroom.io.csv_import import import_text


def count(room, account_id="a1") -> int:
    return room.usage(account_id)["subscribers"]["used"]


def test_the_count_is_pending_and_active_subscribers_on_all_lists(room) -> None:
    ids = seed(room)
    # ada, bob, cy on news; ada again (pending) on club: the same address counts twice
    assert count(room) == 4
    room.unsubscribe(ids["bob"])
    room.send(ids["draft"])
    room.bounce("cy@example.com")
    assert room.subscriber(ids["cy"]).status == "bounced"
    assert count(room) == 2
    room.delete_subscriber(ids["ada"])
    assert count(room) == 1


def test_other_accounts_do_not_count(room) -> None:
    seed(room)
    bistro = room.add_account("Bistro")
    menu = room.add_list(bistro.id, "Menu")
    fill(room, menu.id, 3)
    assert count(room, "a1") == 4
    assert count(room, bistro.id) == 3


def test_reaching_the_limit_is_fine_going_past_is_refused(room) -> None:
    ids = seed(room)
    limit(room, subscribers=5)
    room.subscribe(ids["news"], "dee@example.com")
    with pytest.raises(QuotaExceeded) as refused:
        room.subscribe(ids["news"], "eve@example.com")
    assert (refused.value.limit, refused.value.used, refused.value.allowed) == ("subscribers", 5, 5)
    assert refused.value.requested == 1
    assert [s.email for s in room.subscribers_of(ids["news"])][-1] == "dee@example.com"


def test_a_refused_subscribe_changes_nothing(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    history = len(room.history())
    outbox = len(room.outbox())
    notices = len(room.notices_of("a1"))
    with pytest.raises(QuotaExceeded):
        room.subscribe(ids["club"], "dee@example.com")
    assert len(room.subscribers_of(ids["club"])) == 1
    assert len(room.outbox()) == outbox  # no confirmation email either
    assert len(room.notices_of("a1")) == notices
    assert len(room.history()) == history


def test_the_limit_counts_across_lists(room) -> None:
    ids = seed(room)
    limit(room, subscribers=5)
    room.subscribe(ids["club"], "dee@example.com")
    with pytest.raises(QuotaExceeded):
        room.subscribe(ids["news"], "dee@example.com")


def test_subscribe_many_is_refused_whole(room) -> None:
    ids = seed(room)
    limit(room, subscribers=6)
    entries = [{"email": f"n{n}@example.com"} for n in range(3)]
    with pytest.raises(QuotaExceeded) as refused:
        room.subscribe_many(ids["news"], entries)
    assert (refused.value.used, refused.value.allowed, refused.value.requested) == (4, 6, 3)
    assert len(room.subscribers_of(ids["news"])) == 3
    room.subscribe_many(ids["news"], entries[:2])
    assert count(room) == 6


def test_confirming_is_never_refused(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    room.confirm(ids["ada_club"])
    assert room.subscriber(ids["ada_club"]).status == "active"
    assert count(room) == 4


def test_resubscribing_counts(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    limit(room, subscribers=3)
    with pytest.raises(QuotaExceeded) as refused:
        room.resubscribe(ids["bob"])
    assert (refused.value.used, refused.value.requested) == (3, 1)
    assert room.subscriber(ids["bob"]).status == "unsubscribed"
    room.unsubscribe(ids["cy"])
    room.resubscribe(ids["bob"])
    assert room.subscriber(ids["bob"]).status == "active"


def test_freed_places_can_be_used_again(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    room.unsubscribe(ids["cy"])
    room.subscribe(ids["news"], "dee@example.com")
    with pytest.raises(QuotaExceeded):
        room.subscribe(ids["news"], "eve@example.com")


def test_lowering_a_limit_removes_nobody(room) -> None:
    ids = seed(room)
    room.set_limit("a1", "subscribers", 2)
    assert count(room) == 4
    with pytest.raises(QuotaExceeded) as refused:
        room.subscribe(ids["news"], "dee@example.com")
    assert (refused.value.used, refused.value.allowed) == (4, 2)
    room.unsubscribe(ids["bob"])
    room.unsubscribe(ids["cy"])
    with pytest.raises(QuotaExceeded):
        room.subscribe(ids["news"], "dee@example.com")
    room.unsubscribe(ids["ada"])
    room.subscribe(ids["news"], "dee@example.com")
    assert count(room) == 2


def test_undo_at_the_limit_is_never_refused(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    room.unsubscribe(ids["bob"])
    room.subscribe(ids["news"], "dee@example.com")
    assert room.undo() == "add subscriber"
    assert room.undo() == "unsubscribe"
    assert room.subscriber(ids["bob"]).status == "active"
    assert count(room) == 4


def test_a_plan_change_applies_at_once(room) -> None:
    ids = seed(room)
    room.add_account("Bistro")
    room.set_limit("a1", "subscribers", 4)
    with pytest.raises(QuotaExceeded):
        room.subscribe(ids["news"], "dee@example.com")
    room.set_limit("a1", "subscribers", None)
    room.change_plan("a1", "pro")
    fill(room, ids["news"], 5)
    assert count(room) == 9


# -- the signup form ------------------------------------------------------------------


def test_the_form_refuses_a_new_address_without_raising(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    result = forms.submit(room, ids["news"], {"email": "dee@example.com"})
    assert (result.ok, result.code) == (False, "quota_exceeded")
    assert result.message == "This list can't take new subscribers right now."
    assert result.subscriber_id is None
    assert len(room.subscribers_of(ids["news"])) == 3


def test_the_form_refuses_someone_coming_back(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    limit(room, subscribers=3)
    result = forms.submit(room, ids["news"], {"email": "bob@example.com"})
    assert result.code == "quota_exceeded"
    assert room.subscriber(ids["bob"]).status == "unsubscribed"


def test_the_form_still_answers_already_at_the_limit(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    result = forms.submit(room, ids["news"], {"email": "bob@example.com"})
    assert (result.ok, result.code) == (True, "already")


def test_the_form_on_a_double_opt_in_list_queues_no_confirmation_when_refused(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    before = len(room.outbox())
    assert forms.submit(room, ids["club"], {"email": "dee@example.com"}).code == "quota_exceeded"
    assert len(room.outbox()) == before


def test_the_form_counts_when_there_is_room(room) -> None:
    ids = seed(room)
    limit(room, subscribers=5)
    assert forms.submit(room, ids["club"], {"email": "dee@example.com"}).code == "confirm"
    assert count(room) == 5


# -- import -----------------------------------------------------------------------------


def test_an_import_that_would_not_fit_imports_nothing(room) -> None:
    ids = seed(room)
    limit(room, subscribers=5)
    text = "email,name\nbob@example.com,Robert\ndee@example.com,Dee\neve@example.com,Eve\n"
    with pytest.raises(QuotaExceeded) as refused:
        import_text(room, ids["news"], text)
    assert (refused.value.used, refused.value.allowed, refused.value.requested) == (4, 5, 2)
    assert room.subscriber(ids["bob"]).name == "Bob"
    assert len(room.subscribers_of(ids["news"])) == 3
    assert room.notices_of("a1", "import.finished") == []


def test_an_import_requests_each_new_address_once(room) -> None:
    ids = seed(room)
    limit(room, subscribers=6)
    text = (
        "email,name\ndee@example.com,Dee\nDEE@example.com,Dee again\n"
        "not-an-address,x\nada@example.com,Ada\neve@example.com,\n"
    )
    result = import_text(room, ids["news"], text)
    assert len(result.added) == 2
    assert count(room) == 6


def test_an_import_of_people_already_there_is_never_refused(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["cy"])
    limit(room, subscribers=3)
    result = import_text(room, ids["news"], "email,name\nada@example.com,A\ncy@example.com,C\n")
    assert result.updated == [ids["ada"], ids["cy"]]
    assert room.subscriber(ids["cy"]).status == "unsubscribed"


# -- copying ----------------------------------------------------------------------------


def test_copying_is_refused_whole(room) -> None:
    ids = seed(room)
    limit(room, subscribers=5)
    with pytest.raises(QuotaExceeded) as refused:
        room.copy_subscribers(ids["news"], ids["club"])
    # ada is already on club: the copy would add bob and cy
    assert (refused.value.used, refused.value.requested) == (4, 2)
    assert len(room.subscribers_of(ids["club"])) == 1
    room.set_limit("a1", "subscribers", 6)
    assert len(room.copy_subscribers(ids["news"], ids["club"])) == 2


def test_copying_nobody_is_never_refused(room) -> None:
    ids = seed(room)
    limit(room, subscribers=4)
    assert room.copy_subscribers(ids["news"], ids["club"], segment_id=ids["vips"]) == []


# -- the CLI and the API ----------------------------------------------------------------


def test_the_cli_refuses_with_an_error(cli) -> None:
    cli("account", "add", "Acme Coffee")
    cli("list", "add", "News")
    cli("account", "limit", "subscribers", "1")
    cli("sub", "add", "l1", "ada@example.com")
    code, out, err = cli("sub", "add", "l1", "bob@example.com")
    assert code == 1
    assert "subscribers quota exceeded: 1 of 1 used, 1 more requested" in err
    assert "bob" not in cli("subs", "l1")[1]
    code, _, err = cli("form", "l1", "bob@example.com")
    assert code != 0
    assert "can't take new subscribers" in err


def test_the_api_answers_403(room) -> None:
    seed(room)
    limit(room, subscribers=4)
    call = client(room)
    response = call("POST", "/lists/l1/subscribers", {"email": "dee@example.com"})
    assert response["status"] == 403
    body = response["body"]
    assert body["error"] == "quota_exceeded"
    assert (body["limit"], body["used"], body["allowed"], body["requested"]) == (
        "subscribers",
        4,
        4,
        1,
    )
    assert "quota exceeded" in body["message"]
    many = call("POST", "/lists/l1/subscribers", {"subscribers": [{"email": "x@example.com"}]})
    assert many["status"] == 403
    unsub = call("DELETE", "/subscribers/s2")
    assert unsub["status"] == 200
    assert call("POST", "/subscribers/s2/resubscribe")["status"] == 200
    assert call("POST", "/subscribers/s3/resubscribe")["status"] == 400


def test_the_api_form_route_answers_403_with_the_form_result(room) -> None:
    seed(room)
    limit(room, subscribers=4)
    response = Api(room).handle(
        {"method": "POST", "path": "/forms/l1", "body": {"email": "dee@example.com"}}
    )
    assert response["status"] == 403
    assert response["body"]["code"] == "quota_exceeded"
    assert response["body"]["ok"] is False
