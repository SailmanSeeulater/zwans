"""`mailroom usage`, the account report's usage, and the CLI's other refusals."""

import json

from conftest import seed
from mailroom.reports import account_report, render_account_report


def setup(cli) -> None:
    cli("account", "add", "Acme Coffee")
    cli("list", "add", "News")
    cli("sub", "add", "l1", "ada@example.com")
    cli("sub", "add", "l1", "bob@example.com")
    cli("campaign", "add", "l1", "--subject", "Hi", "--body", "x")
    cli("campaign", "send", "c1")


def test_usage_as_text(cli) -> None:
    setup(cli)
    code, out, _ = cli("usage")
    assert code == 0
    lines = [" ".join(line.split()) for line in out.strip().splitlines()]
    assert lines == [
        "period 2026-03",
        "subscribers 2 of 250",
        "messages 2 of 1,000",
        "api per minute 30",
    ]
    cli("account", "plan", "pro")
    assert "subscribers 2 of unlimited" in " ".join(cli("usage")[1].split())


def test_usage_as_json(cli) -> None:
    setup(cli)
    usage = json.loads(cli("--json", "usage")[1])
    assert usage == {
        "account": "a1",
        "plan": "free",
        "period": "2026-03",
        "subscribers": {"used": 2, "allowed": 250},
        "messages": {"used": 2, "allowed": 1000},
        "api_per_minute": {"allowed": 30},
    }
    cli("account", "add", "Bistro")
    other = json.loads(cli("--account", "a2", "--json", "usage")[1])
    assert (other["account"], other["messages"]["used"]) == ("a2", 0)


def test_an_import_refused_from_the_cli_imports_nothing(cli, tmp_path) -> None:
    setup(cli)
    cli("account", "limit", "subscribers", "3")
    people = tmp_path / "people.csv"
    people.write_text("email\ncy@example.com\ndee@example.com\n")
    code, _, err = cli("import", "l1", str(people))
    assert code == 1
    assert "subscribers quota exceeded: 2 of 3 used, 2 more requested" in err
    assert len(json.loads(cli("--json", "subs", "l1")[1])) == 2


def test_the_account_report_includes_usage(room, cli) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    report = account_report(room, ids["account"])
    assert report["usage"] == room.usage(ids["account"])
    assert report["messages_by_month"]["2026-03"]["campaign"] == 3
    render_account_report(report)
    setup(cli)
    cli_report = json.loads(cli("--json", "report", "account")[1])
    assert cli_report["usage"]["messages"] == {"used": 2, "allowed": 1000}
