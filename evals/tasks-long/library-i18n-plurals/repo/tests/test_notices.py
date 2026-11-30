from datetime import date

from conftest import seed
from shelfwise.jobs.daily import run_daily
from shelfwise.jobs.deliver import deliver


def kinds(lib, member: str) -> list[str]:
    return [n.kind for n in lib.notices_of(member)]


def test_new_members_are_welcomed(lib) -> None:
    ids = seed(lib)
    [welcome] = lib.notices_of(ids["ada"])
    assert welcome.subject == "Welcome to Shelfwise Library"
    assert welcome.body == (
        "Hello Ada Lovelace,\n\n"
        "Your card number is 100001. You can borrow up to 8 items at a time.\n\n"
        "Your library, Shelfwise Library"
    )


def test_hold_ready_notice(lib) -> None:
    ids = seed(lib)
    lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    notice = lib.notices_of(ids["grace"])[-1]
    assert notice.kind == "hold_ready"
    assert notice.subject == "Ready for pickup: Dune"
    assert "Dune is waiting for you at Main Library until 2026-03-09." in notice.body


def test_blocked_notice(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    clock.set("2026-03-26")
    lib.checkin(ids["m1"], "MAIN")
    notice = lib.notices_of(ids["ada"])[-1]
    assert notice.kind == "blocked"
    assert notice.subject == "Your card is blocked"
    assert "You returned Middlemarch 3 days late, so your card is blocked until 2026-03-29." in (
        notice.body
    )


def test_the_daily_run(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    lib.checkout(ids["a1"], ids["grace"])
    clock.set("2026-03-21")
    run = run_daily(lib)
    assert [n.member_id for n in run.due_soon] == [ids["ada"], ids["grace"]]
    ada = run.due_soon[0]
    assert ada.subject == "2 items due soon"
    assert ada.body.split("\n\n")[1:3] == [
        "These items are due back soon:",
        "- Middlemarch (MAIN-0001), due 2026-03-23\n- Dune (MAIN-0002), due 2026-03-23",
    ]
    assert run.overdue == [] and run.expired == []
    again = run_daily(lib)
    assert again.due_soon == []


def test_overdue_notices_and_expired_holds(lib, clock) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    clock.set("2026-03-30")
    run = run_daily(lib)
    [overdue] = run.overdue
    assert overdue.subject == "Overdue: Middlemarch"
    assert "was due on 2026-03-23 and is now 7 days overdue." in overdue.body
    [expired] = run.expired
    assert expired.status == "expired"
    assert kinds(lib, ids["grace"])[-1] == "hold_expired"
    assert lib.copy(ids["d1"]).status == "available"


def test_delivery_writes_message_files(lib, tmp_path) -> None:
    ids = seed(lib)
    written = deliver(lib, tmp_path / "outbox")
    assert [p.name for p in written] == ["n1.txt", "n2.txt", "n3.txt"]
    text = (tmp_path / "outbox" / "n1.txt").read_text(encoding="utf-8")
    assert text.startswith(
        "To: Ada Lovelace <ada@example.org>\nSubject: Welcome to Shelfwise Library\n"
        "Date: 2026-03-02\n\nHello Ada Lovelace,"
    )
    assert all(n.sent_on == date(2026, 3, 2) for n in lib.notices_of(ids["ada"]))
    assert deliver(lib, tmp_path / "outbox") == []


def test_notices_are_not_undone(lib) -> None:
    ids = seed(lib)
    lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    lib.undo()
    assert lib.holds_of(ids["grace"]) == []
    assert kinds(lib, ids["grace"]) == ["welcome", "hold_ready"]
