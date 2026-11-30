"""Figures worked out from other records, kept on the records for quick reading.

- an inspection's `score`, from its answers and its template;
- a site's `open_findings`, the number of its findings that are open;
- a site's `last_inspected`, the latest `completed_on` of its done inspections.

The service listens to the bus and updates them in the same step as the change that moved
them. `recompute_all` works them all out again from scratch, which opening a file does.
"""

from fieldbook.events import Bus, Event
from fieldbook.models import Template
from fieldbook.services.answers import score
from fieldbook.store import Store


def site_figures(store: Store, site_id: str) -> tuple[int, str | None]:
    open_count = sum(1 for row in store.find("findings", site_id=site_id, status="open"))
    days = [
        row["completed_on"]
        for row in store.find("inspections", site_id=site_id, status="done")
        if row.get("completed_on")
    ]
    return open_count, max(days) if days else None


def inspection_score(store: Store, row: dict) -> int | None:
    template = store.get("templates", row["template_id"])
    if template is None:
        return None
    return score(Template.from_row(template).questions, row.get("answers", {}))


class Scoring:
    def __init__(self, store: Store) -> None:
        self.store = store

    def attach(self, bus: Bus) -> None:
        bus.subscribe("inspection.*", self._on_inspection)
        bus.subscribe("finding.*", self._on_finding)
        bus.subscribe("template.changed", self._on_template)

    def _refresh_site(self, site_id: str) -> None:
        row = self.store.get("sites", site_id)
        if row is None:
            return
        open_count, last = site_figures(self.store, site_id)
        if row.get("open_findings") != open_count or row.get("last_inspected") != last:
            row["open_findings"] = open_count
            row["last_inspected"] = last
            self.store.put("sites", row)

    def _refresh_inspection(self, inspection_id: str) -> None:
        row = self.store.get("inspections", inspection_id)
        if row is None:
            return
        value = inspection_score(self.store, row)
        if row.get("score") != value:
            row["score"] = value
            self.store.put("inspections", row)

    def _on_inspection(self, event: Event) -> None:
        if event.action != "removed":
            self._refresh_inspection(event.payload["id"])
        self._refresh_site(event.payload["site_id"])

    def _on_finding(self, event: Event) -> None:
        self._refresh_site(event.payload["site_id"])

    def _on_template(self, event: Event) -> None:
        for row in self.store.find("inspections", template_id=event.payload["id"]):
            self._refresh_inspection(row["id"])

    def recompute_all(self) -> None:
        """Work every figure out again, straight into the tables (not an undo step)."""
        tables = self.store.tables
        for key, row in tables["inspections"].items():
            row["score"] = inspection_score(self.store, row)
        for key, row in tables["sites"].items():
            row["open_findings"], row["last_inspected"] = site_figures(self.store, key)
