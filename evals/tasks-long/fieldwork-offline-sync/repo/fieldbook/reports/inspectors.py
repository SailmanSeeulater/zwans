"""Workload per inspector: planned inspections, how many of those are overdue, and how many
they have done. Inspections nobody is assigned to are counted under "(nobody)"."""

from fieldbook.clock import days_between, today
from fieldbook.reports.tables import render_rows


def workload_report(fb, on: str | None = None) -> list[dict]:
    day = on or today(fb.clock)
    grace = fb.settings.overdue_grace_days
    names = {row["id"]: row["name"] for row in fb.store.rows("inspectors")}
    rows: dict[str | None, dict] = {}
    for inspector_id, name in names.items():
        rows[inspector_id] = {"inspector": inspector_id, "name": name, "planned": 0,
                              "overdue": 0, "done": 0}
    for row in fb.store.rows("inspections"):
        key = row.get("inspector_id")
        entry = rows.setdefault(key, {"inspector": key, "name": names.get(key, "(nobody)"),
                                      "planned": 0, "overdue": 0, "done": 0})
        if row["status"] == "planned":
            entry["planned"] += 1
            scheduled = row.get("scheduled")
            if scheduled and days_between(scheduled, day) > grace:
                entry["overdue"] += 1
        elif row["status"] == "done":
            entry["done"] += 1
    ordered = [rows[key] for key in names if key in rows]
    if None in rows:
        ordered.append(rows[None])
    return ordered


def render(rows: list[dict]) -> str:
    return render_rows(rows, ["inspector", "name", "planned", "overdue", "done"])
