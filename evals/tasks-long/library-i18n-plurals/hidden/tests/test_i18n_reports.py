"""Reports in every language (README, Languages, rule 14)."""

from datetime import date

import pytest
from conftest import cli_seed, day, expect, seed
from shelfwise import reports


def busy(lib, clock) -> dict[str, str]:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    lib.checkout(ids["a1"], ids["grace"])
    clock.set("2026-03-10")
    lib.checkin(ids["m1"], "EAST")
    lib.place_hold(ids["dune"], ids["alan"], "EAST")
    return ids


def cells(line: str) -> list[str]:
    return [cell for cell in line.split("  ") if cell.strip()]


@pytest.mark.parametrize("lang", ["en", "de", "pl", "fr"])
def test_circulation(lib, clock, lang) -> None:
    busy(lib, clock)
    report = reports.circulation(lib, date(2026, 3, 1), date(2026, 3, 31))
    lines = reports.render_circulation(report, lang).splitlines()
    assert lines[0] == expect(
        lang, "report.circulation.title", start=date(2026, 3, 1), end=date(2026, 3, 31)
    )
    assert [c.strip() for c in cells(lines[2])] == [
        expect(lang, "report.col.branch"),
        expect(lang, "report.col.checkouts"),
        expect(lang, "report.col.returns"),
        expect(lang, "report.col.holds"),
    ]
    assert [c.strip() for c in cells(lines[-1])] == [expect(lang, "report.total"), "3", "1", "1"]


def test_the_default_render_is_english(lib, clock) -> None:
    busy(lib, clock)
    report = reports.overdue(lib, date(2026, 4, 1))
    assert reports.render_overdue(report).splitlines()[0] == "Overdue on 2026-04-01"


@pytest.mark.parametrize("lang", ["de", "pl", "fr"])
def test_overdue(lib, clock, lang) -> None:
    busy(lib, clock)
    report = reports.overdue(lib, date(2026, 4, 5))
    lines = reports.render_overdue(report, lang).splitlines()
    assert lines[0] == expect(lang, "report.overdue.title", date=date(2026, 4, 5))
    assert [c.strip() for c in cells(lines[2])] == [
        expect(lang, "report.col.member"),
        expect(lang, "report.col.card"),
        expect(lang, "report.col.barcode"),
        expect(lang, "report.col.title"),
        expect(lang, "report.col.due"),
        expect(lang, "report.col.late"),
    ]
    first = [c.strip() for c in cells(lines[3])]
    assert first[-2:] == [day(lang, date(2026, 3, 23)), expect(lang, "report.overdue.days", count=13)]
    assert lines[-2:] == [
        expect(lang, "report.overdue.loans", count=2),
        expect(lang, "report.overdue.members", count=2),
    ]


def test_overdue_plurals(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    report = reports.overdue(lib, date(2026, 3, 24))
    lines = reports.render_overdue(report, "pl").splitlines()
    assert cells(lines[3])[-1].strip() == expect("pl", "report.overdue.days", count=1)
    assert lines[-2:] == [
        expect("pl", "report.overdue.loans", count=1),
        expect("pl", "report.overdue.members", count=1),
    ]
    report = reports.overdue(lib, date(2026, 4, 14))
    assert cells(reports.render_overdue(report, "pl").splitlines()[3])[-1].strip() == expect(
        "pl", "report.overdue.days", count=22
    )


@pytest.mark.parametrize("lang", ["de", "fr"])
def test_empty_reports(lib, lang) -> None:
    seed(lib)
    nothing = reports.overdue(lib, date(2026, 3, 2))
    assert reports.render_overdue(nothing, lang).splitlines()[-1] == expect(
        lang, "report.overdue.empty"
    )
    popular = reports.popular(lib, date(2025, 1, 1), date(2025, 1, 31))
    assert reports.render_popular(popular, lang).splitlines() == [
        expect(lang, "report.popular.title", start=date(2025, 1, 1), end=date(2025, 1, 31)),
        "",
        expect(lang, "report.popular.empty"),
    ]
    queue = reports.holds_queue(lib)
    assert reports.render_holds(queue, lang).splitlines() == [
        expect(lang, "report.holds.title"),
        "",
        expect(lang, "report.holds.empty"),
    ]


def test_french_holds_report_falls_back_to_english(lib, clock) -> None:
    busy(lib, clock)
    lines = reports.render_holds(reports.holds_queue(lib), "fr").splitlines()
    assert lines[0] == "Holds queue"
    assert [c.strip() for c in cells(lines[2])] == ["Titre", "En attente", "Exemplaires"]


def test_popular_columns(lib, clock) -> None:
    busy(lib, clock)
    report = reports.popular(lib, date(2026, 3, 1), date(2026, 3, 31))
    lines = reports.render_popular(report, "de").splitlines()
    assert [c.strip() for c in cells(lines[2])] == ["#", "Titel", "Autor", "Ausleihen"]


def test_reports_from_the_command_line(cli) -> None:
    cli_seed(cli)
    cli("checkout", "MAIN-0001", "m1")
    cli.today("2026-04-02")
    out = cli("--lang", "fr", "report", "overdue")[1].splitlines()
    assert out[0] == expect("fr", "report.overdue.title", date=date(2026, 4, 2))
    assert out[-1] == expect("fr", "report.overdue.members", count=1)
    cli("library", "language", "de")
    out = cli("report", "circulation")[1].splitlines()
    assert out[0] == expect(
        "de", "report.circulation.title", start=date(2026, 4, 1), end=date(2026, 4, 2)
    )
    out = cli("report", "holds")[1].splitlines()
    assert out == [expect("de", "report.holds.title"), "", expect("de", "report.holds.empty")]
