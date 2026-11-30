"""The data file: one JSON document holding every table, what syncing needs, the settings and
the undo history.

    {"format": "fieldbook", "version": 3, "replica": "tab2", "counter": 41,
     "tables": {"sites": {"s1": {...}, ...}, "assets": {...}, ...},
     "stamps": {"sites": {"s1": {"name": [12, "tab2"], ...}}, ...},
     "tombstones": {"sites": ["s3"], ...},
     "settings": {...},
     "undo": [...]}

Rows are plain dicts keyed by id. `get` and `rows` hand out copies, so nothing outside the
store can change a row without going through `put`, `put_many` or `delete`, which is also
how the undo log sees every change and where every change to a synced field is stamped.
The undo log runs each command as one step: all the stamps a step makes carry the same
counter, which goes up by one at the step's first change. Saving writes a temporary file
and renames it over the real one.
"""

import copy
import json
import os
from collections.abc import Callable
from pathlib import Path

from fieldbook import ids
from fieldbook.errors import StoreError, SyncError
from fieldbook.replica import ANSWER, COMPUTED, DEFAULT, TAGS, check_replica
from fieldbook.store.migrations import FORMAT_VERSION, upgrade

TABLES = ("sites", "assets", "templates", "inspections", "findings", "photos", "inspectors")

type Watcher = Callable[[str, str, dict | None, dict], None]


