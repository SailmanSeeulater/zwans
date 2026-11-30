"""Residents, who live in a unit and file requests."""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.models import Resident
from fixit.services.base import Service
from fixit.text import clean


class ResidentService(Service):
    def create(self, unit_id: str, name: str, email: str = "", phone: str = "") -> Resident:
        if not self.store.has("units", unit_id):
            raise NotFound("unit", unit_id)
        name = clean(name)
        if not name:
            raise ValidationError("A resident needs a name.")
        resident = Resident(
            id=ids.next_id(self.store, "residents"),
            unit_id=unit_id,
            name=name,
            email=clean(email).lower(),
            phone=clean(phone),
            created_at=self.clock(),
        )
        self.store.put("residents", resident.to_row())
        return resident

    def get(self, resident_id: str) -> Resident:
        row = self.store.get("residents", resident_id)
        if row is None:
            raise NotFound("resident", resident_id)
        return Resident.from_row(row)

    def all(self, unit_id: str | None = None) -> list[Resident]:
        rows = self.store.rows("residents")
        if unit_id is not None:
            rows = [row for row in rows if row["unit_id"] == unit_id]
        return [Resident.from_row(row) for row in rows]
