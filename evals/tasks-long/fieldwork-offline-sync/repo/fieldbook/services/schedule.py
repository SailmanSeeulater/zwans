"""What's coming up: planned inspections by date, and the ones that are overdue."""

from dataclasses import dataclass

from fieldbook.clock import add_days, days_between
from fieldbook.models import Inspection
from fieldbook.store import Store


@dataclass(frozen=True)
class DueItem:
    inspection: Inspection
    site_name: str
    days_late: int


def planned(store: Store) -> list[dict]:
    return [row for row in store.rows("inspections") if row["status"] == "planned"]


def due(
    store: Store, on: str, inspector_id: str | None = None, within_days: int = 0
) -> list[DueItem]:
    """Planned inspections scheduled on or before `on` + `within_days`, earliest first."""
    limit = add_days(on, within_days)
    items = []
    for row in planned(store):
        if not row.get("scheduled") or row["scheduled"] > limit:
            continue
        if inspector_id is not None and row.get("inspector_id") != inspector_id:
            continue
        site = store.get("sites", row["site_id"]) or {"name": "?"}
        late = max(0, days_between(row["scheduled"], on))
        items.append(DueItem(Inspection.from_row(row), site["name"], late))
    items.sort(key=lambda item: (item.inspection.scheduled, item.inspection.id))
    return items


def overdue(store: Store, on: str, grace_days: int = 0) -> list[DueItem]:
    return [item for item in due(store, on) if item.days_late > grace_days]


def unassigned(store: Store) -> list[Inspection]:
    return [Inspection.from_row(row) for row in planned(store) if not row.get("inspector_id")]
