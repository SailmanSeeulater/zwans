"""Buildings and the units in them."""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.models import Building, Unit
from fixit.services.base import Service
from fixit.text import clean, fold


class BuildingService(Service):
    def create(self, name: str, address: str = "", manager: str = "") -> Building:
        name = clean(name)
        if not name:
            raise ValidationError("A building needs a name.")
        if any(fold(row["name"]) == fold(name) for row in self.store.rows("buildings")):
            raise ValidationError(f"There is already a building called {name!r}.")
        building = Building(
            id=ids.next_id(self.store, "buildings"),
            name=name,
            address=clean(address),
            manager=clean(manager),
            created_at=self.clock(),
        )
        self.store.put("buildings", building.to_row())
        return building

    def get(self, building_id: str) -> Building:
        row = self.store.get("buildings", building_id)
        if row is None:
            raise NotFound("building", building_id)
        return Building.from_row(row)

    def all(self) -> list[Building]:
        return [Building.from_row(row) for row in self.store.rows("buildings")]

    def update(self, building_id: str, **changes) -> Building:
        building = self.get(building_id)
        for key in ("name", "address", "manager"):
            if key in changes and changes[key] is not None:
                setattr(building, key, clean(changes[key]))
        if not building.name:
            raise ValidationError("A building needs a name.")
        self.store.put("buildings", building.to_row())
        self.publish("building.updated", {"building": building.to_row()})
        return building

    # -- units ------------------------------------------------------------------------

    def add_unit(self, building_id: str, label: str, floor: int | None = None) -> Unit:
        self.get(building_id)
        label = clean(label)
        if not label:
            raise ValidationError("A unit needs a label.")
        if any(
            row["building_id"] == building_id and fold(row["label"]) == fold(label)
            for row in self.store.rows("units")
        ):
            raise ValidationError(f"Building {building_id} already has a unit {label!r}.")
        unit = Unit(
            id=ids.next_id(self.store, "units"), building_id=building_id, label=label, floor=floor
        )
        self.store.put("units", unit.to_row())
        return unit

    def unit(self, unit_id: str) -> Unit:
        row = self.store.get("units", unit_id)
        if row is None:
            raise NotFound("unit", unit_id)
        return Unit.from_row(row)

    def units(self, building_id: str | None = None) -> list[Unit]:
        rows = self.store.rows("units")
        if building_id is not None:
            self.get(building_id)
            rows = [row for row in rows if row["building_id"] == building_id]
        return [Unit.from_row(row) for row in rows]

    def where(self, unit_id: str) -> str:
        """ "Elm Court, 2A" for a unit."""
        unit = self.unit(unit_id)
        return f"{self.get(unit.building_id).name}, {unit.label}"
