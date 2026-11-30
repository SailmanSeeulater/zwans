"""Open orders by building: how many, how urgent, how many with no one assigned, how many
overdue."""

from dataclasses import asdict, dataclass, field

from fixit.models import PRIORITIES, WorkOrder
from fixit.reports.tables import table
from fixit.services import sla


@dataclass
class BuildingRow:
    building_id: str
    name: str
    open_orders: int = 0
    by_priority: dict[str, int] = field(default_factory=lambda: dict.fromkeys(PRIORITIES, 0))
    unassigned: int = 0
    overdue: int = 0


def open_by_building(fx) -> list[BuildingRow]:
    now = fx.clock()
    rows = {
        building["id"]: BuildingRow(building["id"], building["name"])
        for building in fx.store.rows("buildings")
    }
    for record in fx.store.rows("orders"):
        order = WorkOrder.from_row(record)
        row = rows.get(order.building_id)
        if row is None or not order.is_open:
            continue
        row.open_orders += 1
        row.by_priority[order.priority] += 1
        if order.assignee is None:
            row.unassigned += 1
        if sla.is_overdue(order, now):
            row.overdue += 1
    return list(rows.values())


def to_dict(rows: list[BuildingRow]) -> dict:
    return {"buildings": [asdict(row) for row in rows]}


def render(rows: list[BuildingRow]) -> str:
    return table(
        ["id", "building", "open", *PRIORITIES, "unassigned", "overdue"],
        [
            [
                row.building_id,
                row.name,
                row.open_orders,
                *(row.by_priority[priority] for priority in PRIORITIES),
                row.unassigned,
                row.overdue,
            ]
            for row in rows
        ],
        frozenset(range(2, 4 + len(PRIORITIES))),
    )
