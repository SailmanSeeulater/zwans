"""The API's rate limit and its usage endpoint."""

import pytest
from conftest import Client, client, limit, seed
from mailroom.api import Api


def burst(call, count: int, method: str = "GET", path: str = "/account") -> list[int]:
    return [call(method, path)["status"] for _ in range(count)]


def test_a_key_gets_its_requests_per_minute_then_429(room) -> None:
    seed(room)
    call = client(room)
    assert burst(call, 30) == [200] * 30
    refused = call("GET", "/account")
    assert refused["status"] == 429
    assert refused["body"]["error"] == "rate_limited"
    assert isinstance(refused["body"]["message"], str)


@pytest.mark.parametrize(
    ("now", "wait"),
    [
        ("2026-03-10T09:00:42Z", 18),
        ("2026-03-10T09:00:00Z", 60),
        ("2026-03-10T09:00:59Z", 1),
    ],
)
def test_retry_after_is_the_seconds_to_the_next_minute(room, clock, now, wait) -> None:
    seed(room)
    limit(room, api_per_minute=1)
    call = client(room)
    clock.set(now)
    assert call("GET", "/account")["status"] == 200
    refused = call("GET", "/account")
    assert refused["status"] == 429
    assert refused["body"]["retry_after"] == wait
    assert refused["headers"]["Retry-After"] == str(wait)


def test_a_refused_request_does_nothing(room) -> None:
    ids = seed(room)
    limit(room, api_per_minute=2)
    call = client(room)
    burst(call, 2)
    response = call("POST", "/lists/l1/subscribers", {"email": "dee@example.com"})
    assert response["status"] == 429
    assert len(room.subscribers_of(ids["news"])) == 3


def test_windows_are_calendar_minutes(room, clock) -> None:
    seed(room)
    limit(room, api_per_minute=2)
    call = client(room)
    clock.set("2026-03-10T09:00:58Z")
    assert burst(call, 3) == [200, 200, 429]
    clock.set("2026-03-10T09:01:00Z")
    assert burst(call, 3) == [200, 200, 429]
    clock.set("2026-03-10T09:01:59Z")
    assert burst(call, 1) == [429]


def test_keys_are_counted_separately(room) -> None:
    seed(room)
    limit(room, api_per_minute=1)
    first = client(room)
    second = Client(first.api, room.add_key("a1", "other").token)
    assert burst(first, 2) == [200, 429]
    assert burst(second, 2) == [200, 429]


def test_requests_without_a_valid_key_neither_count_nor_are_limited(room) -> None:
    seed(room)
    limit(room, api_per_minute=1)
    call = client(room)
    assert [call("GET", "/account", token="mr_nope")["status"] for _ in range(3)] == [401] * 3
    assert call("GET", "/account")["status"] == 200


def test_the_form_route_is_never_limited(room) -> None:
    seed(room)
    limit(room, api_per_minute=1)
    call = client(room)
    for n in range(3):
        response = call.api.handle(
            {"method": "POST", "path": "/forms/l1", "body": {"email": f"f{n}@example.com"}}
        )
        assert response["status"] == 200
    assert call("GET", "/account")["status"] == 200


def test_errors_count_too(room) -> None:
    seed(room)
    bistro = room.add_account("Bistro")
    menu = room.add_list(bistro.id, "Menu")
    limit(room, api_per_minute=3)
    call = client(room)
    assert call("GET", f"/lists/{menu.id}")["status"] == 404
    assert call("POST", "/lists/l1/subscribers", {"email": "nope"})["status"] == 400
    assert call("GET", "/account")["status"] == 200
    assert call("GET", "/account")["status"] == 429


def test_quota_refusals_count_too(room) -> None:
    ids = seed(room)
    limit(room, api_per_minute=2, messages=1)
    call = client(room)
    assert call("POST", f"/campaigns/{ids['draft']}/send")["status"] == 403
    assert call("GET", "/account")["status"] == 200
    assert call("GET", "/account")["status"] == 429


def test_each_request_is_judged_by_the_limit_at_that_moment(room) -> None:
    seed(room)
    call = client(room)
    room.set_limit("a1", "api_per_minute", 2)
    assert burst(call, 3) == [200, 200, 429]
    room.set_limit("a1", "api_per_minute", 4)
    assert burst(call, 3) == [200, 200, 429]
    room.change_plan("a1", "pro")
    room.set_limit("a1", "api_per_minute", None)
    assert burst(call, 5) == [200] * 5


def test_a_limit_of_zero_refuses_everything(room) -> None:
    seed(room)
    limit(room, api_per_minute=0)
    call = client(room)
    assert burst(call, 2) == [429, 429]


def test_counts_live_in_the_api_object(room) -> None:
    seed(room)
    limit(room, api_per_minute=1)
    call = client(room)
    assert burst(call, 2) == [200, 429]
    fresh = Client(Api(room), call.token)
    assert burst(fresh, 1) == [200]


def test_get_usage(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    call = client(room)
    response = call("GET", "/usage")
    assert response["status"] == 200
    assert response["body"] == room.usage("a1")
    assert response["body"] == {
        "account": "a1",
        "plan": "free",
        "period": "2026-03",
        "subscribers": {"used": 4, "allowed": 250},
        "messages": {"used": 3, "allowed": 1000},
        "api_per_minute": {"allowed": 30},
    }


def test_get_usage_is_per_account(room) -> None:
    seed(room)
    bistro = room.add_account("Bistro", plan="pro")
    call = client(room, bistro.id)
    body = call("GET", "/usage")["body"]
    assert body["account"] == bistro.id
    assert body["subscribers"] == {"used": 0, "allowed": None}
    assert body["api_per_minute"] == {"allowed": 600}
