"""Changes to many records at once, written table by table in one go."""

from collections import defaultdict

from fieldbook import ids
from fieldbook.clock import check_date, today
from fieldbook.errors import NotFound
from fieldbook.services.base import Service
from fieldbook.services.findings import check_severity
from fieldbook.services.tags import taggable_table
from fieldbook.text import clean_tags


class BulkService(Service):
    def retag(self, record_ids, add=(), remove=()) -> list[str]:
        """Add and remove tags on every record named; returns the ids that changed."""
        add = self.checked(clean_tags, add)
        remove = self.checked(clean_tags, remove)
        by_table: dict[str, list[dict]] = defaultdict(list)
        for record_id in record_ids:
            table = taggable_table(record_id)
            row = self.store.get(table, record_id)
            if row is None:
                raise NotFound(ids.KINDS[table], record_id)
            tags = sorted((set(row.get("tags", [])) | set(add)) - set(remove))
            if tags != row.get("tags", []):
                row["tags"] = tags
                by_table[table].append(row)
        changed = []
        for table, rows in by_table.items():
            self.store.put_many(table, rows)
            for row in rows:
                self.emit(f"{ids.KINDS[table]}.changed", row, changed=["tags"])
                changed.append(row["id"])
        return sorted(changed, key=ids.sort_key)

    def close_findings(
        self, site_id: str | None = None, severity: str | None = None, on: str | None = None
    ) -> list[str]:
        """Close every open finding (at a site, of a severity); returns their ids."""
        if site_id is not None and not self.store.has("sites", site_id):
            raise NotFound("site", site_id)
        if severity is not None:
            severity = self.checked(check_severity, severity)
        day = self.checked(check_date, on, "The closing date") or today(self.clock)
        rows = []
        for row in self.store.find("findings", status="open"):
            if site_id is not None and row["site_id"] != site_id:
                continue
            if severity is not None and row["severity"] != severity:
                continue
            row["status"] = "closed"
            row["closed_on"] = day
            rows.append(row)
        self.store.put_many("findings", rows)
        for row in rows:
            self.emit("finding.closed", row)
        return [row["id"] for row in rows]
