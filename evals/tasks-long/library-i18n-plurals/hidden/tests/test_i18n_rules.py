"""The catalogue rules (README, Languages, rules 1-6) through shelfwise.i18n."""

from datetime import date

import pytest
from conftest import expect
from shelfwise.i18n import LANGUAGES, format_date, message, plural_category

PLURALS = [
    ("en", 0, "other"),
    ("en", 1, "one"),
    ("en", 2, "other"),
    ("en", 21, "other"),
    ("de", 0, "other"),
    ("de", 1, "one"),
    ("de", 11, "other"),
    ("fr", 0, "one"),
    ("fr", 1, "one"),
    ("fr", 2, "other"),
    ("fr", 100, "other"),
    ("pl", 0, "many"),
    ("pl", 1, "one"),
    ("pl", 2, "few"),
    ("pl", 3, "few"),
    ("pl", 4, "few"),
    ("pl", 5, "many"),
    ("pl", 11, "many"),
    ("pl", 12, "many"),
    ("pl", 13, "many"),
    ("pl", 14, "many"),
    ("pl", 21, "many"),
    ("pl", 22, "few"),
    ("pl", 24, "few"),
    ("pl", 25, "many"),
    ("pl", 102, "few"),
    ("pl", 112, "many"),
    ("pl", 1001, "many"),
]


def test_the_languages() -> None:
    assert tuple(LANGUAGES) == ("en", "de", "pl", "fr")


def test_plural_categories() -> None:
    got = [(lang, n, plural_category(lang, n)) for lang, n, _ in PLURALS]
    assert got == PLURALS


@pytest.mark.parametrize(
    ("lang", "text"),
    [("en", "2026-03-14"), ("de", "14.03.2026"), ("pl", "14.03.2026"), ("fr", "14/03/2026")],
)
def test_date_formats(lang, text) -> None:
    assert format_date(lang, date(2026, 3, 14)) == text


@pytest.mark.parametrize("lang", ["en", "de", "pl", "fr"])
@pytest.mark.parametrize("count", [0, 1, 2, 5, 12, 22, 25])
def test_plural_messages(lang, count) -> None:
    assert message(lang, "renew.left", count=count) == expect(lang, "renew.left", count=count)


def test_some_plurals_word_for_word() -> None:
    assert message("en", "checkin.late", count=1) == "It was 1 day late."
    assert message("en", "checkin.late", count=0) == "It was 0 days late."
    assert message("fr", "report.overdue.days", count=0) == "0 jour"
    assert message("pl", "report.overdue.days", count=22) == "22 dni"
    assert message("pl", "count.titles", count=22) == "22 tytuły"
    assert message("pl", "count.titles", count=25) == "25 tytułów"
    assert message("de", "renew.left", count=1) == "Noch 1 Verlängerung möglich."


def test_dates_inside_messages() -> None:
    due = date(2026, 4, 9)
    assert message("de", "loans.due", date=due) == "fällig am 09.04.2026"
    assert message("fr", "loans.due", date=due) == "à rendre le 09/04/2026"
    assert message("en", "loans.due", date=due) == "due 2026-04-09"


def test_a_missing_key_falls_back_to_english() -> None:
    assert message("fr", "report.holds.title") == "Holds queue"
    assert message("pl", "export.wrote", count=3, file="x.csv") == "Wrote 3 rows to x.csv."
    assert message("pl", "export.wrote", count=1, file="x.csv") == "Wrote 1 row to x.csv."


def test_a_missing_plural_form_uses_other() -> None:
    # Polish hold.ahead has no "many"
    assert message("pl", "hold.ahead", count=5) == expect("pl", "hold.ahead", count=5)
    assert message("pl", "hold.ahead", count=5) == "Osób w kolejce przed tobą: 5."
    assert message("pl", "hold.ahead", count=3) == "W kolejce przed tobą są 3 osoby."


def test_numbers_are_plain() -> None:
    assert message("de", "count.members", count=1234) == "1234 Mitglieder"
