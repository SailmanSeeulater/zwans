"""Command output and errors in the CLI's language (README, Languages, rules 12-13)."""

import json
from datetime import date

import pytest
from conftest import cli_seed, error, expect

D = date.fromisoformat


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_checkout_renew_checkin(cli, lang) -> None:
    cli_seed(cli)
    code, out, _ = cli("--lang", lang, "checkout", "MAIN-0001", "100001")
    assert out.strip() == expect(
        lang,
        "checkout.done",
        barcode="MAIN-0001",
        title="Middlemarch",
        member="Ada Lovelace",
        due=D("2026-03-23"),
    )
    code, out, _ = cli("--lang", lang, "renew", "MAIN-0001")
    assert out.splitlines() == [
        expect(lang, "renew.done", barcode="MAIN-0001", due=D("2026-04-13")),
        expect(lang, "renew.left", count=1),
    ]
    code, out, _ = cli("--lang", lang, "renew", "MAIN-0001")
    assert out.splitlines()[1] == expect(lang, "renew.left", count=0)
    cli.today("2026-05-05")
    code, out, _ = cli("--lang", lang, "checkin", "MAIN-0001", "--branch", "EAST")
    assert out.splitlines() == [
        expect(lang, "checkin.done", barcode="MAIN-0001", title="Middlemarch"),
        expect(lang, "checkin.late", count=1),
        expect(lang, "checkin.blocked", member="Ada Lovelace", until=D("2026-05-06")),
        expect(lang, "route.home", barcode="MAIN-0001", branch="Main Library"),
    ]


@pytest.mark.parametrize(("days", "lang"), [(2, "pl"), (5, "pl"), (22, "pl"), (12, "pl"), (2, "fr")])
def test_days_late_plurals(cli, days, lang) -> None:
    cli_seed(cli)
    cli("policy", "set", "max_block_days", "100")
    cli("checkout", "MAIN-0001", "m1")
    late = D("2026-03-23").toordinal() + days
    cli.today(date.fromordinal(late).isoformat())
    out = cli("--lang", lang, "checkin", "MAIN-0001", "--branch", "MAIN")[1].splitlines()
    assert out[1] == expect(lang, "checkin.late", count=days)
    assert out[-1] == expect(lang, "route.shelf", barcode="MAIN-0001")


def test_holds_in_polish(cli) -> None:
    cli_seed(cli)
    cli("member", "add", "Alan Turing", "--card", "100003")
    cli("member", "add", "Edsger Dijkstra", "--card", "100004")
    cli("checkout", "MAIN-0002", "m1")
    code, out, _ = cli("--lang", "pl", "hold", "place", "t2", "m2", "--pickup", "EAST")
    assert out.splitlines() == [
        expect("pl", "hold.placed", id="h1", title="Dune", member="Grace Hopper"),
        expect("pl", "hold.ahead", count=0),
    ]
    cli("hold", "place", "t2", "m3", "--pickup", "EAST")
    code, out, _ = cli("--lang", "pl", "hold", "place", "t2", "m4", "--pickup", "MAIN")
    assert out.splitlines()[1] == expect("pl", "hold.ahead", count=2)
    code, out, _ = cli("--lang", "pl", "hold", "queue", "t2")
    assert out.splitlines()[0] == expect(
        "pl", "hold.queue_line", position=1, member="Grace Hopper", date=D("2026-03-02")
    )
    code, out, _ = cli("--lang", "pl", "renew", "MAIN-0002")
    assert code == 1
    assert out == ""


