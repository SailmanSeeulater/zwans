import json

from conftest import cli_seed


def test_setting_up_a_library(cli) -> None:
    code, out, _ = cli("branch", "add", "MAIN", "Main Library")
    assert (code, out.strip()) == (0, "Added branch MAIN: Main Library.")
    code, out, _ = cli("title", "add", "Middlemarch", "--author", "George Eliot")
    assert out.strip() == "Added t1: Middlemarch."
    code, out, _ = cli("copy", "add", "t1", "--branch", "MAIN")
    assert out.strip() == "Added copy MAIN-0001 of Middlemarch at Main Library."
    code, out, _ = cli("member", "add", "Ada Lovelace", "--card", "100001")
    assert out.strip() == "Added m1 Ada Lovelace (card 100001)."
    code, out, _ = cli("--json", "member", "show", "100001")
    assert json.loads(out)["name"] == "Ada Lovelace"


def test_errors_go_to_stderr(cli) -> None:
    cli_seed(cli)
    code, out, err = cli("member", "show", "m9")
    assert (code, out) == (1, "")
    assert err.strip() == "error: No member 'm9'."
    code, _, err = cli("checkout", "NOPE-1", "m1")
    assert err.strip() == "error: No copy with the barcode NOPE-1."


def test_lending_from_the_command_line(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("checkout", "MAIN-0001", "100001")
    assert out.strip() == "Checked out MAIN-0001 (Middlemarch) to Ada Lovelace, due 2026-03-23."
    cli("policy", "set", "max_renewals", "3")
    cli.today("2026-03-10")
    code, out, _ = cli("renew", "MAIN-0001")
    assert out.splitlines() == ["Renewed MAIN-0001, now due 2026-04-13.", "2 renewals left."]
    cli.today("2026-04-20")
    code, out, _ = cli("checkin", "MAIN-0001", "--branch", "EAST")
    assert out.splitlines() == [
        "Checked in MAIN-0001 (Middlemarch).",
        "It was 7 days late.",
        "Ada Lovelace's card is blocked until 2026-04-27.",
        "Send MAIN-0001 home to Main Library.",
    ]
    code, out, _ = cli("transfers")
    assert out.strip() == "MAIN-0001  EAST -> MAIN  since 2026-04-20"
    code, out, _ = cli("receive", "MAIN-0001", "--branch", "MAIN")
    assert out.splitlines() == [
        "Received MAIN-0001 at Main Library.",
        "Put MAIN-0001 back on the shelf.",
    ]


def test_holds_from_the_command_line(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0002", "m1")
    code, out, _ = cli("hold", "place", "t2", "m2", "--pickup", "EAST")
    assert out.splitlines()[0] == "Placed hold h1 on Dune for Grace Hopper."
    code, out, _ = cli("hold", "queue", "t2")
    assert out.strip() == "1. Grace Hopper  (placed 2026-03-02)"
    code, out, _ = cli("checkin", "MAIN-0002", "--branch", "MAIN")
    assert out.splitlines()[-1] == "Send MAIN-0002 to East Branch for hold h1."
    code, out, _ = cli("receive", "MAIN-0002", "--branch", "EAST")
    assert out.splitlines()[-1] == "Put MAIN-0002 on the hold shelf for Grace Hopper (hold h1)."
    code, out, _ = cli("holds", "m2")
    assert out.strip() == "h1     Dune  ready for pickup, pickup at East Branch until 2026-03-09"


def test_showing_things(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli("checkout", "EAST-0001", "m1")
    code, out, _ = cli("title", "show", "t1")
    assert "  by George Eliot" in out
    assert "  0 of 2 copies on the shelf" in out
    assert "MAIN-0001    on loan" in out
    code, out, _ = cli("member", "show", "m1")
    assert "  card 100001" in out
    assert "  2 items on loan" in out
    assert "  0 holds" in out
    code, out, _ = cli("loans", "m1")
    assert out.splitlines()[0] == "MAIN-0001    Middlemarch  due 2026-03-23"
    code, out, _ = cli("copy", "show", "EAST-0001")
    assert "  on loan to Ada Lovelace, due 2026-03-23" in out
    code, out, _ = cli("search", "eliot")
    assert out.strip() == "t1     Middlemarch (George Eliot)  (0 of 2 copies on the shelf)"
    code, out, _ = cli("search", "zzz")
    assert out.strip() == "Nothing matches 'zzz'."


def test_the_daily_run_and_delivery(cli, tmp_path) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli("checkout", "EAST-0001", "m2")
    cli("checkout", "MAIN-0002", "m2")
    cli.today("2026-03-30")
    code, out, _ = cli("daily")
    assert out.splitlines() == [
        "Wrote 0 due-soon notices.",
        "Wrote 3 overdue notices.",
        "0 holds expired.",
    ]
    code, out, _ = cli("deliver", str(tmp_path / "outbox"))
    assert out.strip() == f"Delivered 5 notices to {tmp_path / 'outbox'}."
    code, out, _ = cli("notices", "m2")
    assert out.splitlines()[1] == "n4     2026-03-30  Grace Hopper: Overdue: Middlemarch"


def test_reports_from_the_command_line(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli("checkout", "MAIN-0002", "m1")
    cli.today("2026-04-02")
    code, out, _ = cli("report", "overdue")
    assert out.splitlines()[0] == "Overdue on 2026-04-02"
    assert out.splitlines()[-2] == "2 loans are overdue."
    code, out, _ = cli("report", "circulation", "--from", "2026-03-01", "--to", "2026-03-31")
    assert out.splitlines()[0] == "Circulation from 2026-03-01 to 2026-03-31"
    code, out, _ = cli("--json", "report", "popular", "--from", "2026-03-01")
    assert json.loads(out)["lines"][0]["checkouts"] == 1
    code, _, err = cli("report", "popular", "--from", "2026-04-01", "--to", "2026-03-01")
    assert err.strip() == "error: The period ends before it starts."


def test_import_export_backup_and_undo(cli, tmp_path) -> None:
    cli_seed(cli)
    source = tmp_path / "members.csv"
    source.write_text(
        "name,card,email\nEdsger Dijkstra,100010,\nShort,12,\nBad,1234,\nAda King,100001,\n"
        "Barbara Liskov,100011,\nGrace Hopper,100002,grace@example.org\n",
        encoding="utf-8",
    )
    code, out, _ = cli("import", "members", str(source))
    assert out.splitlines() == [
        "Added 2 rows.",
        "Updated 2 rows.",
        "Skipped 2 rows:",
        "  line 3: '12' is not a card number (6 to 14 digits).",
        "  line 4: '1234' is not a card number (6 to 14 digits).",
    ]
    code, out, _ = cli("export", "members", "--out", str(tmp_path / "out.csv"))
    assert out.strip() == f"Wrote 4 rows to {tmp_path / 'out.csv'}."
    code, out, _ = cli("backup")
    assert out.strip().startswith("Saved a backup to ")
    code, out, _ = cli("undo")
    assert out.strip() == "Undid import members."
    code, out, _ = cli("history")
    assert out.splitlines()[0].startswith("2026-03-02  add member  (")
    backup = next((tmp_path / "backups").iterdir())
    code, out, _ = cli("restore", str(backup))
    assert out.splitlines() == [
        f"Restored {backup.name}.",
        "  4 members",
        "  2 titles",
        "  3 copies",
        "  0 items on loan",
    ]
