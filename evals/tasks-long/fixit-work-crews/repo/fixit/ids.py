"""Record ids: a short prefix naming the table, then a number ("wo12", "t3", "v40")."""

import re

PREFIXES = {
    "buildings": "b",
    "units": "u",
    "residents": "r",
    "technicians": "t",
    "vendors": "vn",
    "orders": "wo",
    "visits": "v",
    "parts": "p",
    "log": "lg",
    "notices": "nt",
    "subscriptions": "wh",
    "outbox": "ob",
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


def next_id(store, table: str) -> str:
    prefix = PREFIXES[table]
    highest = max((split(key)[1] for key in store.keys(table)), default=0)
    return f"{prefix}{highest + 1}"
