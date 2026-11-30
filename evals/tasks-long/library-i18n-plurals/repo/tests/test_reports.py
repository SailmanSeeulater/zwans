from datetime import date

from conftest import seed
from shelfwise import reports


def busy(lib, clock) -> dict[str, str]:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.checkout(ids["d1"], ids["ada"])
    lib.checkout(ids["a1"], ids["grace"])
    lib.checkout(ids["m2"], ids["alan"])
    clock.set("2026-03-10")
    lib.checkin(ids["m1"], "EAST")
    lib.receive(ids["m1"], "MAIN")
    lib.checkout(ids["m1"], ids["grace"])
    lib.place_hold(ids["dune"], ids["alan"], "EAST")
    lib.place_hold(ids["atlas"], ids["ada"], "MAIN")
    return ids


def test_circulation(lib, clock) -> None:
    busy(lib, clock)
    report = reports.circulation(lib, date(2026, 3, 1), date(2026, 3, 31))
    assert [(x.code, x.checkouts, x.returns, x.holds) for x in report.lines] == [
        ("MAIN", 3, 0, 1),
        ("EAST", 2, 1, 1),
    ]
    assert report.totals == (5, 1, 2)
    text = reports.render_circulation(report)
    assert text.splitlines()[:5] == [
        "Circulation from 2026-03-01 to 2026-03-31",
        "",
        "Branch        Checkouts  Returns  Holds",
        "Main Library          3        0      1",
        "East Branch           2        1      1",
    ]
    assert text.splitlines()[5] == "Total                 5        1      2"


def test_overdue(lib, clock) -> None:
    busy(lib, clock)
    report = reports.overdue(lib, date(2026, 4, 5))
    assert [(x.barcode, x.days) for x in report.lines] == [
        ("EAST-0001", 13),
        ("EAST-0002", 13),
        ("MAIN-0002", 13),
        ("MAIN-0001", 5),
    ]
    assert report.members == 3
    text = reports.render_overdue(report)
    lines = text.splitlines()
    assert lines[0] == "Overdue on 2026-04-05"
    assert lines[2].split() == ["Member", "Card", "Barcode", "Title", "Due", "Late"]
    assert lines[3].endswith("2026-03-23  13 days")
    assert lines[-2:] == ["4 loans are overdue.", "3 members have overdue items."]
    empty = reports.render_overdue(reports.overdue(lib, date(2026, 3, 20)))
    assert empty.splitlines()[-1] == "Nothing is overdue."


def test_popular(lib, clock) -> None:
    ids = busy(lib, clock)
    report = reports.popular(lib, date(2026, 3, 1), date(2026, 3, 31))
    assert [(x.title_id, x.checkouts) for x in report.lines] == [
        (ids["middlemarch"], 3),
        (ids["dune"], 1),
        (ids["atlas"], 1),
    ]
    text = reports.render_popular(report)
    assert text.splitlines()[2].split() == ["#", "Title", "Author", "Checkouts"]
    nothing = reports.popular(lib, date(2025, 1, 1), date(2025, 1, 31))
    assert reports.render_popular(nothing).splitlines()[-1] == "Nothing was borrowed in that time."


def test_holds_queue(lib, clock) -> None:
    ids = busy(lib, clock)
    lib.place_hold(ids["dune"], ids["grace"], "MAIN")
    report = reports.holds_queue(lib)
    assert [(x.title, x.waiting, x.copies) for x in report.lines] == [
        ("Dune", 2, 1),
        ("Atlas of Remote Islands", 1, 1),
    ]
    text = reports.render_holds(report)
    assert text.splitlines()[0] == "Holds queue"
