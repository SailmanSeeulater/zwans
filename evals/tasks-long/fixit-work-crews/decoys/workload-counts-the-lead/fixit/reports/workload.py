"""The workload report: what each active technician has on their plate.

For each active technician, in id order:
- open_orders: open orders whose crew they're on;
- leading: open orders they lead;
- visits: their booked and done visits starting in the period;
- booked_minutes: the planned minutes of those visits;
- worked_minutes: the minutes worked on the done ones.

A visit counts in full for every technician it books. The period is `start` to `end`,
both dates included; leaving one out leaves that side open.
"""

from dataclasses import asdict, dataclass
from datetime import date

from fixit.models import OPEN_STATUSES
from fixit.reports.tables import hours, table


@dataclass
class WorkloadRow:
    technician_id: str
    name: str
    open_orders: int = 0
    leading: int = 0
    visits: int = 0
    booked_minutes: int = 0
    worked_minutes: int = 0


def _in_period(day: str, start: date | None, end: date | None) -> bool:
    when = date.fromisoformat(day[:10])
    return (start is None or when >= start) and (end is None or when <= end)


def workload(fx, start: date | None = None, end: date | None = None) -> list[WorkloadRow]:
    store = fx.store
    rows = {
        tech["id"]: WorkloadRow(tech["id"], tech["name"])
        for tech in store.rows("technicians")
        if tech.get("active", True)
    }
    for order in store.rows("orders"):
        if order["status"] not in OPEN_STATUSES:
            continue
        for position, technician_id in enumerate(order["assignees"]):
            if technician_id in rows and position == 0:
                rows[technician_id].open_orders += 1
                rows[technician_id].leading += 1
    for visit in store.rows("visits"):
        if visit["status"] == "cancelled" or not _in_period(visit["start"], start, end):
            continue
        for technician_id in visit["technician_ids"]:
            row = rows.get(technician_id)
            if row is None:
                continue
            row.visits += 1
            row.booked_minutes += visit["minutes"]
            if visit["status"] == "done":
                row.worked_minutes += visit.get("worked") or 0
    return list(rows.values())


def to_dict(rows: list[WorkloadRow]) -> dict:
    return {"technicians": [asdict(row) for row in rows]}


def render(rows: list[WorkloadRow]) -> str:
    return table(
        ["id", "technician", "open", "leading", "visits", "booked", "worked"],
        [
            [
                row.technician_id,
                row.name,
                row.open_orders,
                row.leading,
                row.visits,
                hours(row.booked_minutes),
                hours(row.worked_minutes),
            ]
            for row in rows
        ],
        right=frozenset({2, 3, 4, 5, 6}),
    )
