from conftest import seed
from mailroom import forms


def test_the_form_adds_an_active_subscriber_to_a_plain_list(room) -> None:
    ids = seed(room)
    result = forms.submit(
        room, ids["news"], {"email": "dee@example.com", "name": "Dee", "field_city": "Oslo"}
    )
    assert (result.ok, result.code) == (True, "subscribed")
    dee = room.subscriber(result.subscriber_id)
    assert (dee.status, dee.source, dee.fields) == ("active", "form", {"city": "Oslo"})


def test_the_form_asks_for_confirmation_on_a_double_opt_in_list(room) -> None:
    ids = seed(room)
    result = forms.submit(room, ids["club"], {"email": "dee@example.com"})
    assert result.code == "confirm"
    assert room.subscriber(result.subscriber_id).status == "pending"
    assert [m.to for m in room.outbox() if m.kind == "confirmation"][-1] == "dee@example.com"


def test_the_form_never_raises_for_what_a_visitor_typed(room) -> None:
    ids = seed(room)
    assert forms.submit(room, ids["news"], {"email": "nope"}).code == "invalid"
    assert forms.submit(room, ids["news"], {}).ok is False
    again = forms.submit(room, ids["news"], {"email": "ADA@example.com"})
    assert (again.ok, again.code, again.subscriber_id) == (True, "already", ids["ada"])
    assert len(room.subscribers_of(ids["news"])) == 3


def test_the_honeypot_pretends_to_work(room) -> None:
    ids = seed(room)
    result = forms.submit(room, ids["news"], {"email": "bot@example.com", "website": "spam"})
    assert result.code == "subscribed"
    assert result.subscriber_id is None
    assert len(room.subscribers_of(ids["news"])) == 3


def test_someone_who_left_comes_back_through_the_form(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    result = forms.submit(room, ids["news"], {"email": "bob@example.com"})
    assert (result.code, result.subscriber_id) == ("subscribed", ids["bob"])
    assert room.subscriber(ids["bob"]).status == "active"


def test_a_form_signup_is_one_undo_step(room) -> None:
    ids = seed(room)
    forms.submit(room, ids["news"], {"email": "dee@example.com"})
    assert room.undo() == "signup form"
    assert len(room.subscribers_of(ids["news"])) == 3
