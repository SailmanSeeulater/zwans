"""Importing candidates from CSV.

Columns (any order, all optional but `name` for new candidates): id, name, email, phone,
birth_date, address, salary_expectation, source, tags, job. `email` and `tags` may hold
several values separated by ";". A row updates the candidate its `id` names, or else the
active candidate who already has one of its email addresses, or else creates a candidate.
On an update, empty cells leave the field alone and tags are added to the ones there.
A `job` cell applies the candidate for that job unless they already applied.

The whole file is one operation, audited as `import:<file name>`: if any row is wrong,
nothing is imported and the error names the line.

Rows are written to the store in bulk rather than through the candidate service (which
would check every address against every candidate once per row); the importer does its
own checking and publishes the same events the services do.
"""

import csv
from dataclasses import dataclass
from pathlib import Path

from hirelane import ids
from hirelane.clock import check_date
from hirelane.errors import HirelaneError, ImportProblem
from hirelane.events import Event
from hirelane.services.candidates import check_emails, check_salary
from hirelane.text import clean_name, is_tag, normalize_tag, same_email, split_cell

COLUMNS = (
    "id",
    "name",
    "email",
    "phone",
    "birth_date",
    "address",
    "salary_expectation",
    "source",
    "tags",
    "job",
)


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    applied: int = 0

    def summary(self) -> str:
        return (
            f"{self.created} created, {self.updated} updated, {self.unchanged} unchanged, "
            f"{self.applied} applications"
        )


def import_candidates(hl, path: str | Path) -> ImportResult:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise HirelaneError(f"Can't read {path}: {exc}") from None
    with hl.acting_as(f"import:{path.name}"), hl.operation("import", "import"):
        result = Importer(hl).run(text.splitlines())
    hl.rebuild_indexes()
    return result


class Importer:
    def __init__(self, hl) -> None:
        self.hl = hl
        self.store = hl.store
        self.result = ImportResult()

    def run(self, lines: list[str]) -> ImportResult:
        reader = csv.DictReader(lines)
        unknown = [name for name in reader.fieldnames or () if name not in COLUMNS]
        if unknown:
            raise ImportProblem(1, f"unknown column {unknown[0]!r}")
        for line, row in enumerate(reader, start=2):
            cells = {key: (value or "").strip() for key, value in row.items() if key}
            try:
                self._row(cells)
            except ImportProblem:
                raise
            except HirelaneError as exc:
                raise ImportProblem(line, str(exc)) from None
        return self.result

    def _row(self, cells: dict[str, str]) -> None:
        existing = self._match(cells)
        values = self._values(cells)
        if existing is None:
            candidate_id = self._create(values)
        else:
            candidate_id = self._update(existing, values)
        if cells.get("job"):
            self._apply(candidate_id, cells["job"])

    def _match(self, cells: dict[str, str]) -> dict | None:
        if cells.get("id"):
            row = self.store.get("candidates", cells["id"])
            if row is None:
                raise HirelaneError(f"no candidate {cells['id']!r}")
            if row["status"] == "forgotten":
                raise HirelaneError(f"candidate {cells['id']} has been forgotten")
            return row
        for address in split_cell(cells.get("email", "")):
            for row in self.store.rows("candidates"):
                if row["status"] == "forgotten":
                    continue
                if any(same_email(address, known) for known in row["emails"]):
                    return row
        return None

    def _values(self, cells: dict[str, str]) -> dict:
        values: dict = {}
        if cells.get("name"):
            values["name"] = clean_name(cells["name"])
        if cells.get("email"):
            values["emails"] = check_emails(split_cell(cells["email"]))
        if cells.get("phone"):
            values["phone"] = cells["phone"]
        if cells.get("birth_date"):
            values["birth_date"] = check_date(cells["birth_date"])
        if cells.get("address"):
            values["address"] = cells["address"]
        if cells.get("salary_expectation"):
            try:
                amount = int(cells["salary_expectation"].replace(",", ""))
            except ValueError:
                raise HirelaneError(
                    f"{cells['salary_expectation']!r} is not a whole number"
                ) from None
            values["salary_expectation"] = check_salary(amount)
        if cells.get("source"):
            values["source"] = cells["source"].lower()
        tags = [normalize_tag(tag) for tag in split_cell(cells.get("tags", ""))]
        for tag in tags:
            if not is_tag(tag):
                raise HirelaneError(f"{tag!r} is not a tag")
        values["tags"] = tags
        return values

    def _create(self, values: dict) -> str:
        if not values.get("name"):
            raise HirelaneError("a new candidate needs a name")
        row = {
            "id": ids.next_id(self.store, "candidates"),
            "name": values["name"],
            "emails": values.get("emails", []),
            "phone": values.get("phone", ""),
            "birth_date": values.get("birth_date"),
            "address": values.get("address", ""),
            "salary_expectation": values.get("salary_expectation"),
            "source": values.get("source", "import"),
            "tags": sorted(set(values["tags"])),
            "status": "active",
            "created_at": self.hl.clock(),
        }
        self._check_addresses(row)
        self.store.put("candidates", row)
        self.hl.bus.publish(Event("candidate.created", row["id"], row["id"]))
        self.result.created += 1
        return row["id"]

    def _update(self, row: dict, values: dict) -> str:
        before = dict(row)
        tags = values.pop("tags")
        row.update(values)
        row["tags"] = sorted(set(row["tags"]) | set(tags))
        if row == before:
            self.result.unchanged += 1
            return row["id"]
        self._check_addresses(row)
        self.store.put("candidates", row)
        self.hl.bus.publish(Event("candidate.updated", row["id"], row["id"]))
        self.result.updated += 1
        return row["id"]

    def _check_addresses(self, row: dict) -> None:
        for other in self.store.rows("candidates"):
            if other["id"] == row["id"] or other["status"] == "forgotten":
                continue
            for address in row["emails"]:
                if any(same_email(address, known) for known in other["emails"]):
                    raise HirelaneError(f"{address} already belongs to {other['id']}")

    def _apply(self, candidate_id: str, job_id: str) -> None:
        if self.store.find("applications", candidate_id=candidate_id, job_id=job_id):
            return
        self.hl.applications_service.create(candidate_id, job_id)
        self.result.applied += 1
