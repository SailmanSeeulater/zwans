from datetime import date

from conftest import seed
from fixit.reports import buildings, parts, sla, workload


def rows_by_id(rows) -> dict:
    return {row.technician_id: row for row in rows}


def test_workload(fx) -> None:
    ids = seed(fx)
    first = fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 90)
    fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 30)
    fx.complete_visit(first.id, worked=75)
    rows = rows_by_id(workload.workload(fx))
    assert list(rows) == [ids["tom"], ids["ann"], ids["raj"], ids["zoe"]]
    tom = rows[ids["tom"]]
    assert (tom.open_orders, tom.visits, tom.booked_minutes, tom.worked_minutes) == (1, 2, 120, 75)
    assert rows[ids["raj"]].open_orders == 0


def test_workload_period(fx) -> None:
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-02T09:00", 90)
    fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 30)
    rows = rows_by_id(workload.workload(fx, date(2026, 3, 3), date(2026, 3, 3)))
    assert (rows[ids["tom"]].visits, rows[ids["tom"]].booked_minutes) == (1, 30)


def test_workload_leaves_out_inactive_technicians(fx) -> None:
    ids = seed(fx)
    fx.deactivate_technician(ids["zoe"])
    assert ids["zoe"] not in rows_by_id(workload.workload(fx))


def test_workload_to_dict_and_render(fx) -> None:
    ids = seed(fx)
    data = workload.to_dict(workload.workload(fx))
    tom = data["technicians"][0]
    assert tom["technician_id"] == ids["tom"]
    assert tom["open_orders"] == 1
    assert "Tom Baker" in workload.render(workload.workload(fx))


def test_sla_report(fx) -> None:
    ids = seed(fx)
    fx.complete_order(ids["tap"])  # well inside 24 hours
    report = sla.sla_report(fx)
    assert report.by_priority["high"].closed == 1
    assert report.by_priority["high"].met == 1
    assert report.by_technician[ids["tom"]].to_dict() == {"closed": 1, "met": 1, "breached": 0}
    assert report.total.closed == 1
    assert sla.to_dict(report)["by_technician"] == {
        ids["tom"]: {"closed": 1, "met": 1, "breached": 0}
    }


def test_open_by_building(fx) -> None:
    ids = seed(fx)
    rows = {row.building_id: row for row in buildings.open_by_building(fx)}
    elm, oak = rows[ids["elm"]], rows[ids["oak"]]
    assert (elm.open_orders, elm.unassigned, elm.by_priority["high"]) == (2, 0, 1)
    assert (oak.open_orders, oak.unassigned) == (1, 1)
    assert buildings.to_dict(list(rows.values()))["buildings"][1]["unassigned"] == 1


def test_parts_report(fx) -> None:
    ids = seed(fx)
    fx.use_part(ids["tap"], "washer", 2)
    fx.use_part(ids["lights"], "bulb", 3)
    fx.use_part(ids["tap"], "washer", 1)
    report = parts.parts_report(fx)
    assert report == {
        "by_part": {"bulb": 3, "washer": 3},
        "by_technician": {ids["tom"]: 3, ids["ann"]: 3},
    }
