"""Notices in the member's language (README, Languages, rules 11 and 16)."""

import json
from datetime import date

import pytest
from conftest import cli_seed, expect, seed
from shelfwise.io.csv_import import import_members
from shelfwise.jobs.daily import run_daily
from shelfwise.jobs.deliver import deliver

LIB = "Shelfwise Library"


def body(lang: str, name: str, kind: str, items: list[dict] | None = None, **params) -> str:
    parts = [
        expect(lang, "notice.greeting", name=name),
        expect(lang, f"notice.{kind}.body", library=LIB, **params),
    ]
    if items:
        parts.append("\n".join(expect(lang, "notice.item_due", **item) for item in items))
    parts.append(expect(lang, "notice.signoff", library=LIB))
    return "\n\n".join(parts)


@pytest.mark.parametrize("lang", ["en", "de", "pl", "fr"])
def test_welcome_in_the_members_language(lib, lang) -> None:
    member = lib.add_member("Hans Fallada", "100050", language=lang)
    [notice] = lib.notices_of(member.id)
    assert notice.language == lang
    assert notice.subject == expect(lang, "notice.welcome.subject", library=LIB)
    assert notice.body == body(lang, "Hans Fallada", "welcome", card="100050", count=8)


def test_welcome_with_a_one_item_limit(lib) -> None:
    lib.set_policy("max_loans", 1)
    member = lib.add_member("Hans Fallada", "100050", language="de")
    assert lib.notices_of(member.id)[0].body == body(
        "de", "Hans Fallada", "welcome", card="100050", count=1
    )


def test_no_preference_means_the_library_default(lib) -> None:
    lib.set_default_language("fr")
    member = lib.add_member("Marcel Proust", "100060")
    assert member.language is None
    notice = lib.notices_of(member.id)[0]
    assert notice.language == "fr"
    assert notice.subject == expect("fr", "notice.welcome.subject", library=LIB)


def test_hold_ready_and_expired(lib, clock) -> None:
    ids = seed(lib)
    lib.update_member(ids["grace"], language="pl")
    lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    ready = lib.notices_of(ids["grace"])[-1]
    assert ready.subject == expect("pl", "notice.hold_ready.subject", title="Dune")
    assert ready.body == body(
        "pl", "Grace Hopper", "hold_ready", title="Dune", branch="Main Library",
        until=date(2026, 3, 9),
    )
    clock.set("2026-03-10")
    run_daily(lib)
    expired = lib.notices_of(ids["grace"])[-1]
    assert expired.kind == "hold_expired"
    assert expired.subject == expect("pl", "notice.hold_expired.subject", title="Dune")
    assert expired.body == body(
        "pl", "Grace Hopper", "hold_expired", title="Dune", until=date(2026, 3, 9)
    )


@pytest.mark.parametrize(("lang", "days"), [("fr", 1), ("pl", 3), ("pl", 5), ("de", 1)])
def test_blocked(lib, clock, lang, days) -> None:
    ids = seed(lib)
    lib.update_member(ids["ada"], language=lang)
    lib.checkout(ids["m1"], ids["ada"])
    clock.set(date.fromordinal(date(2026, 3, 23).toordinal() + days))
    lib.checkin(ids["m1"], "MAIN")
    notice = lib.notices_of(ids["ada"])[-1]
    assert notice.subject == expect(lang, "notice.blocked.subject")
    until = date.fromordinal(clock.today().toordinal() + days)
    assert notice.body == body(
        lang, "Ada Lovelace", "blocked", title="Middlemarch", count=days, until=until
    )


