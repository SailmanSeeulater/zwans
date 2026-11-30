"""A small reference model of replicas and syncing, written from the README's rules.

It tracks sites (name, region, tags), assets (site, name, tags), inspections (site, asset,
answers, status, completed_on) and findings (inspection, site, title, severity, status,
closed_on), with a stamp per field, tag counters, deleted ids, the counter and undo.
"""

import copy
import re

TABLES = ("sites", "assets", "inspections", "findings")
PREFIX = {"sites": "s", "assets": "a", "inspections": "i", "findings": "f"}
QUESTIONS = ("q1", "q2", "q3")
ID = re.compile(r"^[a-z]+(\d+)(?:\.([a-z0-9]+))?$")


def sort_key(record_id: str):
    match = ID.match(record_id)
    return int(match.group(1)), match.group(2) or ""


def newer(first, second) -> bool:
    if second is None:
        return first is not None
    if first is None:
        return False
    return tuple(first) > tuple(second)


def _max(x, y):
    if x is None:
        return y
    if y is None:
        return x
    return max(x, y)


class Replica:
    def __init__(self, name: str, counter: int) -> None:
        self.name = name
        self.counter = counter
        self.records: dict[str, dict] = {table: {} for table in TABLES}
        self.tombstones: dict[str, set] = {table: set() for table in TABLES}
        self.undo: list = []
        self._step = None
        self._snapshot = None

    # -- steps ----------------------------------------------------------------------

    def begin(self) -> None:
        self._step = None
        self._snapshot = (copy.deepcopy(self.records), copy.deepcopy(self.tombstones))

    def stamp(self) -> list:
        if self._step is None:
            self.counter += 1
            self._step = [self.counter, self.name]
        return self._step

    def end(self) -> bool:
        changed = self._step is not None
        if changed:
            self.undo.append(self._snapshot)
            del self.undo[:-50]
        self._step = None
        self._snapshot = None
        return changed

    def undo_last(self) -> bool:
        if not self.undo:
            return False
        self.records, self.tombstones = self.undo.pop()
        return True

    # -- writes ---------------------------------------------------------------------

    def next_id(self, table: str) -> str:
        used = [*self.records[table], *self.tombstones[table]]
        number = max((sort_key(key)[0] for key in used), default=0) + 1
        return f"{PREFIX[table]}{number}.{self.name}"

    def create(self, table: str, fields: dict, tags=()) -> str:
        key = self.next_id(table)
        stamp = self.stamp()
        record = {"f": dict(fields), "s": {name: list(stamp) for name in fields}, "tags": {}}
        for tag in tags:
            record["tags"][tag] = [stamp[0], None]
        if table == "inspections":
            record["f"]["answers"] = {}
            record["s"].pop("answers", None)
        self.records[table][key] = record
        return key

    def set(self, table: str, key: str, name: str, value) -> None:
        record = self.records[table][key]
        if record["f"].get(name) != value:
            record["f"][name] = value
            record["s"][name] = list(self.stamp())

    def answer(self, key: str, question: str, value) -> None:
        record = self.records["inspections"][key]
        answers = record["f"]["answers"]
        if answers.get(question) != value:
            if value is None:
                del answers[question]
            else:
                answers[question] = value
            record["s"]["answers/" + question] = list(self.stamp())

    def tags(self, table: str, key: str) -> list[str]:
        return sorted(t for t, pair in self.records[table][key]["tags"].items() if present(pair))

    def retag(self, table: str, key: str, add=(), remove=()) -> None:
        record = self.records[table][key]
        now = set(self.tags(table, key))
        for tag in add:
            if tag not in now and tag not in remove:
                record["tags"].setdefault(tag, [None, None])[0] = self.stamp()[0]
        for tag in remove:
            if tag in now:
                record["tags"].setdefault(tag, [None, None])[1] = self.stamp()[0]

    def delete(self, table: str, key: str) -> None:
        if key not in self.records[table]:
            return
        for child_table, child in children(self.records, table, key):
            self.delete(child_table, child)
        self.stamp()
        del self.records[table][key]
        self.tombstones[table].add(key)

    # -- reading ----------------------------------------------------------------------

    def ids(self, table: str) -> list[str]:
        return sorted(self.records[table], key=sort_key)

    def view(self) -> dict:
        return {
            (table, key): (record["f"], self.tags(table, key))
            for table in TABLES
            for key, record in self.records[table].items()
        }

    def score(self, key: str):
        answers = self.records["inspections"][key]["f"]["answers"]
        yes = sum(1 for q in QUESTIONS if answers.get(q) == "yes")
        no = sum(1 for q in QUESTIONS if answers.get(q) == "no")
        if yes + no == 0:
            return None
        return (200 * yes + yes + no) // (2 * (yes + no))

    def site_figures(self, key: str):
        open_count = sum(
            1
            for record in self.records["findings"].values()
            if record["f"]["site_id"] == key and record["f"]["status"] == "open"
        )
        days = [
            record["f"]["completed_on"]
            for record in self.records["inspections"].values()
            if record["f"]["site_id"] == key and record["f"]["status"] == "done"
        ]
        return open_count, max(days) if days else None


