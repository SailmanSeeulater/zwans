"""Findings: problems an inspection turned up, each with a severity, open until closed.

A finding belongs to an inspection and carries that inspection's site and asset, so lists
and reports by site don't have to go through the inspections.
"""

from fieldbook import ids
from fieldbook.clock import check_date, today
from fieldbook.errors import ValidationError
from fieldbook.models import SEVERITIES, Finding
from fieldbook.services import cascade
from fieldbook.services.base import Service
from fieldbook.text import clean_tags, require


def check_severity(severity: str) -> str:
    severity = str(severity).strip().lower()
    if severity not in SEVERITIES:
        raise ValueError(f"Severity is one of {', '.join(SEVERITIES)}, not {severity!r}")
    return severity


class FindingService(Service):
    table = "findings"

    def add(
        self,
        inspection_id: str,
        title: str,
        severity: str = "medium",
        due: str | None = None,
        tags=None,
        notes: str = "",
    ) -> Finding:
        inspection = self.row(inspection_id, "inspections")
        row = {
            "id": ids.next_id(self.store.keys("findings"), "findings"),
            "inspection_id": inspection_id,
            "site_id": inspection["site_id"],
            "asset_id": inspection.get("asset_id"),
            "title": self.checked(require, title, "A finding's title"),
            "severity": self.checked(check_severity, severity),
            "status": "open",
            "due": self.checked(check_date, due, "The due date"),
            "closed_on": None,
            "tags": self.checked(clean_tags, tags),
            "notes": str(notes or ""),
            "created_at": self.clock(),
        }
        self.store.put("findings", row)
        self.emit("finding.added", row)
        return Finding.from_row(row)

    def get(self, finding_id: str) -> Finding:
        return Finding.from_row(self.row(finding_id))

    def all(
        self,
        site_id: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        inspection_id: str | None = None,
    ) -> list[Finding]:
        rows = self.store.rows("findings")
        for key, value in (
            ("site_id", site_id),
            ("status", status),
            ("severity", severity),
            ("inspection_id", inspection_id),
        ):
            if value is not None:
                rows = [row for row in rows if row.get(key) == value]
        return [Finding.from_row(row) for row in rows]

    def update(self, finding_id: str, **changes) -> Finding:
        row = self.row(finding_id)
        changed = []
        for key, value in changes.items():
            if value is None:
                continue
            if key == "title":
                value = self.checked(require, value, "A finding's title")
            elif key == "severity":
                value = self.checked(check_severity, value)
            elif key == "due":
                value = self.checked(check_date, value, "The due date")
            elif key == "notes":
                value = str(value)
            else:
                raise TypeError(f"Can't change a finding's {key}")
            if row.get(key) != value:
                row[key] = value
                changed.append(key)
        if changed:
            self.store.put("findings", row)
            self.emit("finding.changed", row, changed=changed)
        return Finding.from_row(row)

    def close(self, finding_id: str, on: str | None = None) -> Finding:
        row = self.row(finding_id)
        if row["status"] == "closed":
            raise ValidationError(f"Finding {finding_id} is already closed.")
        row["status"] = "closed"
        row["closed_on"] = self.checked(check_date, on, "The closing date") or today(self.clock)
        self.store.put("findings", row)
        self.emit("finding.closed", row)
        return Finding.from_row(row)

    def reopen(self, finding_id: str) -> Finding:
        row = self.row(finding_id)
        if row["status"] == "open":
            raise ValidationError(f"Finding {finding_id} is already open.")
        row["status"] = "open"
        row["closed_on"] = None
        self.store.put("findings", row)
        self.emit("finding.reopened", row)
        return Finding.from_row(row)

    def remove(self, finding_id: str) -> None:
        self.row(finding_id)
        cascade.remove_finding(self.store, self.bus, finding_id)
