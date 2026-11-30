"""Importing subscribers from CSV.

Columns: `email` (required), `name`, `tags` (several separated by ";") and
`field:<name>` for custom fields. The first row names the columns.

- A row whose address is already on the list (in any status, compared ignoring case)
  updates that subscriber: a non-empty name replaces theirs, fields are merged, tags are
  added. Their status doesn't change. Such a row counts as "updated".
- Any other row adds an active subscriber with the source "import"; imported people are
  taken as having agreed already, even on a double opt-in list, and get no confirmation
  email and no autoresponders. An address repeated later in the file updates the
  subscriber its first row added.
- A row without a valid address is skipped and reported with its line number.

The whole file is one undo step, and posts an "import.finished" notice. If the new
addresses wouldn't fit the account's subscriber limit, nothing is imported.
"""

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from mailroom import emails, ids
from mailroom.errors import ImportProblem
from mailroom.models import Subscriber
from mailroom.services.subscribers import clean_fields, clean_tags


@dataclass
class ImportResult:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    skipped: list[tuple[int, str]] = field(default_factory=list)

    def summary(self) -> str:
        return f"{len(self.added)} added, {len(self.updated)} updated, {len(self.skipped)} skipped"


def read_rows(text: str) -> list[tuple[int, dict]]:
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ImportProblem(1, "the file is empty")
    columns = [name.strip().lower() for name in reader.fieldnames]
    if "email" not in columns:
        raise ImportProblem(1, "there is no email column")
    reader.fieldnames = columns
    rows = []
    for row in reader:
        cleaned = {key: (value or "").strip() for key, value in row.items() if key}
        rows.append((reader.line_num, cleaned))
    return rows


def row_fields(row: dict) -> dict:
    return {
        key.partition(":")[2]: value
        for key, value in row.items()
        if key.startswith("field:") and value
    }


def row_tags(row: dict) -> list[str]:
    return [tag for tag in row.get("tags", "").split(";") if tag.strip()]


def import_text(room, list_id: str, text: str) -> ImportResult:
    mailing_list = room.lists.get(list_id)
    rows = read_rows(text)
    result = ImportResult()
    fresh = {
        emails.key(row.get("email", ""))
        for _, row in rows
        if emails.is_valid(row.get("email", ""))
        and room.index.on_list(list_id, row.get("email", "")) is None
    }
    with (
        room.operation("import"),
        room.quotas.adding_subscribers(mailing_list.account_id, len(fresh)),
    ):
        now = room.clock()
        for line, row in rows:
            address = row.get("email", "")
            if not emails.is_valid(address):
                result.skipped.append((line, f"{address!r} is not an email address"))
                continue
            existing_id = room.index.on_list(list_id, address)
            if existing_id is not None:
                subscriber = Subscriber.from_row(room.store.get("subscribers", existing_id))
                if row.get("name"):
                    subscriber.name = row["name"]
                subscriber.fields = clean_fields({**subscriber.fields, **row_fields(row)})
                subscriber.tags = clean_tags(subscriber.tags + row_tags(row))
                room.store.put("subscribers", subscriber.to_row())
                if existing_id not in result.added and existing_id not in result.updated:
                    result.updated.append(existing_id)
                continue
            subscriber = Subscriber(
                id=ids.next_id(room.store, "subscribers"),
                account_id=mailing_list.account_id,
                list_id=list_id,
                email=emails.clean(address),
                name=row.get("name", ""),
                fields=clean_fields(row_fields(row)),
                tags=clean_tags(row_tags(row)),
                status="active",
                source="import",
                created_at=now,
                confirmed_at=now,
            )
            room.store.put("subscribers", subscriber.to_row())
            result.added.append(subscriber.id)
        room.notices.post(
            mailing_list.account_id,
            "import.finished",
            {
                "list": list_id,
                "added": len(result.added),
                "updated": len(result.updated),
                "skipped": len(result.skipped),
            },
        )
    return result


def import_csv(room, list_id: str, path: str | Path) -> ImportResult:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ImportProblem(0, f"can't read {path}: {exc}") from None
    return import_text(room, list_id, text)
