"""Notices: short messages to technicians, the dispatch desk and building managers.

`to` is a technician id ("t3"), "dispatch", or "manager:<building id>". Notices are
written by the jobs (deadline warnings, escalations, visit reminders) and read by
whatever sends them on (SMS, email); they are never undone.
"""

from fixit import ids
from fixit.clock import Clock
from fixit.models import Notice
from fixit.store import Store

DISPATCH = "dispatch"


def manager_of(building_id: str) -> str:
    return f"manager:{building_id}"


class NoticeService:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    def send(self, to: str, kind: str, order_id: str, text: str) -> Notice:
        row = {
            "id": ids.next_id(self.store, "notices"),
            "at": self.clock(),
            "to": to,
            "kind": kind,
            "order_id": order_id,
            "text": text,
        }
        self.store.put("notices", row)
        return Notice.from_row(row)

    def all(self, to: str | None = None, kind: str | None = None) -> list[Notice]:
        rows = self.store.rows("notices")
        if to is not None:
            rows = [row for row in rows if row["to"] == to]
        if kind is not None:
            rows = [row for row in rows if row["kind"] == kind]
        return [Notice.from_row(row) for row in rows]
