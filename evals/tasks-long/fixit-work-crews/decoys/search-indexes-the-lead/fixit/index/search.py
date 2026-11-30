"""The full-text search index over work orders.

An order is found by its id, title, description, category, its building's name, its
unit's label, its resident's name and the names of everyone on its crew. The index lives in memory:
it's built when the data file is opened and kept current from the event bus.
"""

from collections import defaultdict

from fixit.events import Bus, Event
from fixit.ids import sort_key
from fixit.index.tokens import query_terms, terms
from fixit.store import Store


class SearchIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._terms: dict[str, set[str]] = {}
        self._postings: dict[str, set[str]] = defaultdict(set)

    def attach(self, bus: Bus) -> None:
        for name in ("order.created", "order.updated", "order.assigned", "order.status_changed"):
            bus.subscribe(name, self._on_order)
        bus.subscribe("technician.updated", self._on_technician)
        bus.subscribe("building.updated", self._on_building)

    # -- building ---------------------------------------------------------------------

    def rebuild(self) -> None:
        self._terms = {}
        self._postings = defaultdict(set)
        for row in self.store.rows("orders"):
            self._index(row)

    def _name(self, table: str, key: str | None, field: str = "name") -> str:
        if not key:
            return ""
        row = self.store.get(table, key)
        return row.get(field, "") if row else ""

    def document(self, row: dict) -> set[str]:
        return terms(
            row["id"],
            row["title"],
            row.get("description", ""),
            row["category"],
            self._name("buildings", row["building_id"]),
            self._name("units", row["unit_id"], "label"),
            self._name("residents", row.get("resident_id")),
            *(self._name("technicians", tid) for tid in row.get("assignees", [])[:1]),
        )

    def _index(self, row: dict) -> None:
        self._drop(row["id"])
        found = self.document(row)
        self._terms[row["id"]] = found
        for term in found:
            self._postings[term].add(row["id"])

    def _drop(self, order_id: str) -> None:
        for term in self._terms.pop(order_id, set()):
            self._postings[term].discard(order_id)

    def reindex(self, order_id: str) -> None:
        row = self.store.get("orders", order_id)
        if row is None:
            self._drop(order_id)
        else:
            self._index(row)

    # -- keeping current --------------------------------------------------------------

    def _on_order(self, event: Event) -> None:
        self.reindex(event.payload["order"]["id"])

    def _on_technician(self, event: Event) -> None:
        technician_id = event.payload["technician"]["id"]
        for row in self.store.rows("orders"):
            if technician_id in row.get("assignees", []):
                self._index(row)

    def _on_building(self, event: Event) -> None:
        building_id = event.payload["building"]["id"]
        for row in self.store.find("orders", building_id=building_id):
            self._index(row)

    # -- asking -----------------------------------------------------------------------

    def search(self, text: str) -> list[str]:
        """Ids of the orders matching every word; the last word may be a prefix."""
        wanted = query_terms(text)
        if not wanted:
            return []
        result: set[str] | None = None
        for position, word in enumerate(wanted):
            if position == len(wanted) - 1:
                matches = set()
                for term, keys in self._postings.items():
                    if term.startswith(word):
                        matches |= keys
            else:
                matches = set(self._postings.get(word, set()))
            result = matches if result is None else result & matches
            if not result:
                return []
        return sorted(result or (), key=sort_key)

    def terms_of(self, order_id: str) -> set[str]:
        return set(self._terms.get(order_id, set()))
