"""Technicians: who they are, what they can fix and when they work.

Technicians are never deleted; they are deactivated when they leave, which also takes
them off their open orders (see OrderService.release_technician).
"""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.hours import parse_hours
from fixit.models import CATEGORIES, Technician
from fixit.payloads import technician_payload
from fixit.services.base import Service
from fixit.text import clean


def check_skills(skills) -> list[str]:
    result = []
    for skill in skills:
        skill = clean(skill).lower()
        if skill not in CATEGORIES:
            raise ValidationError(f"{skill!r} is not a skill (one of {', '.join(CATEGORIES)}).")
        if skill not in result:
            result.append(skill)
    return result


class TechnicianService(Service):
    def create(
        self, name: str, email: str = "", phone: str = "", skills=(), hours=None
    ) -> Technician:
        name = clean(name)
        if not name:
            raise ValidationError("A technician needs a name.")
        now = self.clock()
        technician = Technician(
            id=ids.next_id(self.store, "technicians"),
            name=name,
            email=clean(email).lower(),
            phone=clean(phone),
            skills=check_skills(skills),
            hours=parse_hours(hours),
            created_at=now,
            updated_at=now,
        )
        self.store.put("technicians", technician.to_row())
        self.publish(
            "technician.created", {"technician": technician_payload(technician)}, [technician.id]
        )
        return technician

    def get(self, technician_id: str) -> Technician:
        row = self.store.get("technicians", technician_id)
        if row is None:
            raise NotFound("technician", technician_id)
        return Technician.from_row(row)

    def find(self, name_or_id: str) -> Technician:
        """By id, or else by name ignoring case."""
        row = self.store.get("technicians", name_or_id)
        if row is not None:
            return Technician.from_row(row)
        wanted = clean(name_or_id).lower()
        for row in self.store.rows("technicians"):
            if row["name"].lower() == wanted:
                return Technician.from_row(row)
        raise NotFound("technician", name_or_id)

    def all(self, include_inactive: bool = False) -> list[Technician]:
        technicians = [Technician.from_row(row) for row in self.store.rows("technicians")]
        return [t for t in technicians if include_inactive or t.active]

    def active(self, technician_id: str) -> Technician:
        technician = self.get(technician_id)
        if not technician.active:
            raise ValidationError(f"{technician.name} ({technician.id}) is no longer active.")
        return technician

    def update(self, technician_id: str, **changes) -> Technician:
        technician = self.get(technician_id)
        changed = []
        if changes.get("name") is not None:
            name = clean(changes["name"])
            if not name:
                raise ValidationError("A technician needs a name.")
            if name != technician.name:
                technician.name = name
                changed.append("name")
        for key in ("email", "phone"):
            if changes.get(key) is not None:
                value = clean(changes[key])
                value = value.lower() if key == "email" else value
                if value != getattr(technician, key):
                    setattr(technician, key, value)
                    changed.append(key)
        if changes.get("skills") is not None:
            skills = check_skills(changes["skills"])
            if skills != technician.skills:
                technician.skills = skills
                changed.append("skills")
        if "hours" in changes:
            hours = parse_hours(changes["hours"])
            if hours != technician.hours:
                technician.hours = hours
                changed.append("hours")
        if not changed:
            return technician
        technician.updated_at = self.clock()
        self.store.put("technicians", technician.to_row())
        self.publish(
            "technician.updated",
            {"technician": technician_payload(technician), "changed": changed},
            [technician.id],
        )
        return technician

    def deactivate(self, technician_id: str) -> Technician:
        technician = self.get(technician_id)
        if not technician.active:
            return technician
        technician.active = False
        technician.updated_at = self.clock()
        self.store.put("technicians", technician.to_row())
        self.publish(
            "technician.deactivated", {"technician": technician_payload(technician)}, [technician.id]
        )
        return technician

    def reactivate(self, technician_id: str) -> Technician:
        technician = self.get(technician_id)
        if technician.active:
            return technician
        technician.active = True
        technician.updated_at = self.clock()
        self.store.put("technicians", technician.to_row())
        self.publish(
            "technician.updated",
            {"technician": technician_payload(technician), "changed": ["active"]},
            [technician.id],
        )
        return technician
