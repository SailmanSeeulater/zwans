"""The full-text search index over sites, assets and findings, kept in memory.

It is built when a file is opened and kept current from the event bus. An asset is also
found by its site's name, so renaming a site re-indexes the site's assets.
"""

from dataclasses import dataclass

from fieldbook import ids
from fieldbook.events import Bus, Event
from fieldbook.index.tokens import asset_words, finding_words, matches, site_words
from fieldbook.store import Store
from fieldbook.text import words

ORDER = {"site": 0, "asset": 1, "finding": 2}


@dataclass(frozen=True)
class SearchHit:
    kind: str
    id: str
    label: str


class SearchIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.documents: dict[tuple[str, str], set[str]] = {}
        self.labels: dict[tuple[str, str], str] = {}

    def attach(self, bus: Bus) -> None:
        bus.subscribe("site.*", self._on_site)
        bus.subscribe("asset.*", self._on_asset)
        bus.subscribe("finding.*", self._on_finding)

    def rebuild(self) -> None:
        self.documents = {}
        self.labels = {}
        for row in self.store.rows("sites"):
            self._index_site(row)
        for row in self.store.rows("assets"):
            self._index_asset(row)
        for row in self.store.rows("findings"):
            self._index_finding(row)

    def _index_site(self, row: dict) -> None:
        self.documents[("site", row["id"])] = site_words(row)
        self.labels[("site", row["id"])] = row["name"]

    def _index_asset(self, row: dict) -> None:
        site = self.store.get("sites", row["site_id"])
        self.documents[("asset", row["id"])] = asset_words(row, site["name"] if site else "")
        self.labels[("asset", row["id"])] = row["name"]

    def _index_finding(self, row: dict) -> None:
        self.documents[("finding", row["id"])] = finding_words(row)
        self.labels[("finding", row["id"])] = row["title"]

    def _drop(self, kind: str, record_id: str) -> None:
        self.documents.pop((kind, record_id), None)
        self.labels.pop((kind, record_id), None)

    def _on_site(self, event: Event) -> None:
        if event.action == "removed":
            self._drop("site", event.payload["id"])
            return
        self._index_site(event.payload)
        if "name" in event.payload.get("changed", []):
            for asset in self.store.find("assets", site_id=event.payload["id"]):
                self._index_asset(asset)

    def _on_asset(self, event: Event) -> None:
        if event.action == "removed":
            self._drop("asset", event.payload["id"])
        else:
            self._index_asset(event.payload)

    def _on_finding(self, event: Event) -> None:
        if event.action == "removed":
            self._drop("finding", event.payload["id"])
        else:
            self._index_finding(event.payload)

    def search(self, text: str, kinds: tuple[str, ...] = ("site", "asset", "finding")):
        query = words(text)
        hits = [
            SearchHit(kind, record_id, self.labels[(kind, record_id)])
            for (kind, record_id), document in self.documents.items()
            if kind in kinds and matches(query, document)
        ]
        hits.sort(key=lambda hit: (ORDER[hit.kind], ids.sort_key(hit.id)))
        return hits

    def snapshot(self) -> dict:
        return {key: sorted(value) for key, value in self.documents.items()}
