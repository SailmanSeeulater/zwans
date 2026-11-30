"""Inspectors: the people inspections are assigned to. They are deactivated, never removed."""

import re

from fieldbook import ids
from fieldbook.errors import ValidationError
from fieldbook.models import Inspector
from fieldbook.services.base import Service
from fieldbook.text import require

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class InspectorService(Service):
    table = "inspectors"

    def _check_email(self, email: str, own_id: str | None = None) -> str:
        email = str(email or "").strip()
        if not email:
            return ""
        if not EMAIL.match(email):
            raise ValidationError(f"{email} is not an email address.")
        for row in self.store.rows("inspectors"):
            if row["id"] != own_id and row.get("email", "").lower() == email.lower():
                raise ValidationError(f"{email} is already {row['name']}'s address.")
        return email

    def add(self, name: str, email: str = "") -> Inspector:
        row = {
            "id": ids.next_id(self.store.keys("inspectors"), "inspectors"),
            "name": self.checked(require, name, "An inspector's name"),
            "email": self._check_email(email),
            "active": True,
        }
        self.store.put("inspectors", row)
        self.emit("inspector.added", row)
        return Inspector.from_row(row)

    def get(self, inspector_id: str) -> Inspector:
        return Inspector.from_row(self.row(inspector_id))

    def all(self, active_only: bool = False) -> list[Inspector]:
        rows = self.store.rows("inspectors")
        if active_only:
            rows = [row for row in rows if row.get("active", True)]
        return [Inspector.from_row(row) for row in rows]

    def update(self, inspector_id: str, name: str | None = None, email: str | None = None):
        row = self.row(inspector_id)
        changed = []
        if name is not None:
            name = self.checked(require, name, "An inspector's name")
            if name != row["name"]:
                row["name"] = name
                changed.append("name")
        if email is not None:
            email = self._check_email(email, inspector_id)
            if email != row.get("email", ""):
                row["email"] = email
                changed.append("email")
        if changed:
            self.store.put("inspectors", row)
            self.emit("inspector.changed", row, changed=changed)
        return Inspector.from_row(row)

    def set_active(self, inspector_id: str, active: bool) -> Inspector:
        row = self.row(inspector_id)
        if row.get("active", True) != active:
            row["active"] = active
            self.store.put("inspectors", row)
            self.emit("inspector.changed", row, changed=["active"])
        return Inspector.from_row(row)

    def by_name(self, name: str) -> Inspector | None:
        for row in self.store.rows("inspectors"):
            if row["name"].lower() == name.strip().lower():
                return Inspector.from_row(row)
        return None
