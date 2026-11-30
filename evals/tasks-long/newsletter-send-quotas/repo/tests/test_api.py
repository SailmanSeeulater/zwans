from conftest import client, seed
from mailroom.api import Api


def test_requests_need_a_valid_key(room) -> None:
    seed(room)
    call = client(room)
    assert call("GET", "/lists", token="mr_wrong")["status"] == 401
    response = Api(room).handle({"method": "GET", "path": "/lists"})
    assert response["status"] == 401
    assert response["body"]["error"] == "unauthorized"
    assert call("GET", "/lists")["status"] == 200


def test_revoked_keys_stop_working(room) -> None:
    seed(room)
    key = room.add_key("a1")
    api = Api(room)
    request = {
        "method": "GET",
        "path": "/account",
        "headers": {"Authorization": f"Bearer {key.token}"},
    }
    assert api.handle(request)["status"] == 200
    room.revoke_key(key.id)
    assert api.handle(request)["status"] == 401


def test_the_account_and_its_lists(room) -> None:
    seed(room)
    call = client(room)
    account = call("GET", "/account")["body"]
    assert (account["id"], account["plan"]) == ("a1", "free")
    assert account["limits"] == {"subscribers": 250, "messages": 1000, "api_per_minute": 30}
    lists = call("GET", "/lists")["body"]
    assert [(lst["id"], lst["subscribers"]) for lst in lists] == [
        ("l1", {"active": 3}),
        ("l2", {"pending": 1}),
    ]


def test_adding_subscribers(room) -> None:
    seed(room)
    call = client(room)
    one = call("POST", "/lists/l1/subscribers", {"email": "dee@example.com", "tags": ["new"]})
    assert one["status"] == 201
    assert one["body"]["status"] == "active"
    many = call(
        "POST",
        "/lists/l1/subscribers",
        {"subscribers": [{"email": "eve@example.com"}, {"email": "fay@example.com"}]},
    )
    assert [s["email"] for s in many["body"]] == ["eve@example.com", "fay@example.com"]
    dup = call("POST", "/lists/l1/subscribers", {"email": "ADA@example.com"})
    assert (dup["status"], dup["body"]["error"]) == (409, "duplicate")
    bad = call("POST", "/lists/l1/subscribers", {"email": "nope"})
    assert bad["status"] == 400


def test_other_accounts_records_are_not_found(room) -> None:
    seed(room)
    bistro = room.add_account("Bistro")
    menu = room.add_list(bistro.id, "Menu")
    call = client(room)
    assert call("GET", f"/lists/{menu.id}")["status"] == 404
    assert (
        call("POST", f"/lists/{menu.id}/subscribers", {"email": "x@example.com"})["status"] == 404
    )
    assert room.subscribers_of(menu.id) == []


def test_subscriber_routes(room) -> None:
    ids = seed(room)
    call = client(room)
    assert call("GET", f"/subscribers/{ids['bob']}")["body"]["email"] == "bob@example.com"
    assert (
        call("PATCH", f"/subscribers/{ids['bob']}", {"name": "Robert"})["body"]["name"] == "Robert"
    )
    assert call("DELETE", f"/subscribers/{ids['bob']}")["body"]["status"] == "unsubscribed"
    assert call("POST", f"/subscribers/{ids['bob']}/resubscribe")["body"]["status"] == "active"
    assert call("POST", f"/subscribers/{ids['ada_club']}/confirm")["body"]["status"] == "active"


def test_campaign_routes(room) -> None:
    ids = seed(room)
    call = client(room)
    created = call("POST", "/campaigns", {"list": "l1", "subject": "Hi {{ name }}", "body": "..."})
    assert created["status"] == 201
    campaign_id = created["body"]["id"]
    tests = call("POST", f"/campaigns/{campaign_id}/test", {"to": "me@acme.example"})
    assert [m["kind"] for m in tests["body"]] == ["test"]
    sent = call("POST", f"/campaigns/{campaign_id}/send")
    assert (sent["body"]["status"], sent["body"]["recipients"]) == ("sent", 3)
    again = call("POST", f"/campaigns/{campaign_id}/send")
    assert again["status"] == 400
    report = call("GET", f"/campaigns/{campaign_id}/report")["body"]
    assert (report["recipients"], report["queued"]) == (3, 3)
    scheduled = call("POST", f"/campaigns/{ids['draft']}/schedule", {"at": "2026-04-01T08:00"})
    assert scheduled["body"]["scheduled_at"] == "2026-04-01T08:00:00Z"


def test_unknown_paths_and_methods(room) -> None:
    seed(room)
    call = client(room)
    assert call("GET", "/nothing")["status"] == 404
    assert call("PUT", "/lists")["status"] == 405


def test_the_form_route_is_public(room) -> None:
    seed(room)
    api = Api(room)
    response = api.handle(
        {"method": "POST", "path": "/forms/l1", "body": {"email": "dee@example.com"}}
    )
    assert response["status"] == 200
    assert response["body"]["code"] == "subscribed"
    bad = api.handle({"method": "POST", "path": "/forms/l1", "body": {"email": "x"}})
    assert (bad["status"], bad["body"]["code"]) == (400, "invalid")
    assert (
        api.handle({"method": "POST", "path": "/forms/l9", "body": {"email": "a@b.example"}})[
            "status"
        ]
        == 404
    )


def test_changes_are_saved(path, clock) -> None:
    from mailroom import Mailroom

    room = Mailroom.open(path, clock=clock)
    seed(room)
    room.save()
    call = client(room)
    room.save()
    call("POST", "/lists/l1/subscribers", {"email": "dee@example.com"})
    reopened = Mailroom.open(path, clock=clock)
    assert [s.email for s in reopened.subscribers_of("l1")][-1] == "dee@example.com"
