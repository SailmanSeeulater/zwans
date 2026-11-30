"""The undo log.

Every command runs as one operation. While it runs, the log watches the store and keeps
the first "before" image of every row the command touches; when the command finishes,
those images become one entry in the log, which is saved in the data file with everything
else. Undo puts the images back, newest entry first. Operations nest: a command that calls
other commands still makes a single entry.

If a command fails halfway, its changes are rolled back on the spot. Settings are not
part of undo.

With each row the log keeps its stamps and whether it was deleted, and undo puts those back
too, so an undone step is as if it never happened for syncing as well; only the counter
stays where it is. A sync clears the log: undo never goes back past one.
"""

from fieldbook.clock import Clock
from fieldbook.errors import NothingToUndo
from fieldbook.store import Store


class Operation:
    def __init__(self, log: "UndoLog", label: str) -> None:
        self.log = log
        self.label = label

    def __enter__(self) -> "Operation":
        self.log._begin(self.label)
        return self

    def __exit__(self, kind, error, traceback) -> None:
        self.log._end(failed=kind is not None)


class UndoLog:
    def __init__(self, store: Store, clock: Clock, limit: int = 50) -> None:
        self.store = store
        self.clock = clock
        self.limit = limit
        self._depth = 0
        self._label = ""
        self._before: dict[tuple[str, str], tuple[dict | None, dict]] = {}

    def operation(self, label: str) -> Operation:
        return Operation(self, label)

    @property
    def busy(self) -> bool:
        return self._depth > 0

    def _begin(self, label: str) -> None:
        self._depth += 1
        if self._depth > 1:
            return
        self._label = label
        self._before = {}
        self.store.begin_step()
        self.store.watch(self._record)

    def _record(self, table: str, key: str, before: dict | None, meta: dict) -> None:
        self._before.setdefault((table, key), (before, meta))

    def _end(self, failed: bool) -> None:
        self._depth -= 1
        if self._depth > 0:
            return
        self.store.unwatch(self._record)
        changes = [
            {"table": table, "id": key, "before": before, "meta": meta}
            for (table, key), (before, meta) in self._before.items()
        ]
        self._before = {}
        if failed:
            self._restore(changes)
        self.store.end_step(failed)
        if failed:
            return
        if not changes:
            return
        self.store.undo.append({"label": self._label, "at": self.clock(), "changes": changes})
        del self.store.undo[: -self.limit]

    def _restore(self, changes: list[dict]) -> None:
        for change in reversed(changes):
            self.store.put_back(change["table"], change["id"], change["before"], change["meta"])

    def undo(self) -> str:
        if self.busy:
            raise RuntimeError("Can't undo in the middle of an operation.")
        if not self.store.undo:
            raise NothingToUndo()
        entry = self.store.undo.pop()
        self._restore(entry["changes"])
        return entry["label"]

    def history(self) -> list[dict]:
        return [
            {"label": entry["label"], "at": entry["at"], "changes": len(entry["changes"])}
            for entry in reversed(self.store.undo)
        ]

    def clear(self) -> None:
        self.store.undo.clear()
