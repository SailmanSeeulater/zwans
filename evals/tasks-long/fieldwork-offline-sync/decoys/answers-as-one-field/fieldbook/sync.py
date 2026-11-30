"""Syncing two replicas: `sync(a, b)` leaves both holding the same synced data.

1. A record only one side has is copied over with its stamps.
2. A record either side deleted is deleted on both, whatever the stamps.
3. A record both have is merged field by field: the newer stamp wins (counter, then
   replica id). Answers are fields of their own; tags are merged tag by tag from the
   counters of their latest add and removal (the add wins a tie).
4. Records whose parent is gone are deleted on both.
5. Both counters become the larger one; figures and indexes are worked out again and both
   undo histories are cleared.
"""

import copy

from fieldbook.errors import SyncError
from fieldbook.replica import ANSWER, TAGS, newer, synced_view, tag_present
from fieldbook.store import TABLES, Store

# (child table, column, parent table): a child whose parent is gone goes too.
PARENTS = (
    ("assets", "site_id", "sites"),
    ("inspections", "site_id", "sites"),
    ("inspections", "asset_id", "assets"),
    ("inspections", "template_id", "templates"),
    ("findings", "inspection_id", "inspections"),
    ("photos", "finding_id", "findings"),
)


def _max(first, second):
    if first is None:
        return second
    if second is None:
        return first
    return max(first, second)


def merge_record(row_a: dict, stamps_a: dict, row_b: dict, stamps_b: dict):
    """The merged row and stamps of a record both replicas have."""
    row = copy.deepcopy(row_a)
    stamps: dict = {}
    plain = (set(stamps_a) | set(stamps_b)) - {TAGS}
    answers: dict = {}
    for name in sorted(plain):
        first, second = stamps_a.get(name), stamps_b.get(name)
        source, stamp = (row_b, second) if newer(second, first) else (row_a, first)
        stamps[name] = list(stamp)
        if name.startswith(ANSWER):
            value = source.get("answers", {}).get(name[len(ANSWER):])
            if value is not None:
                answers[name[len(ANSWER):]] = value
        else:
            row[name] = copy.deepcopy(source.get(name))
    if "answers" in row_a or "answers" in row_b:
        def latest(stamps):
            found = [tuple(s) for name, s in stamps.items() if name.startswith(ANSWER)]
            return max(found, default=(-1, ""))

        winner, winner_stamps = (
            (row_b, stamps_b) if latest(stamps_b) > latest(stamps_a) else (row_a, stamps_a)
        )
        row["answers"] = copy.deepcopy(winner.get("answers", {}))
        for name in [n for n in stamps if n.startswith(ANSWER)]:
            del stamps[name]
        stamps.update({n: list(s) for n, s in winner_stamps.items() if n.startswith(ANSWER)})
    tags_a, tags_b = stamps_a.get(TAGS), stamps_b.get(TAGS)
    if tags_a is not None or tags_b is not None:
        counters = {}
        for tag in sorted(set(tags_a or {}) | set(tags_b or {})):
            one = (tags_a or {}).get(tag, [None, None])
            other = (tags_b or {}).get(tag, [None, None])
            counters[tag] = [_max(one[0], other[0]), _max(one[1], other[1])]
        stamps[TAGS] = counters
        row["tags"] = sorted(tag for tag, pair in counters.items() if tag_present(pair))
    return row, stamps


def _snapshot(store: Store) -> dict:
    return {
        (table, key): synced_view(table, row)
        for table in TABLES
        for key, row in store.tables[table].items()
    }


def _changed(before: dict, after: dict) -> int:
    keys = set(before) | set(after)
    return sum(1 for key in keys if before.get(key) != after.get(key))


def _drop(stores: tuple[Store, Store], table: str, key: str) -> None:
    for store in stores:
        store.tables[table].pop(key, None)
        store.stamps[table].pop(key, None)
        store.tombstones[table].add(key)


def _merge_tables(a: Store, b: Store) -> None:
    for table in TABLES:
        dead = a.tombstones[table] | b.tombstones[table]
        for key in sorted(dead):
            _drop((a, b), table, key)
        for key in sorted(set(a.tables[table]) | set(b.tables[table])):
            row_a, row_b = a.tables[table].get(key), b.tables[table].get(key)
            if row_a is None:
                row, stamps = row_b, b.stamps[table].get(key, {})
            elif row_b is None:
                row, stamps = row_a, a.stamps[table].get(key, {})
            else:
                row, stamps = merge_record(
                    row_a, a.stamps[table].get(key, {}), row_b, b.stamps[table].get(key, {})
                )
            for store in (a, b):
                store.tables[table][key] = copy.deepcopy(row)
                store.stamps[table][key] = copy.deepcopy(stamps)


def _drop_orphans(a: Store, b: Store) -> None:
    while True:
        orphans = [
            (child, row["id"])
            for child, column, parent in PARENTS
            for row in a.tables[child].values()
            if row.get(column) is not None and row[column] not in a.tables[parent]
        ]
        if not orphans:
            return
        for table, key in orphans:
            _drop((a, b), table, key)


def sync(a, b) -> tuple[int, int]:
    """Sync two open replicas; returns how many records changed in each."""
    if a is b or a.store is b.store:
        raise SyncError("Can't sync a replica with itself.")
    if a.replica == b.replica:
        raise SyncError(f"Both data files are replica {a.replica}; give one another id.")
    before_a, before_b = _snapshot(a.store), _snapshot(b.store)
    _merge_tables(a.store, b.store)
    _drop_orphans(a.store, b.store)
    counter = max(a.store.counter, b.store.counter)
    for fb in (a, b):
        fb.store.counter = counter
        fb.after_sync()
    return _changed(before_a, _snapshot(a.store)), _changed(before_b, _snapshot(b.store))
