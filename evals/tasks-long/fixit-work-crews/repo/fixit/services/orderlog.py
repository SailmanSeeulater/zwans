"""Each order's log: what happened to it, oldest first, in words for people."""

from fixit import ids
from fixit.clock import Clock
from fixit.models import LogEntry
from fixit.store import Store

KINDS = ("created", "updated", "assigned", "unassigned", "status", "visit", "part", "note")


class OrderLog:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    def add(self, order_id: str, kind: str, text: str) -> LogEntry:
        entry = {
            "id": ids.next_id(self.store, "log"),
            "order_id": order_id,
            "at": self.clock(),
            "kind": kind,
            "text": text,
        }
        self.store.put("log", entry)
        return LogEntry.from_row(entry)

    def entries(self, order_id: str) -> list[LogEntry]:
        return [LogEntry.from_row(row) for row in self.store.find("log", order_id=order_id)]
