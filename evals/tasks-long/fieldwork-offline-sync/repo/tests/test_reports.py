from conftest import seed
from fieldbook.reports import open_findings_report, region_report, site_summary, workload_report


def test_open_findings_report(fb) -> None:
    ids = seed(fb)
    rows = open_findings_report(fb)
    assert [row["site"] for row in rows] == [ids["school"], ids["harbour"]]
    harbour = rows[1]
    assert (harbour["high"], harbour["low"], harbour["total"]) == (1, 1, 2)


def test_site_summary(fb) -> None:
    ids = seed(fb)
    rows = {row["site"]: row for row in site_summary(fb)}
    harbour = rows[ids["harbour"]]
    assert (harbour["done"], harbour["planned"], harbour["average_score"]) == (1, 0, 67)
    assert harbour["last_inspected"] == "2026-03-02"
    assert harbour["passed"] is False
    assert rows[ids["school"]]["planned"] == 1


def test_workload_report(fb) -> None:
    ids = seed(fb)
    fb.schedule(ids["harbour"], ids["boiler"], scheduled="2026-02-01")
    rows = workload_report(fb, on="2026-03-10")
    assert [(r["inspector"], r["planned"], r["overdue"], r["done"]) for r in rows] == [
        (ids["kim"], 0, 0, 1),
        (ids["ola"], 1, 1, 0),
        (None, 1, 1, 0),
    ]


def test_region_report(fb) -> None:
    seed(fb)
    rows = region_report(fb)
    assert [(r["region"], r["sites"], r["open_findings"], r["worst"]) for r in rows] == [
        ("north", 1, 2, "high"),
        ("south", 1, 1, "critical"),
    ]


def test_reports_follow_removals(fb) -> None:
    ids = seed(fb)
    fb.remove_site(ids["school"])
    assert [row["site"] for row in open_findings_report(fb)] == [ids["harbour"]]
    assert [r["region"] for r in region_report(fb)] == ["north"]
