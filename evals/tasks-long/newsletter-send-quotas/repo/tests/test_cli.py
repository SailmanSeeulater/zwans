import json


def setup(cli) -> None:
    assert cli("account", "add", "Acme Coffee", "--email", "owner@acme.example")[0] == 0
    cli("list", "add", "News")
    cli("list", "add", "Club", "--double-opt-in")
    cli("sub", "add", "l1", "ada@example.com", "--name", "Ada", "--tag", "vip")
    cli("sub", "add", "l1", "bob@example.com")


def test_accounts_lists_and_subscribers(cli) -> None:
    code, out, _ = cli("account", "add", "Acme Coffee")
    assert (code, out.strip()) == (0, "Added account a1 Acme Coffee (free)")
    assert cli("list", "add", "News")[1].strip() == "Added list l1 News"
    assert (
        cli("sub", "add", "l1", "ada@example.com")[1].strip() == "Added s1 ada@example.com (active)"
    )
    code, out, _ = cli("--json", "sub", "show", "s1")
    assert json.loads(out)["source"] == "cli"
    assert "1 active, 0 pending" in cli("lists")[1]


def test_errors_go_to_stderr_with_exit_code_1(cli) -> None:
    setup(cli)
    code, out, err = cli("sub", "show", "s9")
    assert (code, out) == (1, "")
    assert err.strip() == "error: No subscriber 's9'."
    code, _, err = cli("sub", "add", "l1", "ada@example.com")
    assert code == 1
    assert "already on News" in err


def test_account_show_lists_the_limits(cli) -> None:
    setup(cli)
    out = cli("account", "show")[1]
    assert "subscribers     250" in out
    assert "messages/month  1,000" in out
    assert json.loads(cli("--json", "account", "show")[1])["limits"]["api_per_minute"] == 30
    cli("account", "plan", "pro")
    assert "subscribers     unlimited" in cli("account", "show")[1]


def test_campaigns_from_the_command_line(cli) -> None:
    setup(cli)
    assert (
        cli("campaign", "add", "l1", "--subject", "Hi {{ name }}", "--body", "x")[1].strip()
        == "Added campaign c1"
    )
    assert cli("campaign", "test", "c1", "me@acme.example")[1].strip() == "Sent 1 test message"
    assert cli("campaign", "send", "c1")[1].strip() == "Sent c1 to 2 subscribers"
    cli("sub", "add", "l1", "cy@example.com")
    assert cli("campaign", "resend", "c1")[1].strip() == "Sent c1 to 1 new subscriber"
    outbox = json.loads(cli("--json", "outbox")[1])
    assert [m["kind"] for m in outbox] == ["test", "campaign", "campaign", "campaign"]


def test_the_runner_and_autoresponders(cli, monkeypatch) -> None:
    setup(cli)
    cli("template", "add", "welcome", "--subject", "Welcome {{ name }}")
    cli("responder", "add", "l1", "t1", "--delay", "5")
    cli("campaign", "add", "l1", "--subject", "Later", "--body", "x")
    cli("campaign", "schedule", "c1", "2026-03-10T10:00")
    cli("sub", "add", "l1", "cy@example.com")
    monkeypatch.setenv("MAILROOM_NOW", "2026-03-10T10:00:00Z")
    code, out, _ = cli("--json", "run")
    report = json.loads(out)
    assert report["campaigns_sent"] == ["c1"]
    assert len(report["autoresponders_sent"]) == 1
    assert cli("run")[1].strip() == "0 campaign(s) sent, 0 autoresponder message(s) sent"


def test_form_confirm_and_unsubscribe(cli) -> None:
    setup(cli)
    assert "check your inbox" in cli("form", "l2", "dee@example.com")[1]
    code, _, err = cli("form", "l2", "nope")
    assert code == 1
    assert "doesn't look like" in err
    assert "active" in cli("confirm", "s3")[1]
    assert "unsubscribed" in cli("unsub", "s2")[1]
    assert "active" in cli("resub", "s2")[1]


def test_import_export_undo_and_history(cli, tmp_path) -> None:
    setup(cli)
    people = tmp_path / "people.csv"
    people.write_text("email,name\ncy@example.com,Cy\nada@example.com,\n")
    assert cli("import", "l1", str(people))[1].strip() == "1 added, 1 updated, 0 skipped"
    exported = cli("export", "l1")[1].splitlines()
    assert exported[0] == "email,name,tags,status,joined"
    assert len(exported) == 4
    assert cli("undo")[1].strip() == "Undid import"
    assert cli("history")[1].splitlines()[0].endswith("add subscriber  (1 row)")


def test_backups_from_the_command_line(cli) -> None:
    setup(cli)
    out = cli("backup")[1]
    saved = out.strip().removeprefix("Saved ")
    cli("sub", "delete", "s1")
    assert cli("restore", saved)[0] == 0
    assert "ada@example.com" in cli("subs", "l1")[1]
    assert len(cli("backups")[1].splitlines()) == 1


def test_reports_from_the_command_line(cli) -> None:
    setup(cli)
    cli("campaign", "add", "l1", "--subject", "Hi", "--body", "x")
    cli("campaign", "send", "c1")
    report = json.loads(cli("--json", "report", "account")[1])
    assert report["subscribers"]["active"] == 2
    assert "recipients" in cli("report", "campaign", "c1")[1]
    assert "2026-03" in cli("report", "list", "l1")[1]


def test_choosing_the_account(cli) -> None:
    setup(cli)
    cli("account", "add", "Bistro")
    cli("--account", "a2", "list", "add", "Menu")
    lists = cli("--account", "a2", "lists")[1]
    assert "Menu" in lists and "News" not in lists
    code, _, err = cli("--account", "a7", "lists")
    assert code == 1
