"""Limits: the plan's numbers, overrides, and where they show."""

import json

import pytest
from conftest import client, seed
from mailroom import Mailroom
from mailroom.errors import Invalid, MailroomError, QuotaExceeded
from mailroom.reports import account_report


def test_quota_exceeded_is_a_mailroom_error() -> None:
    error = QuotaExceeded("messages", 98, 100, 5)
    assert isinstance(error, MailroomError)
    assert (error.limit, error.used, error.allowed, error.requested) == ("messages", 98, 100, 5)
    assert str(error) == "messages quota exceeded: 98 of 100 used, 5 more requested"


def test_an_override_replaces_one_limit(room) -> None:
    seed(room)
    room.set_limit("a1", "messages", 10)
    assert room.limits("a1") == {"subscribers": 250, "messages": 10, "api_per_minute": 30}
    room.set_limit("a1", "subscribers", 0)
    assert room.limits("a1")["subscribers"] == 0


def test_none_goes_back_to_the_plan(room) -> None:
    seed(room)
    room.set_limit("a1", "messages", 10)
    room.set_limit("a1", "messages", None)
    assert room.limits("a1")["messages"] == 1000


@pytest.mark.parametrize(
    ("name", "value"), [("emails", 5), ("messages", -1), ("subscribers", "ten")]
)
def test_bad_overrides_are_invalid(room, name, value) -> None:
    seed(room)
    with pytest.raises(Invalid):
        room.set_limit("a1", name, value)
    assert room.limits("a1") == {"subscribers": 250, "messages": 1000, "api_per_minute": 30}


def test_overrides_stay_when_the_plan_changes_and_belong_to_one_account(room) -> None:
    seed(room)
    room.add_account("Bistro")
    room.set_limit("a1", "messages", 10)
    room.change_plan("a1", "pro")
    assert room.limits("a1") == {"subscribers": None, "messages": 10, "api_per_minute": 600}
    assert room.limits("a2")["messages"] == 1000


def test_overrides_are_saved(path, clock) -> None:
    room = Mailroom.open(path, clock=clock)
    seed(room)
    room.set_limit("a1", "subscribers", 7)
    room.save()
    assert Mailroom.open(path, clock=clock).limits("a1")["subscribers"] == 7


def test_everything_that_shows_limits_shows_the_overrides(room) -> None:
    seed(room)
    room.set_limit("a1", "messages", 12)
    call = client(room)
    assert call("GET", "/account")["body"]["limits"]["messages"] == 12
    assert account_report(room, "a1")["limits"]["messages"] == 12


def test_the_cli_sets_and_resets_limits(cli) -> None:
    cli("account", "add", "Acme Coffee")
    assert cli("account", "limit", "messages", "40")[0] == 0
    assert "messages/month  40" in cli("account", "show")[1]
    assert json.loads(cli("--json", "account", "show")[1])["limits"]["messages"] == 40
    assert cli("account", "limit", "messages", "plan")[0] == 0
    assert "messages/month  1,000" in cli("account", "show")[1]


def test_the_cli_refuses_bad_limits(cli) -> None:
    cli("account", "add", "Acme Coffee")
    assert cli("account", "limit", "messages", "lots")[0] != 0
    assert cli("account", "limit", "emails", "4")[0] != 0
    assert cli("account", "limit", "messages", "-4")[0] != 0
    assert "messages/month  1,000" in cli("account", "show")[1]