def test_due_soon_and_overdue(lib, clock) -> None:
    ids = seed(lib)
    lib.update_member(ids["ada"], language="pl")
    lib.update_member(ids["grace"], language="de")
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    lib.checkout(ids["a1"], ids["grace"])
    clock.set("2026-03-21")
    run = run_daily(lib)
    ada, grace = run.due_soon
    due = date(2026, 3, 23)
    assert ada.subject == expect("pl", "notice.due_soon.subject", count=2)
    assert ada.body == body(
        "pl",
        "Ada Lovelace",
        "due_soon",
        items=[
            {"title": "Middlemarch", "barcode": "MAIN-0001", "due": due},
            {"title": "Dune", "barcode": "MAIN-0002", "due": due},
        ],
        count=2,
    )
    assert grace.subject == expect("de", "notice.due_soon.subject", count=1)
    clock.set("2026-03-26")
    run = run_daily(lib)
    first = run.overdue[0]
    assert first.language == "pl"
    assert first.subject == expect("pl", "notice.overdue.subject", title="Middlemarch")
    assert first.body == body(
        "pl", "Ada Lovelace", "overdue", title="Middlemarch", barcode="MAIN-0001", due=due,
        count=3,
    )
    assert run.overdue[2].body == body(
        "de", "Grace Hopper", "overdue", title="Atlas of Remote Islands", barcode="EAST-0002",
        due=due, count=3,
    )


def test_a_notice_keeps_its_text(lib) -> None:
    ids = seed(lib)
    before = lib.notices_of(ids["ada"])[0]
    lib.update_member(ids["ada"], language="de")
    lib.set_default_language("fr")
    after = lib.notices_of(ids["ada"])[0]
    assert (after.subject, after.body, after.language) == (before.subject, before.body, "en")


def test_the_cli_language_does_not_reach_notices(cli) -> None:
    cli_seed(cli)
    cli("member", "edit", "m2", "--language", "pl")
    cli("--lang", "de", "checkout", "MAIN-0001", "m1")
    cli.env_lang("fr")
    cli("hold", "place", "t1", "m2", "--pickup", "EAST")
    cli("--lang", "de", "member", "add", "Hans", "--card", "100050")
    cli.env_lang(None)
    cli.today("2026-03-22")
    cli("--lang", "fr", "daily")
    notices = json.loads(cli("--json", "notices")[1])
    assert [(n["kind"], n["language"]) for n in notices] == [
        ("welcome", "en"),
        ("welcome", "en"),
        ("hold_ready", "pl"),
        ("welcome", "en"),
        ("due_soon", "en"),
        ("hold_expired", "pl"),
    ]
    assert notices[2]["subject"] == expect("pl", "notice.hold_ready.subject", title="Middlemarch")
    assert notices[4]["subject"] == expect("en", "notice.due_soon.subject", count=1)


def test_imported_members_are_welcomed_in_their_language(lib) -> None:
    seed(lib)
    result = import_members(
        lib,
        "name,card,language\nHans Fallada,100050,de\nMarie Curie,100051,pl\nNobody,100052,\n"
        "Wrong,100053,xx\nAda King,100001,fr\n",
    )
    assert (result.added, result.updated) == (3, 1)
    assert [line for line, _ in result.skipped] == [5]
    assert lib.member("100050").language == "de"
    assert lib.member("100052").language is None
    assert lib.member("100001").language == "fr"
    assert lib.notices_of("100050")[0].subject == expect("de", "notice.welcome.subject", library=LIB)
    assert lib.notices_of("100051")[0].language == "pl"
    assert lib.notices_of("100052")[0].language == "en"
    import_members(lib, "name,card,language\nAda King,100001,\n")
    assert lib.member("100001").language == "fr"


def test_delivered_files_keep_their_headers(lib, tmp_path) -> None:
    lib.add_member("Hans Fallada", "100050", "hans@example.org", language="de")
    [path] = deliver(lib, tmp_path)
    text = path.read_text(encoding="utf-8")
    subject = expect("de", "notice.welcome.subject", library=LIB)
    assert text.startswith(
        f"To: Hans Fallada <hans@example.org>\nSubject: {subject}\nDate: 2026-03-02\n\n"
    )
