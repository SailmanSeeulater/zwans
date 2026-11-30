"""Sites: the places inspectors go to."""

from fieldbook import ids
from fieldbook.models import Site
from fieldbook.services import cascade
from fieldbook.services.base import Service
from fieldbook.text import clean_tags, fold, require

EDITABLE = ("name", "address", "region", "notes")


class SiteService(Service):
    table = "sites"

    def create(
        self,
        name: str,
        address: str = "",
        region: str = "",
        tags=None,
        notes: str = "",
    ) -> Site:
        row = {
            "id": ids.next_id(self.store.keys("sites"), "sites"),
            "name": self.checked(require, name, "A site's name"),
            "address": str(address or "").strip(),
            "region": str(region or "").strip(),
            "tags": self.checked(clean_tags, tags),
            "notes": str(notes or ""),
            "created_at": self.clock(),
            "open_findings": 0,
            "last_inspected": None,
        }
        self.store.put("sites", row)
        self.emit("site.added", row)
        return Site.from_row(row)

    def get(self, site_id: str) -> Site:
        return Site.from_row(self.row(site_id))

    def exists(self, site_id: str) -> bool:
        return self.store.has("sites", site_id)

    def all(self, region: str | None = None, tag: str | None = None) -> list[Site]:
        sites = [Site.from_row(row) for row in self.store.rows("sites")]
        if region is not None:
            sites = [site for site in sites if fold(site.region) == fold(region)]
        if tag is not None:
            sites = [site for site in sites if tag in site.tags]
        return sites

    def update(self, site_id: str, **changes) -> Site:
        row = self.row(site_id)
        changed = []
        for key, value in changes.items():
            if key not in EDITABLE:
                raise TypeError(f"Can't change a site's {key}")
            if value is None:
                continue
            value = str(value).strip() if key != "notes" else str(value)
            if key == "name":
                value = self.checked(require, value, "A site's name")
            if row.get(key) != value:
                row[key] = value
                changed.append(key)
        if changed:
            self.store.put("sites", row)
            self.emit("site.changed", row, changed=changed)
        return Site.from_row(row)

    def remove(self, site_id: str) -> None:
        self.row(site_id)
        cascade.remove_site(self.store, self.bus, site_id)

    def regions(self) -> list[str]:
        return sorted({row["region"] for row in self.store.rows("sites") if row["region"]})
