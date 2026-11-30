"""Inspections: one visit to a site (or one asset at it) following a template.

An inspection is `planned` until it is completed (`done`) or `cancelled`. Answers can be
given at any time, also after completing, to correct a mistake. The score is worked out by
the scoring service from the answers.
"""

from fieldbook import ids
from fieldbook.clock import check_date, today
from fieldbook.errors import NotFound, ValidationError
from fieldbook.models import Inspection, Template
from fieldbook.services import cascade
from fieldbook.services.answers import clean_answer
from fieldbook.services.base import Service

EVENTS = {
    "done": "inspection.completed",
    "planned": "inspection.reopened",
    "cancelled": "inspection.cancelled",
}

class InspectionService(Service):
    table = "inspections"

    def _inspector(self, inspector_id: str | None) -> str | None:
        if inspector_id is None:
            return None
        row = self.store.get("inspectors", inspector_id)
        if row is None:
            raise NotFound("inspector", inspector_id)
        if not row.get("active", True):
            raise ValidationError(f"Inspector {inspector_id} is no longer active.")
        return inspector_id

    def schedule(
        self,
        site_id: str,
        template_id: str,
        asset_id: str | None = None,
        inspector_id: str | None = None,
        scheduled: str | None = None,
    ) -> Inspection:
        if not self.store.has("sites", site_id):
            raise NotFound("site", site_id)
        if not self.store.has("templates", template_id):
            raise NotFound("template", template_id)
        if asset_id is not None:
            asset = self.row(asset_id, "assets")
            if asset["site_id"] != site_id:
                raise ValidationError(f"Asset {asset_id} is not at site {site_id}.")
        if inspector_id is None:
            inspector_id = self.store.settings.get("default_inspector")
            if inspector_id is not None and not self.store.has("inspectors", inspector_id):
                inspector_id = None
        row = {
            "id": ids.next_id(self.store.keys("inspections"), "inspections"),
            "site_id": site_id,
            "asset_id": asset_id,
            "template_id": template_id,
            "inspector_id": self._inspector(inspector_id),
            "scheduled": self.checked(check_date, scheduled, "The scheduled date"),
            "status": "planned",
            "answers": {},
            "completed_on": None,
            "created_at": self.clock(),
            "score": None,
        }
        self.store.put("inspections", row)
        self.emit("inspection.added", row)
        return Inspection.from_row(row)

    def get(self, inspection_id: str) -> Inspection:
        return Inspection.from_row(self.row(inspection_id))

    def template_of(self, inspection_id: str) -> Template:
        row = self.row(inspection_id)
        return Template.from_row(self.row(row["template_id"], "templates"))

    def all(
        self,
        site_id: str | None = None,
        status: str | None = None,
        inspector_id: str | None = None,
        asset_id: str | None = None,
    ) -> list[Inspection]:
        rows = self.store.rows("inspections")
        for key, value in (
            ("site_id", site_id),
            ("status", status),
            ("inspector_id", inspector_id),
            ("asset_id", asset_id),
        ):
            if value is not None:
                rows = [row for row in rows if row.get(key) == value]
        return [Inspection.from_row(row) for row in rows]

    def answer(self, inspection_id: str, answers: dict) -> Inspection:
        row = self.row(inspection_id)
        if row["status"] == "cancelled":
            raise ValidationError(f"Inspection {inspection_id} was cancelled.")
        template = Template.from_row(self.row(row["template_id"], "templates"))
        changed = []
        for key, value in answers.items():
            question = template.question(key)
            if question is None:
                raise ValidationError(f"Template {template.id} has no question {key!r}.")
            value = self.checked(clean_answer, question, value)
            if value is None:
                if key in row["answers"]:
                    del row["answers"][key]
                    changed.append(key)
            elif row["answers"].get(key) != value:
                row["answers"][key] = value
                changed.append(key)
        if changed:
            self.store.put("inspections", row)
            self.emit("inspection.answered", row, changed=changed)
        return Inspection.from_row(row)

    def _set_status(self, row: dict, status: str, completed_on: str | None) -> Inspection:
        row["status"] = status
        row["completed_on"] = completed_on
        self.store.put("inspections", row)
        self.emit(EVENTS[status], row)
        return Inspection.from_row(row)

    def complete(self, inspection_id: str, on: str | None = None) -> Inspection:
        row = self.row(inspection_id)
        if row["status"] != "planned":
            raise ValidationError(f"Inspection {inspection_id} is {row['status']}.")
        day = self.checked(check_date, on, "The completion date") or today(self.clock)
        return self._set_status(row, "done", day)

    def reopen(self, inspection_id: str) -> Inspection:
        row = self.row(inspection_id)
        if row["status"] == "planned":
            raise ValidationError(f"Inspection {inspection_id} is already planned.")
        return self._set_status(row, "planned", None)

    def cancel(self, inspection_id: str) -> Inspection:
        row = self.row(inspection_id)
        if row["status"] != "planned":
            raise ValidationError(f"Inspection {inspection_id} is {row['status']}.")
        return self._set_status(row, "cancelled", None)

    def assign(self, inspection_id: str, inspector_id: str | None) -> Inspection:
        row = self.row(inspection_id)
        inspector_id = self._inspector(inspector_id)
        if row.get("inspector_id") != inspector_id:
            row["inspector_id"] = inspector_id
            self.store.put("inspections", row)
            self.emit("inspection.changed", row, changed=["inspector_id"])
        return Inspection.from_row(row)

    def reschedule(self, inspection_id: str, scheduled: str | None) -> Inspection:
        row = self.row(inspection_id)
        day = self.checked(check_date, scheduled, "The scheduled date")
        if row.get("scheduled") != day:
            row["scheduled"] = day
            self.store.put("inspections", row)
            self.emit("inspection.changed", row, changed=["scheduled"])
        return Inspection.from_row(row)

    def remove(self, inspection_id: str) -> None:
        self.row(inspection_id)
        cascade.remove_inspection(self.store, self.bus, inspection_id)
