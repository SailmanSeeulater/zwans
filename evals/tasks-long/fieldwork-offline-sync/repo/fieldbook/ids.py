"""Record ids: a short prefix naming the table, then a number ("s12", "f3", "i40")."""

import re

from fieldbook.errors import ValidationError

PREFIXES = {
    "sites": "s",
    "assets": "a",
    "templates": "t",
    "inspections": "i",
    "findings": "f",
    "photos": "p",
    "inspectors": "u",
}

KINDS = {
    "sites": "site",
    "assets": "asset",
    "templates": "template",
    "inspections": "inspection",
    "findings": "finding",
    "photos": "photo",
    "inspectors": "inspector",
}

_ID = re.compile(r"^([a-z]+)(\d+)$")


def split(record_id: str) -> tuple[str, int]:
    match = _ID.match(record_id)
    if not match:
        return record_id, 0
    return match.group(1), int(match.group(2))


def sort_key(record_id: str) -> tuple[str, int, str]:
    prefix, number = split(record_id)
    return prefix, number, record_id


def table_of(record_id: str) -> str | None:
    prefix, _ = split(record_id)
    for table, known in PREFIXES.items():
        if known == prefix:
            return table
    return None


def check(record_id: str, table: str) -> str:
    """`record_id` if it looks like an id of `table`, else a ValidationError."""
    text = str(record_id).strip()
    match = _ID.match(text)
    if not match or match.group(1) != PREFIXES[table]:
        raise ValidationError(f"{record_id!r} is not a {KINDS[table]} id.")
    return text


def next_id(existing, table: str) -> str:
    """The id for a new record of `table`: one past the highest number in `existing`."""
    highest = max((split(key)[1] for key in existing), default=0)
    return f"{PREFIXES[table]}{highest + 1}"