def present(pair) -> bool:
    added, removed = pair
    return added is not None and (removed is None or added >= removed)


def children(records: dict, table: str, key: str) -> list[tuple[str, str]]:
    found = []
    if table == "sites":
        found += [("inspections", k) for k, r in records["inspections"].items()
                  if r["f"]["site_id"] == key]
        found += [("assets", k) for k, r in records["assets"].items() if r["f"]["site_id"] == key]
    elif table == "assets":
        found += [("inspections", k) for k, r in records["inspections"].items()
                  if r["f"]["asset_id"] == key]
    elif table == "inspections":
        found += [("findings", k) for k, r in records["findings"].items()
                  if r["f"]["inspection_id"] == key]
    return found


def merge(one: dict, other: dict) -> dict:
    record = {"f": copy.deepcopy(one["f"]), "s": {}, "tags": {}}
    for name in set(one["s"]) | set(other["s"]):
        mine, theirs = one["s"].get(name), other["s"].get(name)
        source, stamp = (other, theirs) if newer(theirs, mine) else (one, mine)
        record["s"][name] = list(stamp)
        if name.startswith("answers/"):
            question = name.split("/", 1)[1]
            value = source["f"]["answers"].get(question)
            if value is None:
                record["f"]["answers"].pop(question, None)
            else:
                record["f"]["answers"][question] = value
        else:
            record["f"][name] = copy.deepcopy(source["f"][name])
    for tag in set(one["tags"]) | set(other["tags"]):
        x = one["tags"].get(tag, [None, None])
        y = other["tags"].get(tag, [None, None])
        record["tags"][tag] = [_max(x[0], y[0]), _max(x[1], y[1])]
    return record


def orphans(records: dict) -> list[tuple[str, str]]:
    found = []
    for key, r in records["assets"].items():
        if r["f"]["site_id"] not in records["sites"]:
            found.append(("assets", key))
    for key, r in records["inspections"].items():
        if r["f"]["site_id"] not in records["sites"] or (
            r["f"]["asset_id"] is not None and r["f"]["asset_id"] not in records["assets"]
        ):
            found.append(("inspections", key))
    for key, r in records["findings"].items():
        if r["f"]["inspection_id"] not in records["inspections"]:
            found.append(("findings", key))
    return found


def sync(a: Replica, b: Replica) -> tuple[int, int]:
    before = (a.view(), b.view())
    for table in TABLES:
        dead = a.tombstones[table] | b.tombstones[table]
        for replica in (a, b):
            replica.tombstones[table] = set(dead)
            for key in dead:
                replica.records[table].pop(key, None)
        for key in set(a.records[table]) | set(b.records[table]):
            one, other = a.records[table].get(key), b.records[table].get(key)
            if one is None:
                record = other
            elif other is None:
                record = one
            else:
                record = merge(one, other)
            a.records[table][key] = copy.deepcopy(record)
            b.records[table][key] = copy.deepcopy(record)
    while True:
        found = orphans(a.records)
        if not found:
            break
        for table, key in found:
            for replica in (a, b):
                replica.records[table].pop(key, None)
                replica.tombstones[table].add(key)
    a.counter = b.counter = max(a.counter, b.counter)
    a.undo.clear()
    b.undo.clear()
    after = (a.view(), b.view())
    return tuple(
        sum(1 for key in set(old) | set(new) if old.get(key) != new.get(key))
        for old, new in zip(before, after, strict=True)
    )
