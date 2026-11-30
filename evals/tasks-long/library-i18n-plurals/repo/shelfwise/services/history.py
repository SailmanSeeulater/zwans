"""The undo history.

Every change runs as one operation, named by a short code ("checkout", "place_hold").
While it runs, the history watches the store and keeps the first "before" image of every
row it touches; when it finishes, those images become one entry, saved in the data file
with everything else. Undo puts the images back, newest entry first. Operations nest: a
change that makes other changes is still one entry. If an operation fails halfway, its
changes are rolled back on the spot.

Notices are not part of undo: a notice that has been queued stays queued.
"""

from shelfwise.clock import Clock
from shelfwise.errors import NothingToUndo
from shelfwise.storage import Store

EXCLUDED = frozenset({"notices"})

# What `shelfwise history` and `shelfwise undo` call each operation.
OPERATIONS = {
    "add_branch": "add branch",
    "close_branch": "close branch",
    "open_branch": "reopen branch",
    "add_title": "add title",
    "edit_title": "edit title",
    "add_copy": "add copy",
    "copy_lost": "mark copy lost",
    "withdraw_copy": "withdraw copy",
    "add_member": "add member",
    "edit_member": "edit member",
    "member_leaves": "member leaves",
    "unblock": "unblock card",
    "checkout": "check out",
    "renew": "renew",
    "checkin": "check in",
    "place_hold": "place hold",
    "cancel_hold": "cancel hold",
    "receive": "receive transfer",
    "daily": "daily run",
    "deliver": "deliver notices",
    "import_titles": "import titles",
    "import_members": "import members",
    "set_policy": "change policy",
    "rename_library": "rename library",
}


class Operation:
    def __init__(self, history: "History", code: str) -> None:
        self.history = history
        self.code = code

    def __enter__(self) -> "Operation":
        self.history._begin(self.code)
        return self

    def __exit__(self, kind, error, traceback) -> None:
        self.history._end(failed=kind is not None)


class History:
    def __init__(self, store: Store, clock: Clock, limit: int = 50) -> None:
        self.store = store
        self.clock = clock
        self.limit = limit
        self._depth = 0
        self._code = ""
        self._before: dict[tuple[str, str], dict | None] = {}

    def operation(self, code: str) -> Operation:
        return Operation(self, code)

    @property
    def busy(self) -> bool:
        return self._depth > 0

    def _begin(self, code: str) -> None:
        self._depth += 1
        if self._depth > 1:
            return
        self._code = code
        self._before = {}
        self.store.watch(self._record)

    def _record(self, table: str, key: str, before: dict | None) -> None:
        self._before.setdefault((table, key), before)

    def _end(self, failed: bool) -> None:
        self._depth -= 1
        if self._depth > 0:
            return
        self.store.unwatch(self._record)
        changes = [
            {"table": table, "id": key, "before": before}
            for (table, key), before in self._before.items()
        ]
        self._before = {}
        if failed:
            self._restore(changes)
            return
        changes = [change for change in changes if change["table"] not in EXCLUDED]
        if not changes:
            return
        entry = {"op": self._code, "on": self.clock.today().isoformat(), "changes": changes}
        self.store.history.append(entry)
        del self.store.history[: -self.limit]

    def _restore(self, changes: list[dict]) -> None:
        for change in reversed(changes):
            if change["before"] is None:
                self.store.delete(change["table"], change["id"])
            else:
                self.store.put(change["table"], change["before"])

    def undo(self) -> str:
        """Undo the newest entry; returns its operation code."""
        if self.busy:
            raise RuntimeError("Can't undo in the middle of an operation.")
        if not self.store.history:
            raise NothingToUndo()
        entry = self.store.history.pop()
        self._restore(entry["changes"])
        return entry["op"]

    def entries(self) -> list[dict]:
        """Newest first: {"op", "on", "rows"}."""
        return [
            {"op": entry["op"], "on": entry["on"], "rows": len(entry["changes"])}
            for entry in reversed(self.store.history)
        ]


def describe(code: str) -> str:
    return OPERATIONS.get(code, code.replace("_", " "))
