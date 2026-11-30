"""Reports count crews: open orders per member, leads, visits in full for everyone booked."""

from datetime import date

from conftest import crew_world
from fixit.reports import buildings, sla, workload


def rows_by_id(fx, start=None, end=None) -> dict:
    return {row.technician_id: row for row in workload.workload(fx, start, end)}


def test_open_orders_count_for_every_member(fx) -> None:
    ids = crew_world(fx)
    rows = rows_by_id(fx)
    assert rows[ids["tom"]].open_orders == 2  # tap, boiler
    assert rows[ids["raj"]].open_orders == 1  # boiler
    assert rows[ids["kim"]].open_orders == 0


def test_leading_counts_the_orders_they_lead(fx) -> None:
    ids = crew_world(fx)
    rows = rows_by_id(fx)
    assert (rows[ids["tom"]].leading, rows[ids["raj"]].leading) == (2, 0)
    fx.set_lead(ids["boiler"], ids["raj"])
    rows = rows_by_id(fx)
    assert (rows[ids["tom"]].leading, rows[ids["raj"]].leading) == (1, 1)
    fx.complete_order(ids["boiler"])
    assert rows_by_id(fx)[ids["raj"]].leading == 0
    data = workload.to_dict(workload.workload(fx))
    assert {row["technician_id"]: row["leading"] for row in data["technicians"]}[ids["tom"]] == 1


def test_a_visit_counts_in_full_for_everyone_it_books(fx) -> None:
    ids = crew_world(fx)
    first = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 90)
    fx.schedule_visit(ids["boiler"], "2026-03-04T10:00", 30)
    fx.complete_visit(first.id, worked=80)
    rows = rows_by_id(fx)
    for name in ("tom", "raj"):
        row = rows[ids[name]]
        assert (row.visits, row.booked_minutes, row.worked_minutes) == (2, 120, 80), name
    assert rows[ids["kim"]].visits == 0


def test_workload_follows_the_crew_and_the_period(fx) -> None:
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.schedule_visit(ids["boiler"], "2026-03-04T10:00", 30)
    fx.set_crew(ids["boiler"], [ids["kim"], ids["raj"]])
    rows = rows_by_id(fx, date(2026, 3, 4), date(2026, 3, 4))
    assert (rows[ids["kim"]].visits, rows[ids["kim"]].booked_minutes) == (1, 30)
    assert rows[ids["tom"]].visits == 0
    assert rows[ids["raj"]].booked_minutes == 30


def test_sla_counts_a_done_order_for_every_member(fx) -> None:
    ids = crew_world(fx)
    fx.complete_order(ids["boiler"])
    report = sla.sla_report(fx)
    assert report.by_technician[ids["tom"]].closed == 1
    assert report.by_technician[ids["raj"]].to_dict() == {"closed": 1, "met": 1, "breached": 0}
    assert report.total.closed == 1
    assert report.by_priority["normal"].closed == 1
    assert sla.to_dict(report)["by_technician"][ids["raj"]]["closed"] == 1


def test_unassigned_means_an_empty_crew(fx) -> None:
    ids = crew_world(fx)
    rows = {row.building_id: row for row in buildings.open_by_building(fx)}
    assert (rows[ids["oak"]].open_orders, rows[ids["oak"]].unassigned) == (2, 1)
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    rows = {row.building_id: row for row in buildings.open_by_building(fx)}
    assert rows[ids["oak"]].unassigned == 1
    fx.remove_from_crew(ids["boiler"], ids["raj"])
    rows = {row.building_id: row for row in buildings.open_by_building(fx)}
    assert rows[ids["oak"]].unassigned == 2


def test_cli_workload_has_leading(cli) -> None:
    import json

    for argv in (
        ("building", "add", "Elm Court"),
        ("unit", "add", "b1", "2A"),
        ("tech", "add", "Tom Baker", "--skill", "plumbing"),
        ("tech", "add", "Raj Patel", "--skill", "plumbing"),
        ("order", "add", "u1", "Boiler swap", "--category", "plumbing",
         "--assignee", "t2", "--assignee", "t1"),
    ):
        assert cli(*argv)[0] == 0
    code, out, _ = cli("--json", "report", "workload")
    rows = {row["technician_id"]: row for row in json.loads(out)["technicians"]}
    assert (rows["t1"]["open_orders"], rows["t1"]["leading"]) == (1, 0)
    assert (rows["t2"]["open_orders"], rows["t2"]["leading"]) == (1, 1)
