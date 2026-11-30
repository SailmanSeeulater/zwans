"""quota.warning notices: posted once when a count crosses 80% of its limit."""

import pytest
from conftest import fill, limit, seed, warnings
from mailroom import forms
from mailroom.errors import QuotaExceeded
from mailroom.io.csv_import import import_text


def test_crossing_80_percent_of_messages_warns(room) -> None:
    ids = seed(room)
    limit(room, messages=10)
    fill(room, ids["news"], 5)  # the draft now goes to 8
    room.send(ids["draft"])
    assert warnings(room) == [{"limit": "messages", "used": 8, "allowed": 10, "period": "2026-03"}]


def test_staying_below_does_not_warn(room) -> None:
    ids = seed(room)
    limit(room, messages=10)
    fill(room, ids["news"], 4)  # 7 recipients
    room.send(ids["draft"])
    assert warnings(room) == []


def test_the_warning_carries_the_count_after_the_operation(room) -> None:
    ids = seed(room)
    limit(room, messages=10)
    room.send_test(ids["draft"], ["a@x.example", "b@x.example", "c@x.example", "d@x.example"])
    room.send_test(
        ids["draft"], ["e@x.example", "f@x.example", "g@x.example", "h@x.example", "i@x.example"]
    )
    assert warnings(room, name="messages") == [
        {"limit": "messages", "used": 9, "allowed": 10, "period": "2026-03"}
    ]


def test_messages_warn_at_most_once_a_month(room, clock) -> None:
    ids = seed(room)
    limit(room, messages=10)
    room.send_test(ids["draft"], [f"t{n}@x.example" for n in range(8)])
    room.send_test(ids["draft"], ["u@x.example"])
    room.send_test(ids["draft"], ["v@x.example"])
    assert len(warnings(room)) == 1
    clock.set("2026-04-02T09:00:00Z")
    room.send_test(ids["draft"], [f"t{n}@x.example" for n in range(9)])
    assert [w["period"] for w in warnings(room)] == ["2026-03", "2026-04"]


@pytest.mark.parametrize(
    ("allowed", "before", "adding", "warns"),
    [
        (5, 3, 1, True),  # 4 of 5 is exactly 80%
        (5, 2, 1, False),
        (5, 4, 1, False),  # already at 80%
        (7, 5, 1, True),  # 6 of 7 is 86%
        (10, 0, 10, True),
        (3, 2, 1, True),  # 67% to 100%
    ],
)
def test_the_threshold(room, allowed, before, adding, warns) -> None:
    ids = seed(room)
    limit(room, messages=allowed)
    if before:
        room.send_test(ids["draft"], [f"b{n}@x.example" for n in range(before)])
    already = len(warnings(room))
    room.send_test(ids["draft"], [f"a{n}@x.example" for n in range(adding)])
    assert len(warnings(room)) - already == (1 if warns else 0)


def test_subscribers_warn_with_no_period(room) -> None:
    ids = seed(room)
    limit(room, subscribers=6)  # 4 of 6 is below 80%
    room.subscribe(ids["news"], "dee@example.com")
    assert warnings(room) == [{"limit": "subscribers", "used": 5, "allowed": 6, "period": None}]


def test_subscribers_warn_again_after_falling_below_and_climbing_back(room) -> None:
    ids = seed(room)
    limit(room, subscribers=10)
    fill(room, ids["news"], 4)  # 4 -> 8: warns
    room.subscribe(ids["news"], "dee@example.com")  # 9: no new warning
    assert len(warnings(room, name="subscribers")) == 1
    room.unsubscribe(ids["bob"])
    room.unsubscribe(ids["cy"])  # 7
    forms.submit(room, ids["news"], {"email": "eve@example.com"})  # 8: warns again
    assert [w["used"] for w in warnings(room, name="subscribers")] == [8, 8]


def test_an_import_warns_once_with_the_count_after_it(room) -> None:
    ids = seed(room)
    limit(room, subscribers=10)
    text = "email\n" + "".join(f"i{n}@example.com\n" for n in range(5))
    import_text(room, ids["news"], text)
    assert warnings(room) == [{"limit": "subscribers", "used": 9, "allowed": 10, "period": None}]


def test_subscribe_many_warns_once(room) -> None:
    ids = seed(room)
    limit(room, subscribers=6)
    room.subscribe_many(ids["news"], [{"email": "x@example.com"}, {"email": "y@example.com"}])
    assert warnings(room) == [{"limit": "subscribers", "used": 6, "allowed": 6, "period": None}]


def test_changing_a_limit_does_not_warn(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    limit(room, messages=3, subscribers=4)
    room.change_plan("a1", "starter")
    assert warnings(room) == []


def test_an_operation_that_starts_above_80_percent_does_not_warn(room) -> None:
    ids = seed(room)
    room.send_test(ids["draft"], [f"t{n}@x.example" for n in range(9)])
    limit(room, messages=10)
    room.send_test(ids["draft"], ["last@x.example"])
    assert warnings(room) == []


def test_a_refused_operation_does_not_warn(room) -> None:
    ids = seed(room)
    limit(room, messages=2)
    with pytest.raises(QuotaExceeded):
        room.send(ids["draft"])
    assert warnings(room) == []


def test_no_limit_and_a_limit_of_zero_never_warn(room) -> None:
    ids = seed(room)
    room.change_plan("a1", "pro")
    fill(room, ids["news"], 10)
    limit(room, messages=0)
    with pytest.raises(QuotaExceeded):
        room.send_test(ids["draft"], ["me@acme.example"])
    assert warnings(room) == []


def test_confirming_does_not_warn(room) -> None:
    ids = seed(room)
    limit(room, subscribers=6)
    room.unsubscribe(ids["cy"])  # 3 of 6
    room.subscribe(ids["club"], "dee@example.com")  # 4 of 6, pending
    room.confirm("s5")
    assert warnings(room) == []


def test_warnings_are_published_like_other_notices(room) -> None:
    ids = seed(room)
    limit(room, messages=3)
    seen = []
    room.bus.subscribe("notice.posted", lambda event: seen.append(event.payload["kind"]))
    room.send(ids["draft"])
    assert "quota.warning" in seen
