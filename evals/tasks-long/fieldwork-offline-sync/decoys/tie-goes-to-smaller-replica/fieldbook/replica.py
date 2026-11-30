"""What makes a data file a replica: its id, and what is synced.

Every change to a synced field carries a stamp, [counter, replica id]. Stamps are kept per
record in the store's `stamps`: {field: [n, replica]}, with each answer of an inspection as
a field of its own ("answers/valve") and the tags under "#tags" as {tag: [added, removed]},
the counters of the tag's latest add and removal (None for never).
"""

import re

from fieldbook.errors import SyncError

DEFAULT = "main"
REPLICA = re.compile(r"^[a-z][a-z0-9]{0,11}$")

# Figures fieldbook works out itself; they are never stamped or synced.
COMPUTED = {
    "sites": frozenset({"open_findings", "last_inspected"}),
    "inspections": frozenset({"score"}),
}
NOT_SYNCED = frozenset({"id"})
TAGS = "#tags"
ANSWER = "answers/"


def check_replica(name) -> str:
    if not isinstance(name, str) or not REPLICA.match(name):
        raise SyncError(
            f"{name!r} is not a replica id (1-12 lower case letters and digits, "
            "starting with a letter)."
        )
    return name


def synced_fields(table: str, row: dict) -> list[str]:
    skip = COMPUTED.get(table, frozenset()) | NOT_SYNCED
    return [key for key in row if key not in skip]


def newer(first, second) -> bool:
    """Is stamp `first` newer than stamp `second`? A missing stamp is older than any."""
    if second is None:
        return first is not None
    if first is None:
        return False
    return (first[0], second[1]) > (second[0], first[1])


def tag_present(counters) -> bool:
    added, removed = counters
    return added is not None and (removed is None or added >= removed)


def stamp_all(table: str, row: dict, stamp) -> dict:
    """Stamps for a record made in one go (or taken over from an old file)."""
    stamps: dict = {}
    for name in synced_fields(table, row):
        if name == "tags":
            stamps[TAGS] = {tag: [stamp[0], None] for tag in row.get("tags", [])}
        elif name == "answers":
            for key in row.get("answers", {}):
                stamps[ANSWER + key] = list(stamp)
        else:
            stamps[name] = list(stamp)
    return stamps


def synced_view(table: str, row: dict | None) -> dict | None:
    """A record as sync sees it: without the figures."""
    if row is None:
        return None
    skip = COMPUTED.get(table, frozenset())
    return {key: value for key, value in row.items() if key not in skip}
