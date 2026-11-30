"""Who is on what: technician id -> the ids of the orders whose crew they're on.

Built when the data file is opened and kept current from the order events, whose
payloads carry the order as it is after the change. `assignee:` queries and
`Fixit.technician_orders` go through it.
"""

from collections import defaultdict

from fixit.events import Bus, Event
from fixit.ids import sort_key
from fixit.store import Store

NOBODY = ""


class AssignmentIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._by_order: dict[str, list[str]] = {}
        self._by_technician: dict[str, set[str]] = defaultdict(set)

    def attach(self, bus: Bus) -> None:
        for name in ("order.created", "order.updated", "order.assigned", "order.status_changed"):
            bus.subscribe(name, self._on_order)

    def rebuild(self) -> None:
        self._by_order = {}
        self._by_technician = defaultdict(set)
        for row in self.store.rows("orders"):
            self._set(row["id"], row.get("assignees", []))

    def _set(self, order_id: str, crew: list[str]) -> None:
        for old in self._by_order.get(order_id, []):
            self._by_technician[old].discard(order_id)
        keys = list(crew) or [NOBODY]
        self._by_order[order_id] = keys
        for key in keys:
            self._by_technician[key].add(order_id)

    def _on_order(self, event: Event) -> None:
        order = event.payload["order"]
        self._set(order["id"], [order["assignee"]] if order.get("assignee") else [])

    def orders_of(self, technician_id: str) -> list[str]:
        return sorted(self._by_technician.get(technician_id, set()), key=sort_key)

    def unassigned(self) -> list[str]:
        return self.orders_of(NOBODY)
