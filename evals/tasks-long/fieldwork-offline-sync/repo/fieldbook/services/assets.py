"""Assets: the things at a site that get inspected (a boiler, a fire door, a crane)."""

from fieldbook import ids
from fieldbook.errors import NotFound, ValidationError
from fieldbook.models import Asset
from fieldbook.services import cascade
from fieldbook.services.base import Service
from fieldbook.text import clean_tags, fold, require

EDITABLE = ("name", "kind", "serial")


class AssetService(Service):
    table = "assets"

    def _check_serial(self, serial: str, own_id: str | None = None) -> None:
        if not serial:
            return
        for row in self.store.rows("assets"):
            if row["id"] != own_id and fold(row.get("serial", "")) == fold(serial):
                raise ValidationError(f"Serial {serial} is already used by {row['id']}.")

    def create(self, site_id: str, name: str, kind: str = "", serial: str = "", tags=None):
        if not self.store.has("sites", site_id):
            raise NotFound("site", site_id)
        serial = str(serial or "").strip()
        self._check_serial(serial)
        row = {
            "id": ids.next_id(self.store.keys("assets"), "assets"),
            "site_id": site_id,
            "name": self.checked(require, name, "An asset's name"),
            "kind": str(kind or "").strip(),
            "serial": serial,
            "tags": self.checked(clean_tags, tags),
            "created_at": self.clock(),
        }
        self.store.put("assets", row)
        self.emit("asset.added", row)
        return Asset.from_row(row)

    def get(self, asset_id: str) -> Asset:
        return Asset.from_row(self.row(asset_id))

    def all(self, site_id: str | None = None, kind: str | None = None) -> list[Asset]:
        rows = self.store.rows("assets")
        if site_id is not None:
            rows = [row for row in rows if row["site_id"] == site_id]
        if kind is not None:
            rows = [row for row in rows if fold(row.get("kind", "")) == fold(kind)]
        return [Asset.from_row(row) for row in rows]

    def by_serial(self, serial: str) -> Asset | None:
        for row in self.store.rows("assets"):
            if row.get("serial") and fold(row["serial"]) == fold(serial):
                return Asset.from_row(row)
        return None

    def update(self, asset_id: str, **changes) -> Asset:
        row = self.row(asset_id)
        changed = []
        for key, value in changes.items():
            if key not in EDITABLE:
                raise TypeError(f"Can't change an asset's {key}")
            if value is None:
                continue
            value = str(value).strip()
            if key == "name":
                value = self.checked(require, value, "An asset's name")
            if key == "serial":
                self._check_serial(value, asset_id)
            if row.get(key) != value:
                row[key] = value
                changed.append(key)
        if changed:
            self.store.put("assets", row)
            self.emit("asset.changed", row, changed=changed)
        return Asset.from_row(row)

    def remove(self, asset_id: str) -> None:
        self.row(asset_id)
        cascade.remove_asset(self.store, self.bus, asset_id)