def test_holds_in_french(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0002", "m1")
    code, out, _ = cli("--lang", "fr", "hold", "place", "t2", "m2", "--pickup", "EAST")
    assert out.splitlines()[1] == expect("fr", "hold.ahead", count=0)
    assert out.splitlines()[1] == "0 membre avant vous dans la file."
    code, out, _ = cli("--lang", "fr", "checkin", "MAIN-0002", "--branch", "MAIN")
    assert out.splitlines()[-1] == expect(
        "fr", "route.to_hold", barcode="MAIN-0002", branch="East Branch", hold="h1"
    )
    code, out, _ = cli("--lang", "fr", "transfers")
    assert out.strip() == expect(
        "fr", "transfers.line", barcode="MAIN-0002", source="MAIN", target="EAST",
        date=D("2026-03-02"),
    )
    code, out, _ = cli("--lang", "fr", "receive", "MAIN-0002", "--branch", "EAST")
    assert out.splitlines() == [
        expect("fr", "receive.done", barcode="MAIN-0002", branch="East Branch"),
        expect("fr", "route.hold_shelf", barcode="MAIN-0002", member="Grace Hopper", hold="h1"),
    ]
    code, out, _ = cli("--lang", "fr", "holds", "m2")
    status = expect("fr", "status.hold.ready")
    assert out.strip().endswith(
        expect("fr", "holds.line", status=status, branch="East Branch")
        + " "
        + expect("fr", "holds.until", date=D("2026-03-09"))
    )
    code, out, _ = cli("--lang", "fr", "hold", "cancel", "h1")
    assert out.strip() == expect("fr", "hold.cancelled", id="h1")


def test_a_hold_filled_at_once(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("--lang", "de", "hold", "place", "t2", "m2", "--pickup", "MAIN")
    assert out.splitlines()[1] == expect("de", "hold.ready_now", branch="Main Library")
    code, out, _ = cli("--lang", "de", "hold", "place", "t1", "m2", "--pickup", "EAST")
    assert out.splitlines()[1] == expect("de", "hold.ready_now", branch="East Branch")
    cli("checkout", "MAIN-0001", "m1")
    cli("member", "add", "Alan Turing", "--card", "100003")
    cli("checkin", "MAIN-0001", "--branch", "MAIN")
    code, out, _ = cli("--lang", "de", "hold", "place", "t1", "m3", "--pickup", "EAST")
    assert out.splitlines()[1] == expect("de", "hold.on_its_way", branch="East Branch")


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_title_and_copy_cards(cli, lang) -> None:
    cli_seed(cli)
    cli("title", "edit", "t1", "--year", "1871", "--subject", "novels")
    cli("member", "add", "Alan Turing", "--card", "100003")
    cli("checkout", "MAIN-0001", "m1")
    cli("hold", "place", "t1", "m2", "--pickup", "MAIN")
    cli("hold", "place", "t1", "m3", "--pickup", "MAIN")
    out = cli("--lang", lang, "title", "show", "t1")[1].splitlines()
    assert out[1:5] == [
        "  " + expect(lang, "title.by", author="George Eliot"),
        "  " + expect(lang, "title.published", year=1871),
        "  " + expect(lang, "title.isbn", isbn="9780141439549"),
        "  " + expect(lang, "title.subjects", subjects="novels"),
    ]
    assert out[5] == "  " + expect(lang, "title.availability", available=0, count=2)
    assert expect(lang, "status.copy.on_loan") in out[6]
    assert expect(lang, "status.copy.in_transit") in out[7]
    assert out[8] == "  " + expect(lang, "title.waiting", count=1)
    out = cli("--lang", lang, "copy", "show", "MAIN-0001")[1].splitlines()
    assert out[1:] == [
        "  " + expect(lang, "copy.status", status=expect(lang, "status.copy.on_loan")),
        "  " + expect(lang, "copy.at", branch="Main Library"),
        "  " + expect(lang, "copy.home", branch="Main Library"),
        "  " + expect(lang, "copy.on_loan", member="Ada Lovelace", due=D("2026-03-23")),
    ]


def test_search_lines_and_nothing_found(cli) -> None:
    cli_seed(cli)
    out = cli("--lang", "pl", "search", "dune")[1]
    shelf = expect("pl", "title.availability", available=1, count=1)
    assert out.strip() == f"t2     Dune (Frank Herbert)  ({shelf})"
    out = cli("--lang", "fr", "search", "zzz")[1]
    assert out.strip() == expect("fr", "search.none", text="zzz")


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_member_card_and_lists(cli, lang) -> None:
    cli("branch", "add", "MAIN", "Main Library")
    cli("member", "add", "Ada Lovelace", "--card", "100001", "--email", "a@example.org",
        "--branch", "MAIN")
    cli("member", "add", "Grace Hopper", "--card", "100002")
    out = cli("--lang", lang, "member", "show", "m1")[1].splitlines()
    assert out[1:] == [
        "  " + expect(lang, "member.card", card="100001"),
        "  " + expect(lang, "member.email", email="a@example.org"),
        "  " + expect(lang, "member.branch", branch="Main Library"),
        "  " + expect(lang, "member.joined", date=D("2026-03-02")),
        "  " + expect(lang, "member.loans", count=0),
        "  " + expect(lang, "member.holds", count=0),
    ]
    out = cli("--lang", lang, "loans", "m2")[1]
    assert out.strip() == expect(lang, "loans.none", name="Grace Hopper")
    out = cli("--lang", lang, "holds", "m2")[1]
    assert out.strip() == expect(lang, "holds.none", name="Grace Hopper")


def test_member_flags_and_loan_lines(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli("checkout", "MAIN-0002", "m1")
    cli.today("2026-03-27")
    cli("checkin", "MAIN-0002", "--branch", "MAIN")
    out = cli("--lang", "de", "loans", "m1", "--all")[1].splitlines()
    assert out[0] == (
        "MAIN-0001    Middlemarch  "
        + expect("de", "loans.due", date=D("2026-03-23"))
        + "  "
        + expect("de", "loans.late", count=4)
    )
    assert out[1].endswith(expect("de", "loans.returned", date=D("2026-03-27")))
    out = cli("--lang", "de", "member", "show", "m1")[1]
    assert "  " + expect("de", "member.blocked", date=D("2026-03-31")) in out
    assert "  " + expect("de", "member.loans", count=1) in out
    out = cli("--lang", "de", "member", "list")[1]
    assert expect("de", "member.blocked_flag") in out.splitlines()[0]
    cli("checkin", "MAIN-0001", "--branch", "MAIN")
    cli.today("2026-04-30")
    code, out, _ = cli("--lang", "de", "member", "leave", "m2")
    assert out.strip() == expect("de", "member.recorded_leaving", name="Grace Hopper")
    out = cli("--lang", "de", "member", "list", "--all")[1]
    assert out.splitlines()[1].endswith(expect("de", "member.left_flag"))


def test_confirmations(cli) -> None:
    lang = "fr"
    code, out, _ = cli("--lang", lang, "branch", "add", "MAIN", "Main Library")
    assert out.strip() == expect(lang, "branch.added", code="MAIN", name="Main Library")
    code, out, _ = cli("--lang", lang, "title", "add", "Dune")
    assert out.strip() == expect(lang, "title.added", id="t1", title="Dune")
    code, out, _ = cli("--lang", lang, "copy", "add", "t1", "--branch", "MAIN")
    assert out.strip() == expect(
        lang, "copy.added", barcode="MAIN-0001", title="Dune", branch="Main Library"
    )
    code, out, _ = cli("--lang", lang, "member", "add", "Ada", "--card", "100001")
    assert out.strip() == expect(lang, "member.added", id="m1", name="Ada", card="100001")
    code, out, _ = cli("--lang", lang, "title", "edit", "t1", "--author", "Frank Herbert")
    assert out.strip() == expect(lang, "title.updated", id="t1")
    code, out, _ = cli("--lang", lang, "copy", "lost", "MAIN-0001")
    assert out.strip() == expect(lang, "copy.lost", barcode="MAIN-0001")
    code, out, _ = cli("--lang", lang, "branch", "close", "MAIN")
    assert out.strip() == expect(lang, "branch.closed", name="Main Library")
    out = cli("--lang", lang, "branch", "list")[1]
    assert out.strip().endswith(expect(lang, "branch.closed_flag"))
    code, out, _ = cli("--lang", lang, "policy", "set", "loan_days", "14")
    assert out.strip() == expect(lang, "policy.set", name="loan_days", value=14)
    code, out, _ = cli("--lang", lang, "library", "rename", "Bibliothèque")
    assert out.strip() == expect(lang, "library.renamed", name="Bibliothèque")


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_errors_from_deep_inside(cli, lang) -> None:
    cli_seed(cli)
    assert cli("--lang", lang, "member", "show", "m9")[2].strip() == error(
        lang, "error.no_member", ref="m9"
    )
    assert cli("--lang", lang, "checkout", "NOPE-1", "m1")[2].strip() == error(
        lang, "error.no_copy", barcode="NOPE-1"
    )
    cli("checkout", "MAIN-0001", "m1")
    cli("checkout", "EAST-0001", "m1")
    assert cli("--lang", lang, "member", "leave", "m1")[2].strip() == error(
        lang, "error.still_has_loans", name="Ada Lovelace", count=2
    )
    cli.today("2026-03-30")
    cli("checkin", "MAIN-0001", "--branch", "MAIN")
    assert cli("--lang", lang, "checkout", "MAIN-0002", "m1")[2].strip() == error(
        lang, "error.card_blocked", card="100001", until=D("2026-04-06")
    )
    assert cli("--lang", lang, "renew", "MAIN-0001")[2].strip() == error(
        lang, "error.not_on_loan", barcode="MAIN-0001"
    )
    assert cli("--lang", lang, "title", "add", "X", "--isbn", "123")[2].strip() == error(
        lang, "error.bad_isbn", isbn="123"
    )
    assert cli("--lang", lang, "report", "popular", "--from", "2026-04-01", "--to", "2026-03-01")[
        2
    ].strip() == error(lang, "error.period_backwards")


def test_plural_errors(cli) -> None:
    cli_seed(cli)
    cli("member", "add", "Alan Turing", "--card", "100003")
    cli("policy", "set", "max_loans", "1")
    cli("checkout", "MAIN-0001", "m1")
    assert cli("--lang", "pl", "checkout", "MAIN-0002", "m1")[2].strip() == error(
        "pl", "error.too_many_loans", name="Ada Lovelace", count=1
    )
    cli("hold", "place", "t1", "m2", "--pickup", "MAIN")
    cli("hold", "place", "t1", "m3", "--pickup", "MAIN")
    # m2's hold took the copy on the shelf at EAST; m3's is the one waiting
    assert cli("--lang", "fr", "renew", "MAIN-0001")[2].strip() == error(
        "fr", "error.renew_waiting", barcode="MAIN-0001", count=1
    )
    cli("member", "add", "Edsger Dijkstra", "--card", "100004")
    cli("hold", "place", "t1", "m4", "--pickup", "EAST")
    assert cli("--lang", "de", "renew", "MAIN-0001")[2].strip() == error(
        "de", "error.renew_waiting", barcode="MAIN-0001", count=2
    )
    cli("policy", "set", "max_holds", "1")
    assert cli("--lang", "pl", "hold", "place", "t2", "m2", "--pickup", "MAIN")[2].strip() == error(
        "pl", "error.too_many_holds", name="Grace Hopper", count=1
    )


def test_store_errors(cli, tmp_path) -> None:
    cli_seed(cli)
    code, _, err = cli("--lang", "pl", "restore", str(tmp_path / "missing.json"))
    assert err.strip() == error("pl", "error.no_backup", path=tmp_path / "missing.json")
    broken = tmp_path / "broken.json"
    broken.write_text('{"format": "other"}', encoding="utf-8")
    code, _, err = cli("--lang", "de", "restore", str(broken))
    inner = expect("de", "error.not_data_file", path=broken)
    assert err.strip() == error("de", "error.backup_unreadable", file="broken.json", reason=inner)


def test_undo_and_history(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli.today("2026-03-05")
    cli("renew", "MAIN-0001")
    out = cli("--lang", "de", "history")[1].splitlines()
    assert out[0] == expect(
        "de", "history.line", date=D("2026-03-05"), operation=expect("de", "op.renew"), count=1
    )
    assert out[1] == expect(
        "de", "history.line", date=D("2026-03-02"), operation=expect("de", "op.checkout"), count=2
    )
    code, out, _ = cli("--lang", "pl", "undo")
    assert out.strip() == expect("pl", "undo.done", operation=expect("pl", "op.renew"))
    code, out, _ = cli("--lang", "fr", "undo")
    assert out.strip() == expect("fr", "undo.done", operation=expect("fr", "op.checkout"))
    cli("library", "language", "pl")
    code, out, _ = cli("undo")
    assert out.strip() == expect("pl", "undo.done", operation=expect("pl", "op.set_language"))
    assert cli("library", "show")[1].splitlines()[1] == expect(
        "en", "library.language_line", language="en"
    )


def test_nothing_to_undo(cli) -> None:
    code, out, err = cli("--lang", "fr", "history")
    assert out.strip() == expect("fr", "history.none")
    code, out, err = cli("--lang", "fr", "undo")
    assert err.strip() == error("fr", "error.nothing_to_undo")


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_stats(cli, lang) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    out = cli("--lang", lang, "stats")[1].splitlines()
    assert out == [
        expect(lang, "count.titles", count=2),
        expect(lang, "count.copies", count=3),
        expect(lang, "count.members", count=2),
        expect(lang, "count.on_loan", count=1),
        expect(lang, "count.holds_waiting", count=0),
    ]


def test_backup_and_restore(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("--lang", "pl", "backup")
    backup = cli.path.parent / "backups" / "cli-2026-03-02-1.json"
    assert out.strip() == expect("pl", "backup.saved", file=backup)
    code, out, _ = cli("--lang", "pl", "restore", str(backup))
    assert out.splitlines() == [
        expect("pl", "restore.done", file=backup.name),
        "  " + expect("pl", "count.members", count=2),
        "  " + expect("pl", "count.titles", count=2),
        "  " + expect("pl", "count.copies", count=3),
        "  " + expect("pl", "count.on_loan", count=0),
    ]
    assert cli("--lang", "de", "backups")[1].strip() == backup.name


def test_import_report(cli, tmp_path) -> None:
    cli_seed(cli)
    source = tmp_path / "titles.csv"
    source.write_text(
        "title,author,isbn,branch,copies\n"
        "Kindred,Octavia E. Butler,,MAIN,1\n"
        ",Nobody,,,\n"
        "Lots,Someone,,WEST,3\n"
        "Bad,Someone,12345,,\n"
        "Few,Someone,,MAIN,x\n",
        encoding="utf-8",
    )
    code, out, _ = cli("--lang", "pl", "import", "titles", str(source))
    assert out.splitlines() == [
        expect("pl", "import.added", count=1),
        expect("pl", "import.updated", count=0),
        expect("pl", "import.skipped", count=4),
        "  " + expect("pl", "import.skipped_line", line=3, reason=expect("pl", "error.row_no_title")),
        "  " + expect(
            "pl", "import.skipped_line", line=4, reason=expect("pl", "error.no_branch", ref="WEST")
        ),
        "  " + expect(
            "pl", "import.skipped_line", line=5, reason=expect("pl", "error.bad_isbn", isbn="12345")
        ),
        "  " + expect(
            "pl", "import.skipped_line", line=6, reason=expect("pl", "error.bad_copies", text="x")
        ),
    ]
    code, out, _ = cli("--json", "--lang", "pl", "undo")
    code, out, _ = cli("--json", "import", "titles", str(source))
    reasons = [row["reason"] for row in json.loads(out)["skipped"]]
    assert reasons[0] == expect("en", "error.row_no_title")


def test_export_message_falls_back_to_english_in_polish(cli, tmp_path) -> None:
    cli_seed(cli)
    target = tmp_path / "titles.csv"
    code, out, _ = cli("--lang", "pl", "export", "titles", "--out", str(target))
    assert out.strip() == expect("pl", "export.wrote", count=2, file=target)
    assert out.strip() == f"Wrote 2 rows to {target}."
    code, out, _ = cli("--lang", "de", "export", "titles", "--out", str(target))
    assert out.strip() == expect("de", "export.wrote", count=2, file=target)
    assert target.read_text(encoding="utf-8").startswith("id,title,author,isbn,year,subjects")


def test_json_output_is_not_translated(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("--lang", "de", "--json", "checkout", "MAIN-0001", "m1")
    assert json.loads(out)["due_on"] == "2026-03-23"
    code, out, _ = cli("--lang", "fr", "--json", "title", "show", "t1")
    assert json.loads(out)["copies"][0]["status"] == "on_loan"


def test_daily_and_deliver(cli, tmp_path) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli.today("2026-03-22")
    code, out, _ = cli("--lang", "fr", "daily")
    assert out.splitlines() == [
        expect("fr", "daily.due_soon", count=1),
        expect("fr", "daily.overdue", count=0),
        expect("fr", "daily.expired", count=0),
    ]
    code, out, _ = cli("--lang", "pl", "deliver", str(tmp_path / "out"))
    assert out.strip() == expect("pl", "deliver.done", count=3, folder=tmp_path / "out")
    code, out, _ = cli("--lang", "de", "notices", "m1")
    assert out.splitlines()[1].startswith("n3     22.03.2026  Ada Lovelace: ")
    code, out, _ = cli("--lang", "de", "notices", "m9")
    assert out == ""
    assert cli("--lang", "de", "notices")[1].count("\n") == 3
