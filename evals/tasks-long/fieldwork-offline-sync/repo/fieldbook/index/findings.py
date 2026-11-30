"""Open findings by site and severity, kept in memory for the dashboard and `finding list`.

Built when a file is opened and kept current from the event bus.
"""

from collections import defaultdict

from fieldbook import ids
from fieldbook.events import Bus, Event
from fieldbook.models import SEVERITIES
from fieldbook.store import Store


class OpenFindingsIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.by_site: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self._where: dict[str, tuple[str, str]] = {}

    def attach(self, bus: Bus) -> None:
        bus.subscribe("finding.*", self._on_finding)

    def rebuild(self) -> None:
        self.by_site = defaultdict(lambda: defaultdict(set))
        self._where = {}
        for row in self.store.rows("findings"):
            if row["status"] == "open":
                self._add(row)

    def _add(self, row: dict) -> None:
        self._remove(row["id"])
        self.by_site[row["site_id"]][row["severity"]].add(row["id"])
        self._where[row["id"]] = (row["site_id"], row["severity"])

    def _remove(self, finding_id: str) -> None:
        where = self._where.pop(finding_id, None)
        if where is None:
            return
        site_id, severity = where
        self.by_site[site_id][severity].discard(finding_id)

    def _on_finding(self, event: Event) -> None:
        row = event.payload
        if event.action == "removed" or row.get("status") != "open":
            self._remove(row["id"])
        else:
            self._add(row)

    def ids(self, site_id: str | None = None, severity: str | None = None) -> list[str]:
        found: set[str] = set()
        sites = [site_id] if site_id is not None else list(self.by_site)
        for site in sites:
            for level, members in self.by_site.get(site, {}).items():
                if severity is None or level == severity:
                    found |= members
        return sorted(found, key=ids.sort_key)

    def counts(self, site_id: str | None = None) -> dict[str, int]:
        counts = {level: 0 for level in SEVERITIES}
        for finding_id in self.ids(site_id):
            counts[self._where[finding_id][1]] += 1
        return counts

    def snapshot(self) -> list[str]:
        return sorted(self._where, key=ids.sort_key)