def read_document(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StoreError(f"{path} is not valid JSON: {exc}") from None
    except OSError as exc:
        raise StoreError(f"Can't read {path}: {exc}") from None
    if not isinstance(document, dict) or document.get("format") != "fieldbook":
        raise StoreError(f"{path} is not a fieldbook data file.")
    return document


def write_document(path: Path, document: dict) -> None:
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    except OSError as exc:
        raise StoreError(f"Can't write {path}: {exc}") from None


def changes_between(table: str, before: dict | None, after: dict) -> list[tuple[str, str]]:
    """What a write changes in synced data: ("field"|"answer"|"tag+"|"tag-", name) pairs."""
    skip = COMPUTED.get(table, frozenset()) | {"id"}
    old = before or {}
    changes = []
    for name in sorted(set(old) | set(after)):
        if name in skip:
            continue
        if name == "tags":
            was, now = set(old.get("tags", [])), set(after.get("tags", []))
            changes += [("tag+", tag) for tag in sorted(now - was)]
            changes += [("tag-", tag) for tag in sorted(was - now)]
        elif name == "answers":
            was, now = old.get("answers", {}), after.get("answers", {})
            for key in sorted(set(was) | set(now)):
                if before is None or was.get(key) != now.get(key):
                    changes.append(("answer", key))
        elif before is None or old.get(name) != after.get(name):
            changes.append(("field", name))
    return changes


class Store:
    def __init__(self, path: Path | None = None, replica: str = DEFAULT) -> None:
        self.path = path
        self.replica = check_replica(replica)
        self.counter = 0
        self.tables: dict[str, dict[str, dict]] = {name: {} for name in TABLES}
        self.stamps: dict[str, dict[str, dict]] = {name: {} for name in TABLES}
        self.tombstones: dict[str, set[str]] = {name: set() for name in TABLES}
        self.settings: dict = {}
        self.undo: list[dict] = []
        self._watchers: list[Watcher] = []
        self._depth = 0
        self._step_stamp: list | None = None
        self._counter_before = 0

    @classmethod
    def memory(cls, replica: str | None = None) -> "Store":
        return cls(None, replica or DEFAULT)

    @classmethod
    def open(cls, path: str | Path, replica: str | None = None) -> "Store":
        path = Path(path)
        if replica is not None:
            check_replica(replica)
        store = cls(path, replica or DEFAULT)
        if path.exists():
            store.load_document(read_document(path), replica)
        return store

    # -- the document -----------------------------------------------------------------

    def load_document(self, document: dict, replica: str | None = None) -> None:
        own = document.get("replica")
        if own is not None and replica is not None and own != replica:
            raise SyncError(f"This data file is replica {own}, not {replica}.")
        data = upgrade(document, replica or DEFAULT)
        tables = data.get("tables", {})
        if not isinstance(tables, dict):
            raise StoreError("The data file's tables are not an object.")
        self.replica = check_replica(data["replica"])
        self.counter = int(data.get("counter", 0))
        self.tables = {name: dict(tables.get(name, {})) for name in TABLES}
        stamps = data.get("stamps", {})
        self.stamps = {name: dict(stamps.get(name, {})) for name in TABLES}
        tombstones = data.get("tombstones", {})
        self.tombstones = {name: set(tombstones.get(name, [])) for name in TABLES}
        self.settings = dict(data.get("settings", {}))
        self.undo = list(data.get("undo", []))

    def sync_state(self) -> dict:
        """Everything a sync, a clone or a backup needs, as JSON-ready data."""
        return {
            "replica": self.replica,
            "counter": self.counter,
            "tables": copy.deepcopy(self.tables),
            "stamps": copy.deepcopy(self.stamps),
            "tombstones": {
                name: sorted(keys, key=ids.sort_key) for name, keys in self.tombstones.items()
            },
        }

    def document(self) -> dict:
        return {
            "format": "fieldbook",
            "version": FORMAT_VERSION,
            **self.sync_state(),
            "settings": copy.deepcopy(self.settings),
            "undo": copy.deepcopy(self.undo),
        }

    def save(self, path: Path | None = None) -> Path:
        target = path or self.path
        if target is None:
            raise StoreError("This store has no file to save to.")
        write_document(target, self.document())
        return target

    # -- steps and stamps ---------------------------------------------------------------

    def begin_step(self) -> None:
        self._depth += 1
        if self._depth == 1:
            self._step_stamp = None
            self._counter_before = self.counter

    def end_step(self, failed: bool) -> None:
        self._depth -= 1
        if self._depth == 0:
            if failed:
                self.counter = self._counter_before
            self._step_stamp = None

    def _stamp(self) -> list:
        if self._depth == 0:
            self.counter += 1
            return [self.counter, self.replica]
        if self._step_stamp is None:
            self.counter += 1
            self._step_stamp = [self.counter, self.replica]
        return self._step_stamp

    def _record(self, table: str, key: str, before: dict | None, after: dict) -> None:
        changes = changes_between(table, before, after)
        if not changes:
            return
        stamp = self._stamp()
        stamps = self.stamps[table].setdefault(key, {})
        for kind, name in changes:
            if kind == "field":
                stamps[name] = list(stamp)
            elif kind == "answer":
                stamps[ANSWER + name] = list(stamp)
            else:
                counters = stamps.setdefault(TAGS, {}).setdefault(name, [None, None])
                counters[0 if kind == "tag+" else 1] = stamp[0]

    def meta(self, table: str, key: str) -> dict:
        """A record's stamps and whether it is deleted, for the undo log."""
        stamps = self.stamps[table].get(key)
        return {
            "stamps": copy.deepcopy(stamps) if stamps is not None else None,
            "deleted": key in self.tombstones[table],
        }

    def put_back(self, table: str, key: str, row: dict | None, meta: dict | None) -> None:
        """Put a record, its stamps and its deletion back as they were (undo); no stamping."""
        if row is None:
            self.tables[table].pop(key, None)
        else:
            self.tables[table][key] = copy.deepcopy(row)
        stamps = (meta or {}).get("stamps")
        if stamps is None:
            self.stamps[table].pop(key, None)
        else:
            self.stamps[table][key] = copy.deepcopy(stamps)
        if (meta or {}).get("deleted"):
            self.tombstones[table].add(key)
        else:
            self.tombstones[table].discard(key)

    # -- rows -------------------------------------------------------------------------

    def _table(self, name: str) -> dict[str, dict]:
        try:
            return self.tables[name]
        except KeyError:
            raise StoreError(f"No table {name!r}.") from None

    def get(self, table: str, key: str) -> dict | None:
        row = self._table(table).get(key)
        return copy.deepcopy(row) if row is not None else None

    def has(self, table: str, key: str) -> bool:
        return key in self._table(table)

    def keys(self, table: str) -> list[str]:
        return sorted(self._table(table), key=ids.sort_key)

    def rows(self, table: str) -> list[dict]:
        rows = self._table(table)
        return [copy.deepcopy(rows[key]) for key in self.keys(table)]

    def find(self, table: str, **match) -> list[dict]:
        return [
            row
            for row in self.rows(table)
            if all(row.get(key) == value for key, value in match.items())
        ]

    def count(self, table: str) -> int:
        return len(self._table(table))

    def put(self, table: str, row: dict) -> None:
        rows = self._table(table)
        key = row["id"]
        before = rows.get(key)
        self._notify(table, key, before)
        self._record(table, key, before, row)
        rows[key] = copy.deepcopy(row)

    def put_many(self, table: str, new_rows: list[dict]) -> None:
        """Write several rows of one table at once (imports and bulk changes)."""
        rows = self._table(table)
        for row in new_rows:
            self._notify(table, row["id"], rows.get(row["id"]))
        for row in new_rows:
            self._record(table, row["id"], rows.get(row["id"]), row)
            rows[row["id"]] = copy.deepcopy(row)

    def delete(self, table: str, key: str) -> None:
        rows = self._table(table)
        if key not in rows:
            return
        self._notify(table, key, rows[key])
        self._stamp()
        del rows[key]
        self.stamps[table].pop(key, None)
        self.tombstones[table].add(key)

    # -- watchers (the undo log) --------------------------------------------------------

    def watch(self, watcher: Watcher) -> None:
        self._watchers.append(watcher)

    def unwatch(self, watcher: Watcher) -> None:
        self._watchers.remove(watcher)

    def _notify(self, table: str, key: str, before: dict | None) -> None:
        if not self._watchers:
            return
        meta = self.meta(table, key)
        for watcher in list(self._watchers):
            watcher(table, key, copy.deepcopy(before) if before is not None else None, meta)
