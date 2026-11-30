"""A small reference model of the audit rules, for the random histories in
test_audit_scenario.py.

It keeps its own copy of the few fields the scenario changes and, for every operation,
works out which entries the README says should be written: one per record whose row
changed, ordered by record type and then by id number, with the operation's action and
actor. Undo pops the model's own stack of snapshots, as the undo log would.
"""

import copy
from dataclasses import dataclass, field

ORDER = ["job", "candidate", "application", "interview", "scorecard", "offer", "note", "referral"]


def number(record_id: str) -> int:
    return int("".join(c for c in record_id if c.isdigit()))


@dataclass
class State:
    candidates: dict[str, dict] = field(default_factory=dict)  # id -> fields
    applications: dict[str, dict] = field(default_factory=dict)  # id -> {candidate, job, stage}
    notes: dict[str, dict] = field(default_factory=dict)  # id -> {candidate, text, edits}
    first_candidate: int = 1  # candidates made before the model started take lower ids

    def next_id(self, table: str) -> str:
        """One past the highest id in the table, as hirelane numbers records."""
        rows = getattr(self, table)
        floor = self.first_candidate - 1 if table == "candidates" else 0
        highest = max((number(key) for key in rows), default=floor)
        return f"{table[0]}{max(highest, floor) + 1}"


class Model:
    def __init__(self) -> None:
        self.state = State()
        self.stack: list[State] = []  # snapshots before each undo step
        self.personal: dict[str, set[str]] = {}  # candidate id -> names and addresses had

    # -- reading ----------------------------------------------------------------------

    def rows(self, state: State) -> dict[tuple[str, str], dict]:
        found = {}
        for cid, row in state.candidates.items():
            found[("candidate", cid)] = row
        for aid, row in state.applications.items():
            found[("application", aid)] = row
        for nid, row in state.notes.items():
            found[("note", nid)] = row
        return found

    def owner(self, kind: str, record_id: str, before: State, after: State) -> str:
        if kind == "candidate":
            return record_id
        table = "applications" if kind == "application" else "notes"
        row = getattr(after, table).get(record_id) or getattr(before, table)[record_id]
        return row["candidate"]

    def changes(self, before: State, after: State) -> list[tuple[str, str, str, str]]:
        old, new = self.rows(before), self.rows(after)
        found = []
        for key in set(old) | set(new):
            if old.get(key) == new.get(key):
                continue
            change = "created" if key not in old else "deleted" if key not in new else "updated"
            found.append((key[0], key[1], change, self.owner(key[0], key[1], before, after)))
        found.sort(key=lambda item: (ORDER.index(item[0]), number(item[1])))
        return found

    # -- operations -------------------------------------------------------------------

    def begin(self) -> State:
        return copy.deepcopy(self.state)

    def commit(self, before: State, undo_step: bool = True) -> list[tuple[str, str, str, str]]:
        """The entries the operation should write; pushes an undo step if it made one."""
        if undo_step:
            self.stack.append(before)
        for cid, row in self.state.candidates.items():
            self.personal.setdefault(cid, set()).add(row["name"])
            self.personal[cid].update(row["emails"])
        return self.changes(before, self.state)

    def undo(self) -> list[tuple[str, str, str, str]] | None:
        if not self.stack:
            return None
        before = self.state
        self.state = self.stack.pop()
        return self.changes(before, self.state)

    def forget(self, cid: str) -> State:
        before = self.begin()
        row = self.state.candidates[cid]
        row.update(name="[forgotten]", emails=[], phone="", salary=None, tags=[], status="forgotten")
        for nid in [n for n, note in self.state.notes.items() if note["candidate"] == cid]:
            del self.state.notes[nid]
        return before
