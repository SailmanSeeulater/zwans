"""Record ids: a short prefix naming the table, a number and, for records made since
version 3, a dot and the replica that made them ("s12", "f3.tab2", "i40.main").

A new id's number is one past the highest number used in its table, counting deleted ids
too, so no replica ever hands out the same id twice.
"""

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

_ID = re.compile(r"^([a-z]+)(\d+)(?:\.([a-z][a-z0-9]{0,11}))?$")


def split(record_id: str) -> tuple[str, int]:
    match = _ID.match(record_id)
    if not match:
        return record_id, 0
    return match.group(1), int(match.group(2))


def suffix(record_id: str) -> str:
    match = _ID.match(record_id)
    return (match.group(3) or "") if match else ""


def sort_key(record_id: str) -> tuple[str, int, str, str]:
    """By prefix, then number, then ids without a replica first, then by replica."""
    prefix, number = split(record_id)
    return prefix, number, suffix(record_id), record_id


def table_of(record_id: str) -> str | None:
    match = _ID.match(record_id)
    if not match:
        return None
    for table, known in PREFIXES.items():
        if known == match.group(1):
            return table
    return None


def check(record_id: str, table: str) -> str:
    """`record_id` if it looks like an id of `table`, else a ValidationError."""
    text = str(record_id).strip()
    match = _ID.match(text)
    if not match or match.group(1) != PREFIXES[table]:
        raise ValidationError(f"{record_id!r} is not a {KINDS[table]} id.")
    return text


def highest_number(store, table: str) -> int:
    used = [*store.keys(table), *store.tombstones[table]]
    return max((split(key)[1] for key in used), default=0)


def make_id(table: str, number: int, replica: str) -> str:
    return f"{PREFIXES[table]}{number}.{replica}"


def next_id(store, table: str) -> str:
    return make_id(table, highest_number(store, table) + 1, store.replica)
